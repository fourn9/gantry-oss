"""Bound mechanical steps to an owner policy and a Bot's explicit decision."""
import hashlib
import json
import re

from .model import Fault, canonical, digest, require
from .project_files import read_file


def validate_policy(config):
    policy = config['work_assist']
    require(config.get('agent_loop') is True and config.get('workflow') == 'bot_development'
            and isinstance(policy, dict) and set(policy) <= {'auto_check', 'planning_path', 'reflection_delay_seconds'}, 'invalid_input',
            'Work assistance requires an explicit development action loop policy')
    if 'reflection_delay_seconds' in policy:
        delay = policy['reflection_delay_seconds']
        require('auto_check' in policy and type(delay) is int and 1 <= delay <= 300,
                'invalid_input', 'Defer a requested measurement reflection by at most 300 seconds')
    if 'planning_path' in policy:
        from .store import Store
        path = policy['planning_path']
        require(isinstance(path, str) and len(path) <= 2000, 'invalid_input', 'Invalid planning path')
        Store.safe_name(path)
    if 'auto_check' in policy:
        spec = policy['auto_check']
        mapping = config.get('tool_evidence')
        require(isinstance(spec, dict) and set(spec) == {'tool', 'plan_sha256'}
                and isinstance(mapping, dict) and isinstance(spec['tool'], str) and spec['tool'] in mapping
                and isinstance(spec['plan_sha256'], str) and re.fullmatch('[0-9a-f]{64}', spec['plan_sha256']),
                'invalid_input', 'Pin a single mapped verification tool and an exact saved plan hash')


def _blocked(full):
    task = full['task']
    progress = full.get('work_progress')
    return (task.get('studio_mode') == 'ask' or task.get('reply_request_id') or full.get('production')
            or (progress is not None and progress['status'] not in ('common', 'conditional'))
            or (progress is not None and progress.get('consultation', {}).get('required'))
            or full.get('replan_required') or task.get('experience_check')
            or any(m['blocking'] and m['status'] != 'resolved' for m in full['messages'])
            or any(q['status'] == 'open' for q in full.get('consultations', [])))


def _receipt(action, args, reason, intent_hash):
    return {'provider': {'kind': 'guarded_progress', 'reason': reason, 'intent_hash': intent_hash},
            'output': {'action': action, 'arguments_json': canonical(args), 'rationale': reason}}


def measurement(full, config, workspace, number):
    """Issue only a first, fully mapped measurement. The verifier interprets the result."""
    policy = config.get('work_assist', {}).get('auto_check')
    task = full['task']
    request = task.get('measurement_request')
    if (not policy or number or not request or task['attempt'] != 1 or task['discussion_version']
            or task.get('output_state') or _blocked(full)):
        return None
    mapping = config['tool_evidence'][policy['tool']]
    path = mapping['plan_path']
    manifest = full['development']['manifest']
    if (request['plan'] != {'path': path, 'sha256': policy['plan_sha256']}
            or manifest.get(path, {}).get('hash') != policy['plan_sha256']
            or request['state_id'] != full['development']['state']['id']):
        return None
    # A mapped tool publishes the entire plan. Never expand a partial request.
    try:
        raw = read_file(workspace, path)
        if hashlib.sha256(raw).hexdigest() != policy['plan_sha256']:
            return None
        checks = json.loads(raw)['checks']
        if len(checks) != len(request['check_ids']) or {x['id'] for x in checks} != set(request['check_ids']):
            return None
    except (ValueError, TypeError, KeyError, RecursionError, OSError, Fault):
        return None
    return _receipt('tool', {'name': policy['tool']}, 'delegated_measurement', digest([task['id'], request, policy]))


def guard_workspace(full, workspace):
    from .bot_execution import safe_fingerprint
    expected = digest({p: info['hash'] for p, info in full['development']['manifest'].items()})
    require(safe_fingerprint(workspace) == expected, 'stale_basis', 'Refresh the exact saved workspace')

# The model specifies every edit, the recipient and the question. The Worker
# copies the exact hashes/IDs and advances only through the ordinary actions.
TEXT = {'type': 'string', 'minLength': 1, 'maxLength': 512}
PREPARE = {'type': 'object', 'additionalProperties': False,
           'required': ['edits', 'verify_with', 'question'],
           'properties': {'verify_with': TEXT, 'question': {**TEXT, 'maxLength': 2000},
             'edits': {'type': 'array', 'minItems': 1, 'maxItems': 4, 'items': {
                 'type': 'object', 'additionalProperties': False, 'required': ['path', 'content'],
                 'properties': {'path': TEXT, 'content': {'type': 'string', 'maxLength': 16384}}}}}}

GUIDE = ('If ready, prepare_candidate takes edits [{path,content}] (complete new text of 1–4 shown '
         'editable inputs), verify_with (independent Bot ID) and question. This saves the chosen edits, '
         'then requests the frozen checks on those bytes and waits for that Bot. The Worker binds hashes, '
         'state and report paths. Inspect the answer and submit separately. Never assumes a pass.')


def _manager(full):
    task = full['task']
    return (task.get('submission_checks', {}).get('independent') and task.get('submission_plan')
            and not _blocked(full)
            and not any(c['status'] not in {'completed', 'failed', 'blocked', 'cancelled'}
                        for c in full['children']))


def _bound_plan(full, workspace):
    """Read only an exact, complete, previously validated assignment plan."""
    task = full['task']
    pin = task['submission_plan']
    raw = read_file(workspace, pin['path'])
    require(hashlib.sha256(raw).hexdigest() == pin['sha256'], 'invalid_input', 'Refresh the frozen plan')
    checks = json.loads(raw)['checks']
    require({c['id'] for c in checks} == set(task['submission_checks']['check_ids']),
            'invalid_input', 'Use manual steps for partial plans')
    inputs = {p for c in checks for p in c['inputs']}
    reports = {c['report'] for c in checks}
    from .development import in_scope
    require(len(inputs) <= 100 and not (reports & inputs) and pin['path'] not in (reports | inputs)
            and all(in_scope(path, task['write_scope']) for path in reports),
            'scope_denied', 'Reports must be scoped and distinct from the plan and inputs')
    return inputs, reports


def _inline_hashes(full, shown, inputs):
    from .development import in_scope
    hashes = {}
    for path, text in shown.items():
        if path not in inputs or not in_scope(path, full['task']['write_scope']):
            continue
        current = hashlib.sha256(text.encode()).hexdigest()
        if current == full['development']['manifest'].get(path, {}).get('hash'):
            hashes[path] = current
    return hashes


def offer(context, full, workspace):
    """Only show the shortcut for small, complete files on an independent assignment."""
    _include_return(context, full)
    if not _manager(full):
        return
    try:
        inputs, reports = _bound_plan(full, workspace)
    except (Fault, OSError, ValueError, RecursionError):
        return
    editable = _inline_hashes(full, context['files'], inputs)
    if editable and len(canonical(editable).encode()) < 4096 and len(canonical(context).encode()) < 470000:
        context['editable_inputs'] = editable
        context['action_schemas']['prepare_candidate'] = PREPARE
        context['action_guide']['prepare_candidate'] = GUIDE
        context['instruction'] += ' For a chosen design prefer prepare_candidate when eligible. ' + GUIDE


def _include_return(context, full):
    """Supply the exact latest reviewer report, including failures. Never change its evidence status."""
    review = full.get('submission_review') or {}
    current = review.get('candidate_state_id')
    rows = review.get('returns', [])
    if not current or not rows or rows[0].get('input_state') != current:
        return
    for original, shown in zip(full['children'], context['children']):
        if original['id'] != rows[0]['verification_task_id'] or original['id'] != shown['id']:
            continue
        ref = shown.get('reports_detail_reference')
        if not ref or not original.get('reports'):
            return
        report = original['reports'][-1]['report']
        if len(canonical(report).encode()) > 8000 or len(canonical(context).encode()) > 458000:
            return
        shown['reports'][-1]['report'] = report
        ref.update(current_report_complete=True, omitted_details=len(original['reports']) > 1,
                   instruction='Latest authored report included. Retrieve earlier reports or underlying records '
                   'for omitted history. Use submission_review for current evidence status.')
        ref.pop('preview_fields', None)
        return


def _delegable(full, target, paths):
    from .development import in_scope
    task = full['task']
    team = {item['binding']['bot_id']: item for item in full['team']}
    seen = set()
    while target and target not in seen:
        node = team.get(target)
        if not node or not node['bot']['enabled'] or not node['binding']['enabled']:
            return False
        binding = node['binding']
        if target == task['bot_id']:
            return bool(seen and binding['can_assign'] and binding['principal_id'] == task['principal_id'])
        if not seen and (binding['principal_id'] == task['principal_id']
                         or not all(in_scope(p, binding['write_scope']) for p in paths)):
            return False
        seen.add(target)
        target = node['bot'].get('parent_bot_id')
    return False


def prepare(full, shown, workspace, args):
    from .contracts import validate
    from .connection_policy import clean_bytes
    validate(args, PREPARE)
    require(_manager(full) and 'prepare_candidate' in shown['action_schemas'],
            'scope_denied', 'No independent candidate request available')
    guard_workspace(full, workspace)
    task = full['task']
    inputs, reports = _bound_plan(full, workspace)
    paths = [e['path'] for e in args['edits']]
    hashes = _inline_hashes(full, shown['files'], inputs)
    require(len(set(paths)) == len(paths) and set(paths) <= set(hashes),
            'scope_denied', 'Use distinct editable inputs from the exact shown revision')
    require(_delegable(full, args['verify_with'], reports),
            'scope_denied', 'Choose a separate authorized verifier in your reporting line')
    try:
        require(len(canonical(args).encode()) <= 48000, 'invalid_input', 'Reduce the candidate size')
    except UnicodeError:
        raise Fault('invalid_input', 'Use valid UTF-8 text') from None
    before = {p: m['hash'] for p, m in full['development']['manifest'].items()}
    steps = []
    for edit in args['edits']:
        path = edit['path']
        target = hashlib.sha256(clean_bytes(edit['content'].encode())).hexdigest()
        if target != hashes[path]:
            before[path] = target
            steps.append({'edit': {**edit, 'expected_hash': hashes[path]}, 'after': digest(before)})
    require(steps, 'invalid_input', 'Candidate does not change the shown inputs')
    assignment = {'kind': 'verify', 'bot_id': args['verify_with'], 'title': 'Independent verification',
                  'completion': [args['question']], 'write_scope': sorted(reports), 'request_measurement': True,
                  'dependencies': sorted(inputs | {task['submission_plan']['path']}), 'after_tasks': []}
    return {'task': task['id'], 'attempt': task['attempt'], 'discussion': task['discussion_version'],
            'state_id': full['development']['state']['id'], 'edits': steps, 'assignment': assignment,
            'intent': digest([task['id'], task['attempt'], full['development']['state']['id'], args])}


def resume(plan, full):
    task = full['task']
    if not (_manager(full) and plan['task'] == task['id'] and plan['attempt'] == task['attempt']
            and _delegable(full, plan['assignment']['bot_id'], plan['assignment']['write_scope'])
            and plan['discussion'] == task['discussion_version']
            and plan['state_id'] == full['development']['state']['id']):
        return None
    if plan['edits']:
        return _receipt('edit', plan['edits'][0]['edit'], 'chosen_edit', plan['intent'])
    assignment = {**plan['assignment'], 'state_id': plan['state_id']}
    report = {**dispatch_report(assignment), 'edits': []}
    return _receipt('finish', report, 'chosen_verifier', plan['intent'])


def dispatch_report(assignment):
    return {'status': 'waiting', 'assignments': [assignment], 'integrate_changes': [],
            'unverified': ['Independent verification pending'], 'summary': 'Candidate saved for verification',
            'rationale': assignment['completion'][0]}


def check_dispatch(report):
    jobs = report.get('assignments') or []
    require(len(jobs) == 1 and jobs[0].get('request_measurement') is True
            and len(jobs[0]['completion']) == 1 and report == dispatch_report(jobs[0]),
            'invalid_input', 'Only an exact single measurement dispatch can be a handoff receipt')


def advance(saved, number):
    plan = saved.get('candidate')
    if not plan or saved['result'].get('error'):
        return None
    if saved['receipt']['output']['action'] == 'edit':
        if not saved.get('checkpoint_id') or saved['record_args']['details']['workspace_after'] != plan['edits'][0]['after']:
            return None
        plan = {**plan, 'edits': plan['edits'][1:], 'state_id': saved['checkpoint_id']}
    return {**plan, 'round': number + 1}
