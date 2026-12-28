"""Guarded main-workspace operations under an existing connection capability.

The caller owns the branch lock. Every mutation still goes through the normal
operation authorization, journal and checkpoint mechanisms.
"""
import base64
import hashlib

from . import candidate_guard as guard, engineering_progress
from .connection_policy import covered, safe_path
from .model import Fault, canonical, digest, require
from .project_connect import load, private_dir, save
from .project_files import inventory, write_file


def _clean(project, context):
    plan = context['connection']['plan']
    require(plan['mode'] == 'work-capable', 'unauthorized', 'Work-capable connection required')
    payload, hashes, omitted = inventory(project.root, plan['paths'])
    saved = {p: f['hash'] for p, f in context['development']['manifest'].items()}
    require(hashes == saved and not any(
            x['path'] == p or (p.endswith('/') and x['path'].startswith(p))
            for x in omitted for p in plan['paths']),
            'stale_basis', 'Inspect the working tree and checkpoint or restore the approved files')
    pinned = {p: h for p, h in plan['files'].items() if not covered(p, plan['write_paths'])}
    require(pinned == {p: h for p, h in hashes.items() if not covered(p, plan['write_paths'])},
            'stale_basis', 'Read-only dependencies changed, renew the approved baseline')
    return payload, hashes


def _view(project, paths):
    context = project.context()
    obj = context['connection']
    plan = obj['plan']
    detail = context['development']
    state = detail['state']
    payload, hashes = _clean(project, context)
    require(len(set(paths)) == len(paths) and all(safe_path(p) in hashes and
            covered(p, plan['write_paths']) for p in paths), 'scope_denied', 'Select distinct editable inputs')
    inputs = {p: guard.text(base64.b64decode(payload[p])) for p in paths}
    require(len(canonical(inputs).encode()) <= guard.LIMIT, 'invalid_input', 'Choose smaller inputs')
    forecast = None
    path = plan['delegation'].get('progress_path')
    # Scoped project tokens cannot inspect an external requirement registry.
    # Never infer that linked requirements outside this surface are current.
    hold = bool(state['context'].get('requirement_refs') or (detail.get('tool_inputs') or {}).get('blocked'))
    if path:
        raw = base64.b64decode(payload[path])
        forecast = engineering_progress.project_saved(raw, detail, path, lambda: hold)
        if guard.permitted(forecast, saved=True):
            if any(covered(p, plan['write_paths']) for p in engineering_progress.premises(raw)):
                forecast = {'status': 'mutable_premises', 'verified': False, 'formal_adoption': False}
    actions = []
    if plan['commands'] and not hold:
        if guard.permitted(forecast, saved=False):
            actions.append('project_prepare_candidate')
        if guard.permitted(forecast, saved=True):
            actions.append('project_check_saved')
    policy = {k: plan['delegation'][k] for k in ('goal', 'constraints', 'hold', 'done')}
    result = {'inputs': inputs, 'state_id': state['id'], 'progress': forecast, 'actions': actions,
              'commands': sorted(plan['commands']), 'delegation': policy, 'status': detail['status'],
              'external_context_required': hold, 'formal_adoption': False, 'verified': False}
    result['work_basis'] = digest([obj['id'], obj['plan_hash'], hashes, result])
    return result, hashes


def _part(key, step):
    return 'candidate-' + digest([key, step])


def _apply(project, args, key, work, hashes, updates):
    state_id = work['state_id']
    changed = {}
    try:
        for p, raw in updates.items():
            change = {'path': p, 'content': raw.decode(), 'expected_hash': hashes[p]}
            edit = project._operate_locked('edit', change, _part(key, ['edit', p]), expected_state=state_id)
            changed[p] = edit['sha256']
            hashes[p] = edit['sha256']
    except Exception:
        # Roll back only our writes, and only before a checkpoint was attempted.
        # Concurrent user edits and uncertain commits always survive.
        for p, h in changed.items():
            try:
                write_file(project.root, p, work['inputs'][p].encode(), h)
            except (Fault, OSError):
                pass
        raise
    checkpoint = project._operate_locked('checkpoint', {
        'expected_state': state_id, 'summary': 'Saved scoped candidate', 'rationale': args['rationale'],
        'unfinished': ['Local check pending at capture', 'Review and independent acceptance outstanding']
    }, _part(key, 'save'), expected_hashes=hashes, expected_state=state_id)
    return checkpoint['state']['id']


def perform(project, action, a, key):
    work, hashes = _view(project, a['paths'])
    if action == 'work':
        return guard.changed(work, a)
    journal = private_dir(project.meta/'operations')/(hashlib.sha256(key.encode()).hexdigest()+'.json')
    fingerprint = digest({'action': action, 'args': a})
    if journal.exists():
        row = load(journal)
        require(row['fingerprint'] == fingerprint, 'idempotency_mismatch', 'Use the original candidate request')
        require(row['phase'] == 'completed', 'operation_uncertain',
                'Check saved state, file hashes and operation receipts before using a fresh ID')
        require(row['basis_after'] == work['work_basis'], 'stale_basis', 'The checked draft changed')
        return row['result']
    require(a['work_basis'] == work['work_basis'], 'stale_basis', 'Refresh project_work before acting')
    name = 'project_' + action.replace('-', '_')
    require(name in work['actions'], 'mode_disabled', 'Resolve the blocked plan or use the regular project workflow')
    require(a['command'] in work['commands'], 'reauthorization_required', 'Select an approved command')
    require(a['rationale'].strip(), 'invalid_input', 'Explain the check')
    updates = guard.replacements(work['inputs'], a['edits']) if action == 'prepare-candidate' else {}
    row = {'fingerprint': fingerprint, 'phase': 'started', 'before': work['state_id']}
    save(journal, row)
    state = _apply(project, a, key, work, hashes, updates) if updates else work['state_id']
    row.update(phase='checking', state=state)
    save(journal, row)
    observed = project._operate_locked('test', {'command': a['command']}, _part(key, 'test'),
                                       expected_hashes=hashes, expected_state=state)
    receipt = observed['receipt']
    current, latest = _view(project, a['paths'])
    require(latest == hashes and state == current['state_id'] == receipt['state_id']
            and receipt['input_hash'] == digest(hashes), 'stale_basis', 'Checked input or draft changed')
    status = ('incomplete' if observed['reason'] else 'completed' if observed['exit_code'] == 0 else 'failed')
    check = {k: observed[k] for k in ('exit_code', 'reason', 'seconds', 'sandbox')}
    check.update(status=status, scope='command_exit_only', command=a['command'], receipt_id=receipt['id'], input_hash=receipt['input_hash'],
                 output_hash=receipt['output_hash'], output=observed['output'][:8192],
                 truncated=len(observed['output']) > 8192, evidence_kind=receipt['evidence_kind'])
    result = {'state_id': state, 'work_basis': current['work_basis'], 'check': check,
              'verified': False, 'formal_adoption': False, 'review': 'not_requested'}
    save(journal, {**row, 'phase': 'completed', 'basis_after': current['work_basis'], 'result': result})
    return result
