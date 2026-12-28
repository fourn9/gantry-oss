"""Tool-reported attempts are traceable history, not a verified Runner result."""
import re

from .model import Fault, digest, identifier, require

_TEXT = {'type':'string','minLength':1,'maxLength':160}
_HASH = {**_TEXT,'minLength':64,'maxLength':64}
_DIM = {'type':'object','properties':dict(name=_TEXT,value={**_TEXT,'maxLength':40},unit=_TEXT),
        'required':['name','value','unit'],'additionalProperties':False}
_ATTEMPT = {'type':'object','additionalProperties':False,
    'properties':dict(attempt_id=_TEXT,procedure=_TEXT,input_sha256=_HASH,proof_sha256=_HASH,
        parameter=_DIM,target=_DIM,observation=_DIM,elapsed_ms={'type':'integer','minimum':0,'maximum':2**53-1},
        status={'enum':['completed','failed','cancelled','unknown']},
        target_result={'enum':['inside','outside','unknown']}),
    'required':['attempt_id','procedure','input_sha256','target','status','target_result']}
ATTEMPTS = {'type':'array','items':_ATTEMPT,'minItems':1,'maxItems':32}
EXTERNAL_RUN = {'type':'object','additionalProperties':False,
    'properties':dict(object_id=_TEXT,job_id=_TEXT,attempts=ATTEMPTS),'required':['object_id','job_id']}


def checked(rows):
    from .contracts import validate
    from .production_records import safe_payload
    validate(rows,ATTEMPTS)
    safe_payload(rows)
    seen = set()
    for row in rows:
        key = identifier(row['attempt_id'])
        require(key not in seen,'invalid_input','Duplicate tool attempt')
        seen.add(key)
        for field in ('input_sha256','proof_sha256'):
            if field in row:
                require(re.fullmatch('[a-f0-9]{64}',row[field]),'invalid_input','Expected an input or proof digest')
        for field in ('parameter','observation','target'):
            if field in row:
                value = row[field]
                require(value['name'].strip() and value['unit'].strip()
                        and re.fullmatch(r'-?[0-9]{1,18}(?:\.[0-9]{1,18})?',value['value']),
                        'invalid_input','Use explicit units and bounded decimal quantities')
        if row['target_result']!='unknown':
            require(row['status']=='completed' and 'observation' in row and 'proof_sha256' in row
                    and all(row['observation'][k]==row['target'][k] for k in ('name','unit')),
                    'invalid_input','Incomplete attempt or incomparable target')
    return rows


def save_run(core,s,actor,fx,state,run):
    """Bind history to the submitted native export, separate from the change context."""
    from .feature_provenance import _origin
    from .inspection import INVALID
    from .measurement_evidence import _EvidenceFiles
    from .production_records import safe_payload
    obj = identifier(run['object_id'])
    job = identifier(run['job_id'])
    safe_payload(run)
    attempts = checked(run['attempts']) if 'attempts' in run else []
    try:
        info = state['context']['environment']['external_sources'][obj]
        manifest = core._manifest(s,state['snapshot'])
        files = _EvidenceFiles(core.store)
        data = _origin(obj,info,manifest,lambda name:files.verified_bytes(manifest[name],1024**2))
        prefix = 'imports/'+obj+'/payload/'
        require(info['object_id']==obj and info['job_id']==job and 0<len(data['files'])<=100
                and data['verification']=='unverified' and data['adoption']=='unadopted'
                and {name[len(prefix):] for name in manifest if name.startswith(prefix)}==data['files'].keys()
                and all(manifest[prefix+p]['hash']==v['sha256'] and manifest[prefix+p]['size']==v['size']
                        for p,v in data['files'].items()),'invalid_input','Unbound export')
    except INVALID:
        raise Fault('invalid_input','Job must describe one complete native export in this checkpoint') from None
    scope = [state['session_id'],info['provider'],obj]
    basis = dict(object_id=obj,revision=info['source_revision'],source=info['provider'],
                 session_id=state['session_id'],content_sha256=info['content_sha256'])
    rev = 'export_'+digest([scope,info['source_revision']])
    key = 'job_'+digest([scope,job])
    table = 'native_export_keys'
    prior = s.get(table,{}).get(rev)
    require(not prior or prior['content_sha256']==info['content_sha256'],
            'conflict','An earlier native revision has different content')
    event = dict(basis,job_id=job,capture_hash=info['capture_hash'],attempts=attempts)
    existing = s.get(table,{}).get(key)
    require(not existing or existing['fingerprint']==digest(event),
            'conflict','Cannot replace an earlier job with different results')
    if not prior:
        core._dev_save(s,fx,table,dict(basis,id=rev))
    if not existing:
        core._dev_save(s,fx,table,dict(id=key,fingerprint=digest(event)))
    core._dev_save(s,fx,'native_export_runs',dict(event,id=state['id'],actor=actor['id'],
        snapshot=state['snapshot'],state_id=state['id'],created_seq=s['seq']+1))


def trace(core,s,actor,state):
    sid = state['id']
    jobs = []
    native = s.get('native_export_runs',{}).get(sid)
    if native:
        jobs.append(native)
    bundle = core._tool_selection(s,state)
    if bundle:
        from .tool_inputs import job_key
        for part in bundle['inputs']:
            if 'job_id' not in part:
                continue
            artifact = core._dev_artifact(s,part['snapshot'])
            core.zone_write(actor,artifact['zone'])
            core.zone_write(actor,s['entries'][artifact['id']]['zone'])
            job = core._dev_get(s,'tool_import_jobs',job_key(part['source_id'],part['job_id']))
            require(job['revision_id']==part['revision_id'],'integrity_error','Job binding changed')
            jobs.append(dict(part,actor=job['actor'],attempts=job.get('attempts',[])))
    for job in jobs:
        origin = {k:job[k] for k in ('actor','job_id','object_id','source','revision','snapshot')}
        for row in job['attempts']:
            yield dict(row,**origin,state_id=sid,verification=False,source_kind='external_report',
                       proof='external_digest_only' if row.get('proof_sha256') else 'missing')
