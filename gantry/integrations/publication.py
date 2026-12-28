"""Publish capture bundles through existing immutable, scoped change APIs."""
import base64
import copy
import re
from pathlib import Path
from ..model import canonical, digest, identifier, require
from ..production_records import safe_payload
from ..requirement_traceability import _subset_refs
from .bundle import read_bundle, read_file
from .transport import parse_json


def publish(client,state_id,change_id,version,bundle_path,key, *, object_id=None, job_id=None, attempts=None):
    bundle=read_bundle(bundle_path); manifest=bundle['manifest']
    source_id = manifest['source_id'] if object_id is None else object_id
    binding = {}
    fingerprint=digest([state_id,change_id,version,digest(manifest),getattr(client,'url','local')])
    if job_id is not None or object_id is not None:
        require(isinstance(object_id,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,80}',object_id)
                and isinstance(manifest['source_revision'],str) and manifest['source_revision'].strip(),
                'invalid_input','Provide a stable object ID, job ID and native revision')
        binding = dict(object_id=source_id,job_id=identifier(job_id),native_source_id=manifest['source_id'],
                       content_sha256=digest(manifest['files']))
        safe_payload(binding)
        fingerprint = digest([fingerprint,binding])
    if attempts is not None:
        from ..tool_attempts import checked
        require(binding,'invalid_input','External attempts need a stable object and job')
        fingerprint = digest([fingerprint,checked(attempts)])
    journal=Path(bundle_path)/('publication-'+digest([getattr(client,'url','local'),key])+'.json')
    if journal.exists():
        saved=parse_json(read_file(journal.parent,journal.name))
        require(saved['fingerprint']==fingerprint,'idempotency_mismatch','Publication key reused for another capture')
        return client.call('checkpoint_change',saved['arguments'],key+':checkpoint')
    before=client.call('get_development_state',{'state_id':state_id}); state=before['state']
    listing=client.call('list_development_states',{'session_id':state['session_id']})
    change=next((c for c in listing['changes'] if c['id']==change_id),None)
    require(change and change['head']==state_id and change['version']==version,'stale_basis','Change head/version changed')
    context=copy.deepcopy(state['context'])
    sources=context['environment'].setdefault('external_sources',{})
    require(isinstance(sources,dict) and len(sources.keys() | {source_id})<=100,
            'acquisition_limit','At most 100 external sources per state')
    previous = sources.get(source_id)
    if previous is not None:
        require(isinstance(previous,dict) and previous.get('provider')==manifest['provider']
                and previous.get('object_id')==binding.get('object_id'),
                'conflict','Source belongs to a different object or connector')
        if binding:
            require(previous.get('job_id')!=job_id or previous.get('capture_hash')==digest(manifest),
                    'conflict','The same capture job cannot publish different evidence')
            require(previous.get('source_revision')!=manifest['source_revision']
                    or previous.get('content_sha256')==binding['content_sha256'],
                    'conflict','The same native revision cannot change its bytes')
    refs=_subset_refs(state['context'].get('requirement_refs',[]),manifest['requirement_refs'])
    _subset_refs(change.get('requirement_refs',[]),refs)
    session=client.call('development_state',{'session_id':state['session_id']})['session']
    prefix='imports/'+source_id+'/'
    files={prefix+'payload/'+name:base64.b64encode(raw).decode() for name,raw in bundle['files'].items()}
    files[prefix+'manifest.json']=base64.b64encode(canonical(manifest).encode()).decode()
    from ..development import in_scope
    removed = sorted(p for p in before['manifest'] if p.startswith(prefix) and p not in files)
    require(all(in_scope(p,change['write_scope']) for p in [*files,*removed]),
            'scope_denied','Import paths outside approved write scope')
    require(len(before['manifest'].keys() | files.keys())-len(removed)<=10000,
            'acquisition_limit','Import would exceed the snapshot limit')
    request={'files':files,'zone':session['zone'], 'capture_scope':'selected_external_source',
        'source':{'provider':manifest['provider'],'source_id':source_id,'capture_hash':digest(manifest),**binding},
        'missing_dependencies':manifest['missing']}
    raw=client.call('capture_artifact',request,key+':raw:'+digest(request))
    # Same-source files absent from the new capture are removed, other project files survive.
    assembled={name:[{'revision_id':raw['revision_id'],'path':name}] for name in files}
    merge = {'files':{},'assembled_files':assembled,'zone':session['zone'],
        'capture_scope':'development_state_with_external_capture','missing_dependencies':manifest['missing']}
    if before.get('parent_capture_version')==1:
        merge['parent'] = dict(change_id=change_id,version=version,revision_id=state['snapshot'],
                               manifest_sha256=digest(before['manifest']),remove=removed,
                               link_plain=True,receipt_only=True)
    else:
        assembled.update({name:([{'revision_id':part['revision_id'],'path':part['path']} for part in info['chunks']]
                        if 'chunks' in info else [{'revision_id':state['snapshot'],'path':name}])
                   for name,info in before['manifest'].items() if not name.startswith(prefix)})
    combined=client.call('capture_artifact',merge,key+':merge:'+digest(merge))
    sources[source_id]={**binding,'provider':manifest['provider'],'manifest_path':prefix+'manifest.json',
        'capture_hash':digest(manifest),'requirement_refs':refs,'verification':'unverified',
        'source_revision':manifest['source_revision'],'missing':manifest['missing']}
    # Core checks current change/version and permissions atomically at checkpoint.
    # Stale requirements may be captured as history; existing execution guards still hold them.
    arguments={'change_id':change_id,'version':version,'snapshot':combined['revision_id'],
        'summary':'External source captured: '+source_id,
        'rationale':'Preserve original bytes and explicit requirement links for review; no physical pass inferred',
        'unfinished':state['unfinished'],'work_status':'paused','context':context,
        'capture':{'scope':'selected_external_source','missing':manifest['missing']}}
    if binding:
        arguments['external_run'] = dict(object_id=object_id,job_id=job_id)
        if attempts is not None:
            arguments['external_run']['attempts'] = attempts
    saved={'fingerprint':fingerprint,'arguments':arguments}
    try:
        import os
        fd=os.open(journal,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as f:
            f.write(canonical(saved));f.flush();os.fsync(f.fileno())
    except FileExistsError:
        require(parse_json(read_file(journal.parent,journal.name))==saved,'idempotency_mismatch','Concurrent publication differs')
    return client.call('checkpoint_change',arguments,key+':checkpoint')
