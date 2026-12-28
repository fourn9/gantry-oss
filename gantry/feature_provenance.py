"""Recompute allowlisted, bounded features. Never execute extractors from a package."""
import hashlib
import json
import math
import re

from .model import canonical, digest, require
from .store import Store
from .physical_evidence import evaluate


def verify(condition, reason='feature_binding_invalid'):
    require(condition, reason, 'The saved source does not establish this feature')


def strict(raw):
    def unique(pairs):
        obj = dict(pairs)
        verify(len(obj)==len(pairs),'duplicate_json_key')
        return obj
    obj = json.loads(raw,object_pairs_hook=unique)
    canonical(obj)
    return obj


def _loops(raw):
    """Only two-level closed ASCII STL extrusions with vertical polygon walls."""
    from collections import defaultdict
    verify(len(raw)<=2**20,'feature_source_too_large')
    levels, edges, walls = set(),set(),defaultdict(set)
    vertices = []
    count = 0
    for line in raw.decode('ascii').splitlines():
        fields = line.split()
        if not fields:
            continue
        if fields[0]!='vertex':
            verify(fields[0] in ('solid','endsolid','facet','outer','endloop','endfacet'))
            continue
        verify(len(fields)==4)
        point = tuple(map(float,fields[1:]))
        verify(all(math.isfinite(n) and abs(n)<1e9 for n in point))
        levels.add(point[2])
        vertices.append(point)
        if len(vertices)<3:
            continue
        count += 1
        verify(count<=8000 and len(set(vertices))==3 and len(levels)<=2)
        for a,b in zip(vertices,vertices[1:]+vertices[:1]):
            verify((a,b) not in edges)
            edges.add((a,b))
        if len({v[2] for v in vertices})==2:
            ends = {v[:2] for v in vertices}
            verify(len(ends)==2)
            a,b = ends
            walls[a].add(b)
            walls[b].add(a)
        vertices.clear()
    verify(not vertices and len(levels)==2 and walls and all((b,a) in edges for a,b in edges))
    verify(all(len(v)==2 for v in walls.values()))
    unseen = set(walls)
    loops = []
    while unseen:
        todo = [unseen.pop()]
        points = []
        while todo:
            p = todo.pop()
            points.append(p)
            for q in walls[p]:
                if q in unseen:
                    unseen.remove(q)
                    todo.append(q)
        verify(len(points)>=3 and len(loops)<128)
        loops.append(sorted(points))
    return loops


def project(raw, spec):
    """Keep full coordinates. Units and the mesh coordinate frame are approved assumptions."""
    verify(set(spec)=={'source','projection','feature','extractor','unit','frame','precision','selector'}
           and spec['precision']=='exact' and all(isinstance(spec[k],str) and spec[k].strip()
               and len(spec[k])<=160 for k in ('unit','frame','feature')))
    base = dict(v=1,units=spec['unit'],frame=spec['frame'])
    sel = spec['selector']
    if spec['extractor']=='json-pointer-v1':
        obj = strict(raw)
        verify(isinstance(obj,dict) and obj.get('units')==spec['unit'] and obj.get('frame')==spec['frame'],
               'source_frame_or_unit_changed')
        verify(isinstance(sel,str) and len(sel)<=1000 and sel.startswith('/') and not re.search('~(?![01])',sel))
        for segment in sel.split('/')[1:]:
            key = segment.replace('~1','/').replace('~0','~')
            if isinstance(obj,list):
                verify(re.fullmatch('0|[1-9][0-9]{0,8}',key) and int(key)<len(obj),'feature_source_missing')
                obj = obj[int(key)]
            else:
                verify(isinstance(obj,dict) and key in obj,'feature_source_missing')
                obj = obj[key]
        verify(obj is not None,'feature_source_missing')
        return {**base,'value':obj}
    verify(spec['extractor']=='stl-xy-loops-v1','extractor_unavailable')
    verify(isinstance(sel,list) and 0<len(sel)<=32)
    rings = _loops(raw)
    used, holes = set(),[]
    for box in sel:
        verify(isinstance(box,list) and len(box)==4 and all(type(n) in (int,float) and math.isfinite(n) for n in box))
        x0,y0,x1,y1 = box
        hits = [i for i,ring in enumerate(rings) if any(x0<=x<=x1 and y0<=y<=y1 for x,y in ring)]
        verify(len(hits)==1 and hits[0] not in used,'ambiguous_feature')
        ring = rings[hits[0]]
        used.add(hits[0])
        verify(all(x0<=x<=x1 and y0<=y<=y1 for x,y in ring),'ambiguous_feature')
        center = [math.fsum(axis)/len(ring) for axis in zip(*ring)]
        holes.append(dict(center=center,outline=[list(point) for point in ring]))
    return {**base,'holes':sorted(holes,key=lambda hole:hole['center'])}


def _origin(key, entry, manifest, read):
    path = 'imports/'+key+'/manifest.json'
    verify(entry.get('manifest_path')==path and entry.get('source_revision'),'source_revision_missing')
    data = strict(read(path))
    if 'object_id' in entry or 'native_source_id' in entry:
        verify(entry['object_id']==key and entry['content_sha256']==digest(data['files'])
               and entry['job_id'] and entry['native_source_id'],'external_origin_mismatch')
    verify(entry['capture_hash']==digest(data) and data['source_id']==entry.get('native_source_id',key)
           and all(entry[k]==data[k] for k in ('provider','requirement_refs','source_revision','missing')),
           'external_origin_mismatch')
    return data


def prove(check, manifest, context, read):
    spec = check['source_scope']
    verify('evidence_scope' in check and spec.get('version')==1 and type(spec['version']) is int
           and {'version','features','independent_sources'}<=spec.keys()<=
               {'version','features','independent_sources','acknowledged_limits','archival_paths'}
           and isinstance(spec['features'],list) and 1<=len(spec['features'])<=8
           and isinstance(spec['independent_sources'],list) and len(spec['independent_sources'])<=32
           and len(canonical(spec).encode())<=16384)
    ignored = set(spec['independent_sources'])
    verify(all(isinstance(k,str) and re.fullmatch(r'[a-zA-Z0-9_-]{1,80}',k) for k in ignored))
    scope = check['evidence_scope']
    deps = set(check['inputs']) | {scope['subject_path']} | {
        p for group in scope['branches'].values() for p in group}
    verify(not any(p.startswith('imports/'+k+'/') for k in ignored for p in deps),'source_dependency_conflict')
    archives = spec.get('archival_paths',[])
    verify(isinstance(archives,list) and len(archives)<=32 and all(Store.safe_name(p) for p in archives)
           and not set(archives)&(deps|{f['source'] for f in spec['features']}),'source_dependency_conflict')
    sources = context['environment'].get('external_sources',{})
    verify(isinstance(sources,dict) and len(sources)<=100)
    relevant, features, seen = {},[],set()
    for item in spec['features']:
        source, projection = item['source'],item['projection']
        Store.safe_name(source)
        Store.safe_name(projection)
        verify(projection in check['inputs'] and source!=projection and projection not in seen
               and source!=check['report'] and len(source)<=512)
        seen.add(projection)
        raw, value = read(source), read(projection)
        expected = project(raw,item)
        verify(canonical(expected).encode()==value,'stale_projection')
        proof = dict(item,source_sha256=hashlib.sha256(raw).hexdigest(),projection_sha256=digest(expected))
        if source.startswith('imports/'):
            _,key,kind,name = source.split('/',3)
            verify(kind=='payload' and key not in ignored and key in sources
                   and projection.startswith('imports/'+key+'/payload/'),'source_dependency_conflict')
            data = _origin(key,sources[key],manifest,read)
            for path, sha in ((name,proof['source_sha256']),
                              (projection.split('/',3)[-1],proof['projection_sha256'])):
                verify(data['files'][path]['sha256']==sha,'external_origin_mismatch')
            verify(not data['missing'] or spec.get('acknowledged_limits',{}).get(key)==digest(data['missing']),
                   'external_coverage_unknown')
            proof.update(source_revision=data['source_revision'],origin_hash=digest(data))
            relevant[key] = [data['provider'],data['missing'],data['requirement_refs']]
        features.append(proof)
    for key in sorted(ignored & sources.keys()):
        _origin(key,sources[key],manifest,read)
    # An unclassified origin (including a newly added source) is never dropped.
    other = {k:v for k,v in sources.items() if k not in ignored and k not in relevant}
    env = {k:v for k,v in context['environment'].items() if k!='external_sources'}
    return dict(version=1,features=features,verified_independent=sorted(ignored & sources.keys()),
                declaration=digest(spec),context=digest([{**context,'environment':env},relevant,other]))


def compare(item, row, check, manifest, context, files):
    previous = row.get('source_proof')
    if not previous:
        if 'source_scope' in check:
            item['reasons'].append('source_binding_unverified')
        return
    current = prove(check,manifest,context,lambda p:files.verified_bytes(manifest.get(p),1024**2))
    item['target_proof'] = current
    if (current['declaration']==previous['declaration'] and current['context']==previous['context']
            and row['scope_evidence']['coverage']=='attested_for_declared_branches'):
        item['reasons'] = [e for e in item['reasons'] if e!='state_context_changed']


def thresholds(item, row, source, target):
    """Rejudge only a declared target-independent, complete raw observation."""
    if not (row.get('scope_evidence') and source and target):
        return
    def normalized(plan):
        import copy
        body = copy.deepcopy(plan)
        check, = body['checks']
        check.pop('criteria',None)
        check['evidence_scope'].pop('criterion_revision',None)
        return body
    check, = target['checks']
    if check.get('raw_thresholds') is not True or digest(normalized(source))!=digest(normalized(target)):
        return
    if {c['metric']:c['unit'] for c in check['criteria']}!={r['criterion']['metric']:r['criterion']['unit'] for r in row['comparisons']}:
        return
    report = {k:check[k] for k in ('conditions','environment','evaluator')}
    report.update(status='completed',inputs=row['inputs'],limitations=row['limitations'],
                  requirement_refs=check.get('requirement_refs',[]),measurements={
                      r['criterion']['metric']:r['observation'] for r in row['comparisons']})
    answer = evaluate(check,report,row['inputs'])
    if answer['status'] not in ('pass','fail'):
        return
    item.update(reassessment=dict(original_status=row['status'],original_criteria=row['scope_evidence']['criteria_sha256'],
               criteria=digest(check['criteria'])),status=answer['status'],comparisons=answer['comparisons'])
    item['reasons'] = [e for e in item['reasons'] if e not in ('criterion_changed','check_definition_changed')]


def unbound(manifest,check):
    """Legacy sidecars or a changed CAD source cannot imply an unchanged projection."""
    bound = set(check['inputs'])
    spec = check.get('source_scope',{})
    bound.update(spec.get('archival_paths',[]))
    bound.update(feature['source'] for feature in spec.get('features',[]))
    bound.update(p for row in check.get('evidence_scope',{}).get('branches',{}).values() for p in row)
    legacy = {p:info['hash'] for p,info in manifest.items()
              if not spec and p.rsplit('/',1)[-1]=='derivation.json' and p not in bound}
    return digest({**legacy, **{path:value['hash'] for path,value in manifest.items()
        if path not in bound and path.lower().endswith(('.stl','.step','.stp','.iges','.igs','.brep',
                                                         '.fcstd','.sldprt','.sldasm','.catpart','.f3d'))}})
