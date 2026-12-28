"""Record a completed raw observation separately from its publication.

A checkpoint is never a terminal execution or an acceptance. Core independently
binds the underlying Supervisor receipt, the approved operation, and its result.
"""
import base64
import os
import tempfile
from .model import digest, require
from .physical_evidence import validate_measurement_recipe
from .physical_execution import read


def save(root, raw):
    fd, tmp = tempfile.mkstemp(dir=root)
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,root/'observation.bin')
        sync(root)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def sync(root):
    fd = os.open(str(root),os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def register(client, root, j):
    from .model import canonical
    record = j['measurement']
    key = j['execution']['id']+':observation'
    raw = read(root,'observation.bin',1024**2)
    require(digest_bytes(raw)==record['report_sha256'],'integrity_error','Observation changed')
    files = {'observation.bin':raw, 'measurement.json':canonical(record).encode(),
             'receipt.json':read(root,'receipt.json',65536), 'recipe.json':canonical(j['recipe']).encode()}
    snap = client.call('capture_artifact',dict(zone=j['zone'],capture_scope='runner_observation_v1',
        files={name:base64.b64encode(data).decode() for name,data in files.items()}),key+':files')
    step = client.call('record_execution_step',dict(execution_id=j['execution']['id'],kind='measurement',
        snapshot=snap['revision_id'],summary='Bound observation before publication',
        capture=dict(scope='terminal_process',missing=[]),hypothesis='No verification or adoption implied',
        rationale='Resume publication without repeating a completed observation'),key+':step')
    return {'id':step['id'],'snapshot':step['snapshot'],'sha256':record['report_sha256']}


def digest_bytes(raw):
    import hashlib
    return hashlib.sha256(raw).hexdigest()


def recover(client,root,j):
    """Recheck the lease before a retry, even when the capture ACK was lost."""
    execution = j['execution']
    active = client.call('development_state',{'session_id':execution['session_id']})
    current = next((row for row in active['executions'] if row['id']==execution['id']),None)
    marker = j['observation']
    require(current and current['continuation_allowed'] and current.get('observation_step')==marker['id']
            and current['input_snapshot']==execution['input_snapshot']
            and current['recipe_hash']==digest(j['recipe']), 'stale_basis','Reconcile expired measurement authority')
    if (root/'observation.bin').exists():
        raw = read(root,'observation.bin',1024**2)
    else:
        saved = client.call('read_artifact_chunk',dict(revision_id=marker['snapshot'],path='observation.bin',index=0))
        raw = base64.b64decode(saved['content'],validate=True)
    require(digest_bytes(raw)==marker['sha256']==j['measurement']['report_sha256'],
            'integrity_error','Recovered result differs from the recorded measurement')
    return raw


def bind(service,s,actor,e,snapshot):
    from .measurement_evidence import _saved_json, _observation
    from .requirement_traceability import stale_refs
    session = service._dev_session(s,actor,e['session_id'])
    c = service._dev_get(s,'dev_contracts',e['contract_id'])
    require(e.get('input_state') and e['status']=='running' and not e.get('observation_step')
            and e['policy_version']==session['version'] and e['generation']==session['generation']
            and session['recipes'].get(e['recipe'])==e['recipe_hash'] and e['deadline']>=service.clock()
            and not service._external_blocks(s,c) and not stale_refs(s,c.get('requirement_refs',[])),
            'stale_basis','Observation requires a current, delegated execution')
    source = service._dev_artifact(s,snapshot)
    require(source['zone']==session['zone'],'scope_denied','Capture must stay in the execution zone')
    files = source['data']['files']
    recipe = _saved_json(service,files,'recipe.json',131072)
    require(digest(recipe)==e['recipe_hash'],'recipe_hash_mismatch','Recipe differs from execution')
    config = validate_measurement_recipe(recipe)
    before = service._manifest(s,e['input_snapshot'])
    cap = _saved_json(service,files,'measurement.json',131072)
    report = cap.get('report_path')
    service.store.safe_name(report)
    require('observation.bin' in files and report in c['completion']['required_files']
            and e.get("origin")=="delegated",
            'invalid_input','Expected one bound report')
    row = {k:config[k] for k in ('plan_path','plan_sha256','check_id')}
    row.update(bindings={},capture_reasons=[])
    _observation(service,row,e,c,config,(before,{**before,report:files['observation.bin']},files),
                 s['dev_states'][e['input_state']]['context'],checkpoint=True)
    require(all(row.get(k)==v for k,v in c.get('inspection_target',{}).items()),
            'measurement_scope_mismatch','Check differs from contract')
    terminal = _saved_json(service,files,'receipt.json',65536)
    return dict(state_id=e['input_state'],execution_id=e['id'],job_id=cap['job_id'],
                started_at=terminal.get('started_at'),finished_at=terminal.get('finished_at'),
                input_snapshot=e['input_snapshot'],recipe_hash=e['recipe_hash'],verification=False,**row)
