"""Transport only declared measurement inputs. Materialize one verified output atomically.

There is no client-specified parent, patch dictionary, list of deletions or
arbitrary source revision. Never use this mode for a general editing command.
"""
import stat
from .development import in_scope
from .model import digest, require, uid
from .physical_evidence import measurement_check
from .requirement_traceability import stale_refs


def selection(core, revision, args):
    from .measurement_evidence import _saved_json
    params = args['check_inputs']
    require(args.get('metadata_only'), 'invalid_input', 'Request check metadata only')
    files = revision['data']['files']
    name = core.store.safe_name(params['plan_path'])
    require(files.get(name,{}).get('hash')==params['plan_sha256'],
            'plan_changed', 'Use the pinned plan')
    plan = _saved_json(core,files,name,1024**2)
    check = measurement_check(plan,params['check_id'],name)
    paths = [name,*check['inputs']]
    selected = {path:files[path] for path in paths if path in files}
    require(sum(info['size'] for info in selected.values())<=256*1024**2,
            'acquisition_limit','Selected inputs exceed the measurement limit')
    return dict(revision_id=revision['revision_id'],manifest=dict(files=selected),
                report=check['report'], prior_report=files.get(check['report'],{}).get('hash'),
                missing=[path for path in paths if path not in files])


def _bound_artifact(core,s,actor,revision,zone):
    artifact = core._dev_artifact(s,revision)
    current = s['entries'].get(artifact['id'])
    require(current and current['zone']==zone==artifact['zone'],
            'scope_denied','Publication may not inherit another zone')
    core.zone_write(actor,zone)
    return artifact['data']['files']


def _verify_files(core,s,actor,zone,files):
    """A mutable local blob store cannot certify integrity from size or mtime."""
    sources = {}
    checked = set()
    for info in files.values():
        for part in info.get('chunks',[]):
            ref = part['revision_id']
            if ref not in sources:
                sources[ref] = _bound_artifact(core,s,actor,ref,zone)
            original = sources[ref].get(part['path'])
            require(original and 'chunks' not in original and original['hash']==part['hash']
                    and original['size']==part['size'], 'integrity_error','Inherited part mismatch')
        identity = digest(info)
        if identity in checked:
            continue
        for part in core.store.file_parts(info):
            try:
                mode = (core.store.blobs/part['hash']).lstat().st_mode
            except OSError:
                mode = 0
            require(stat.S_ISREG(mode),'artifact_missing','Inherited evidence is unavailable')
        for _ in core.store.verified_parts(info):
            pass
        checked.add(identity)


def materialize(core,s,actor,e,d,a,effects,con):
    """Called in the same transaction as submission and final scope checks."""
    spec = a['output_snapshot']
    require(e['origin']=='delegated' and e.get('input_state') and a.get('measurement_capture'),
            'invalid_input','Only delegated measurements may publish a projection')
    if spec['kind']=='unchanged':
        require('step_id' not in spec and a['execution_status']!='completed' and not e.get('observation_step'),
                'invalid_input','Unchanged input may only record an unsuccessful measurement')
        return e['input_snapshot']
    require(e.get('observation_step') and spec.get('step_id')==e['observation_step']
            and a['execution_status']=='completed' and a['exit_code']==0 and not a['capture']['missing'],
            'evidence_invalid','A completed, bound observation is required')
    c = core._dev_get(s,'dev_contracts',e['contract_id'])
    step = core._dev_get(s,'dev_steps',e['observation_step'])
    row = step['observation']
    report = row['report_path']
    require(e['status']=='running' and c['status']=='running' and e['id']==c['attempts'][-1]
            and e['policy_version']==d['version'] and e['generation']==d['generation']
            and actor['id'] in d['actors'] and d['mode']=='execute'
            and d['recipes'].get(e['recipe'])==e['recipe_hash'] and core.clock()<=e['deadline']
            and not core._external_blocks(s,c) and not stale_refs(s,c.get('requirement_refs',[]))
            and all(core._dependency_current(s,actor,s['dev_contracts'][dep],d) for dep in c['dependencies']),
            'stale_basis','Refresh the measurement authority before publishing')
    require(row['state_id']==e['input_state'] and row['input_snapshot']==e['input_snapshot']==c['input_snapshot']
            and s['dev_states'][e['input_state']]['snapshot']==e['input_snapshot']
            and step['execution_id']==row['execution_id']==e['id'] and step['attempt_id']==e['attempt_id']
            and row['recipe_hash']==e['recipe_hash'] and row['status'] in {'pass','fail'}
            and all(row[k]==a['measurement_capture'][k] for k in ('plan_path','check_id'))
            and c['expected_outputs']==c['completion']['required_files']==[report]
            and c['completion'].get('verdict_file',report)==report
            and in_scope(report,c['write_scope']) and in_scope(report,d['write_scope']),
            'scope_denied','Only this execution’s single declared report can be published')
    zone = d['zone']
    original = _bound_artifact(core,s,actor,e['input_snapshot'],zone)
    raw = _bound_artifact(core,s,actor,step['snapshot'],zone)
    require(a.get('logs_snapshot'),'evidence_invalid','Final receipt is required')
    logs = _bound_artifact(core,s,actor,a['logs_snapshot'],zone)
    require(raw['observation.bin']['hash']==row['report_sha256'] and all(
        raw[k]['hash']==logs.get(k,{}).get('hash') for k in ('recipe.json','measurement.json','receipt.json')),
        'evidence_invalid','Final receipt differs from registered evidence')
    _verify_files(core,s,actor,zone,original)
    _verify_files(core,s,actor,zone,raw)
    _verify_files(core,s,actor,zone,logs)
    files = {**original,report:raw['observation.bin']}
    require(len(files)<=10000 and sum(f['size'] for f in files.values())<=1024**3,
            'acquisition_limit','Output exceeds saved artifact limits')
    # Keep references on all unchanged paths, including multipart origins.
    from .manifest_store import index_child
    index_child(con,e['input_snapshot'],original,files,[report])
    source = dict(parent_snapshot=e['input_snapshot'],observation_step=step['id'],
                  execution_id=e['id'],report_path=report)
    child = core._entry(uid('artifact'),'artifact_snapshot',zone,
        dict(files=files,source=source,restorable=True,capture_scope='measurement_report_on_verified_parent',
             missing_dependencies=list(s['revisions'][e['input_snapshot']]['data'].get('missing_dependencies',()))),None)
    # Do not mark this as a runner_capture. It contains inherited files.
    core._save_entry(s,effects,child)
    return child['revision_id']
