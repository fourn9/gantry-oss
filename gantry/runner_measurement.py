"""Acquire one approved physical-plan observation in a fresh input projection.

The trusted local operation can access its OS account. Project file dependencies
are the operator's declared scope, not syscall tracing or a sandbox guarantee.
"""
import hashlib
import json
from pathlib import Path
import tempfile

from .development import in_scope
from .model import canonical, digest, Fault, require
from .physical_evidence import evaluate, measurement_check, scoped_measurement_plan
from .physical_execution import read, write_evidence_file


def _hash(raw):
    return hashlib.sha256(raw).hexdigest()


def _runtime_hashes(definition):
    observed = {}
    for name, expected in definition['runtime_files'].items():
        path = Path(name)
        require(path.is_file(), 'runtime_unavailable', 'Missing installed file: ' + name)
        with path.open('rb') as f:
            hasher = hashlib.sha256()
            for block in iter(lambda: f.read(1024**2), b''):
                hasher.update(block)
            value = hasher.hexdigest()
        require(value == expected, 'runtime_changed', 'Installed file differs from the approved digest: ' + name)
        observed[name] = value
    return observed


def _problem(exc):
    if isinstance(exc, Fault):
        return (exc.code + ': ' + str(exc))[:500]
    return 'invalid_measurement_file: ' + type(exc).__name__


def prepare(root, journal, manifest):
    """Copy and verify only this check's inputs before writing launch intent."""
    definition = journal['recipe']['measurement']
    name = definition['plan_path']
    workspace = root/'workspace'
    scratch = Path(tempfile.mkdtemp(prefix='measurement-', dir=root))
    record = {'version': 1, 'execution_id': journal['execution']['id'], 'job_id': journal['job_id'],
              'plan_path': name, 'plan_sha256': definition['plan_sha256'], 'check_id': definition['check_id'],
              'inputs': {}, 'runtime_files': {}, 'report_path': None, 'report_sha256': None, 'problems': []}
    journal.update(measurement_workspace=scratch.name, measurement=record)
    try:
        require(journal['execution'].get('input_state'), 'input_state_missing', 'Immutable development state required')
        raw = read(workspace, name, 1024**2)
        require(_hash(raw) == manifest.get(name, {}).get('hash') == definition['plan_sha256'], 'plan_changed',
                'Frozen measurement plan differs from the approved digest')
        plan = json.loads(raw)
        canonical(plan)
        check = measurement_check(plan, definition['check_id'], name)
        scoped = scoped_measurement_plan(plan, check)
        if scoped is not None:
            raw = canonical(scoped).encode()
            record['check_plan_sha256'] = _hash(raw)
        inputs = check['inputs']
        report = check['report']
        require(report in journal['contract']['expected_outputs'] and report in journal['contract']['completion']['required_files']
                and in_scope(report, journal['contract']['write_scope']), 'scope_denied',
                'Measurement report must be an authorized required output')
        record['report_path'] = report
        journal['previous_report_hash'] = manifest.get(report, {}).get('hash', 'absent')
        total = len(raw)
        for path in [name, *inputs]:
            if path != name:
                require(path in manifest, 'input_missing', 'Missing measurement input: ' + path)
                raw = read(workspace, path)
                total += len(raw)
                require(total <= 256*1024**2, 'acquisition_limit', 'Measurement inputs exceed 256 MiB')
                observed = _hash(raw)
                require(observed == manifest[path]['hash'], 'input_changed', 'Measurement input differs: ' + path)
                record['inputs'][path] = observed
            target = scratch/path
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('xb') as f:
                f.write(raw)
        require(not (scratch/report).exists(), 'invalid_input', 'Report path aliases a measurement input')
        (scratch/report).parent.mkdir(parents=True, exist_ok=True)
        evaluate(check, None, record['inputs'])
        record['runtime_files'] = _runtime_hashes(definition)
    except (Fault, OSError, ValueError, OverflowError, RecursionError) as exc:
        record['problems'].append(_problem(exc))


def collect(root, journal):
    """Accept a fresh report only from a successful run on unchanged inputs."""
    record = journal['measurement']
    if record['problems']:
        return
    try:
        require(journal['execution_status'] == 'completed' and journal['exit_code'] == 0,
                'operation_failed', 'No successful process completion')
        scratch = root/journal['measurement_workspace']
        visible_plan_hash = record.get('check_plan_sha256', record['plan_sha256'])
        for name, expected in {**record['inputs'], record['plan_path']: visible_plan_hash}.items():
            require(_hash(read(scratch, name)) == expected, 'input_changed', 'Input changed during the operation: ' + name)
        _runtime_hashes(journal['recipe']['measurement'])
        report = record['report_path']
        raw = read(scratch, report, 1024**2)
        output = json.loads(raw)
        canonical(output)
        plan = json.loads(read(scratch, record['plan_path'], 1024**2))
        check = next(c for c in plan['checks'] if isinstance(c, dict) and c.get('id') == record['check_id'])
        evaluation = evaluate(check, output, record['inputs'])
        require(evaluation['status'] in ('pass', 'fail'), 'measurement_unknown', ', '.join(evaluation['reasons']))
        record['report_sha256'] = _hash(raw)
        return raw
    except (Fault, OSError, ValueError, OverflowError, RecursionError) as exc:
        record['problems'].append(_problem(exc))


def publish(root,journal,raw):
    from .observation import sync
    record = journal['measurement']
    report = record['report_path']
    workspace = root/'workspace'
    target = workspace/report
    require(not any(p.is_symlink() for p in (target, *target.parents) if p.is_relative_to(workspace)),
            'scope_denied', 'Report path traverses a symlink')
    value = _hash(raw)
    previous = _hash(read(workspace, report)) if target.exists() else 'absent'
    if previous != value:
        require(previous == journal['previous_report_hash'], 'stale_basis', 'Report destination changed')
        write_evidence_file(target, raw)
        sync(target.parent)


def select_inputs(client,journal):
    """Negotiate an input projection only for a single approved observation."""
    cfg = journal['recipe'].get('measurement')
    contract = journal['contract']
    if not (cfg and cfg['input_coverage']=='declared_complete' and journal.get('publication_version')==1
            and journal['execution'].get('input_state') and len(contract['expected_outputs'])==1
            and contract['expected_outputs']==contract['completion']['required_files']):
        return None
    revision = journal['execution']['input_snapshot']
    try:
        result = client.call('restore_artifact',dict(revision_id=revision, metadata_only=True,
            check_inputs={k:cfg[k] for k in ('plan_path','plan_sha256','check_id')}))
    except Fault as exc:
        if exc.code in {'plan_changed','measurement_plan_invalid','measurement_inputs_invalid',
                        'component_inputs_incomplete','report_not_declared'}:
            # Retain legacy diagnostics when a saved plan cannot be projected.
            return None
        raise
    require(result['revision_id']==revision,'stale_basis','Unexpected measurement revision')
    if (result['report']!=contract['expected_outputs'][0]
            or contract['completion'].get('verdict_file',result['report'])!=result['report']):
        return None
    return result['manifest']['files']


def projected_output(root,journal,fingerprint):
    if journal['execution_status']!='completed':
        return {'kind':'unchanged'}
    record = journal['measurement']
    expected = {**record['inputs'],record['plan_path']:record['plan_sha256'],
                record['report_path']:record['report_sha256']}
    require(fingerprint(root/'workspace')==digest(expected) and not journal['outbox'],
            'stale_basis','Unexpected input, rename, or deletion in projected workspace')
    return {'kind':'observation','step_id':journal['observation']['id']}
