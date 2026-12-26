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


def _blocked(full, *, saved_only=False):
    task = full['task']
    progress = full.get('work_progress')
    allowed = progress is None or progress['status'] in ('common', 'conditional')
    if saved_only:
        allowed = _saved_candidate(full)
    return (task.get('studio_mode') == 'ask' or task.get('reply_request_id') or full.get('production')
            or not allowed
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
SAVED_CHECK = {'type': 'object', 'additionalProperties': False, 'required': ['verify_with', 'question'],
               'properties': {'verify_with': TEXT, 'question': {**TEXT, 'maxLength': 2000}}}
SAVED_GUIDE = ('When all intended edits are saved, prefer request_saved_check with verify_with '
               '(independent Bot ID) and question. Check only this saved proposal. No edits or '
               'future commitment. Read the returned evidence and submit separately.')
PREPARE = {'type': 'object', 'additionalProperties': False,
           'required': ['edits', 'verify_with', 'question'],
           'properties': {**SAVED_CHECK['properties'],
             'edits': {'type': 'array', 'minItems': 1, 'maxItems': 4, 'items': {
                 'type': 'object', 'additionalProperties': False, 'required': ['path', 'content'],
                 'properties': {'path': TEXT, 'content': {'type': 'string', 'maxLength': 16384}}}}}}

GUIDE = ('If ready, prepare_candidate takes edits [{path,content}] (complete new text of 1–4 shown '
         'editable inputs), verify_with (independent Bot ID) and question. This saves the chosen edits, '
         'then requests the frozen checks on those bytes and waits for that Bot. The Worker binds hashes, '
         'state and report paths. Inspect the answer and submit separately. Never assumes a pass.')


def _saved_candidate(full):
    """A proposal can be measured even when the future build cannot be chosen."""
    task = full['task']
    current = full['development']['state']
    progress = full.get('work_progress') or {}
    source = progress.get('source') or {}
    if (progress.get('status') != 'prefix_only' or not progress.get('frontier')
            or progress.get('blocked_signals') or progress.get('infeasible_scenarios')
            or progress.get('conflicts') or progress.get('commitments')
            or any(key in progress and progress[key]['status'] != 'covered' for key in ('portfolio', 'sizing'))
            or ('timing' in progress and progress['timing']['status'] != 'estimated')
            or any(q['recommendation'] not in ('ask', 'defer', 'tie')
                   for q in progress.get('consultation', {}).get('questions', []))):
        return False
    return (task.get('output_state') == current['id'] != task['state_id']
            and source.get('state_id') == current['id'] and source.get('snapshot') == current['snapshot']
            and source.get('sha256') and source['sha256'] == task['dependency_hashes'].get(source.get('path'))
            and not any(c.get('state_id') in (None, current['id']) for c in full['children']))


def _saved_basis(full):
    """Recheck the exact input contract even after journal recovery."""
    fields = ('submission_checks', 'submission_plan', 'dependency_hashes', 'write_scope')
    return digest([full.get('work_progress'), {key: full['task'].get(key) for key in fields}])


def _manager(full, *, saved_only=False):
    task = full['task']
    return (task.get('submission_checks', {}).get('independent') and task.get('submission_plan')
            and not _blocked(full, saved_only=saved_only)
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


def _saved_inputs(full, shown, inputs, workspace):
    """Pin the forecast and its premises. Require complete previews of changed inputs."""
    task = full['task']
    pin = task['submission_plan']
    original = task['dependency_hashes']
    manifest = full['development']['manifest']
    source = full['work_progress']['source']
    path = source['path']
    if (path not in inputs or original.get(pin['path']) != pin['sha256']
            or not inputs <= original.keys() or not inputs <= manifest.keys()
            or manifest[path]['hash'] != source['sha256']):
        return False
    raw = read_file(workspace, path)
    if hashlib.sha256(raw).hexdigest() != source['sha256']:
        return False
    premises = json.loads(raw)['sources']
    if any(original.get(src['path']) != src['sha256'] or
           manifest.get(src['path'], {}).get('hash') != src['sha256'] for src in premises):
        return False
    changed = {p for p in inputs if manifest[p]['hash'] != original[p]}
    return bool(changed) and changed <= _inline_hashes(full, shown['files'], inputs).keys()


def offer(context, full, workspace):
    """Only show the shortcut for small, complete files on an independent assignment."""
    _include_return(context, full)
    saved_only = (full.get('work_progress') or {}).get('status') == 'prefix_only'
    if not _manager(full, saved_only=saved_only):
        return
    try:
        inputs, reports = _bound_plan(full, workspace)
        if saved_only:
            if (len(canonical(context).encode()) < 470000 and _saved_inputs(full, context, inputs, workspace)
                    and any(_delegable(full, item['binding']['bot_id'], reports) for item in full['team'])):
                context['action_schemas']['request_saved_check'] = SAVED_CHECK
                context['action_guide']['request_saved_check'] = SAVED_GUIDE
                context['instruction'] += ' ' + SAVED_GUIDE
            return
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


def prepare(full, shown, workspace, args, *, saved_only=False):
    from .contracts import validate
    from .connection_policy import clean_bytes
    validate(args, SAVED_CHECK if saved_only else PREPARE)
    action = 'request_saved_check' if saved_only else 'prepare_candidate'
    require(_manager(full, saved_only=saved_only) and action in shown['action_schemas'],
            'scope_denied', 'No independent candidate request available')
    guard_workspace(full, workspace)
    task = full['task']
    inputs, reports = _bound_plan(full, workspace)
    if saved_only:
        require(shown.get('work_progress') == full['work_progress']
                and all(shown['task'].get(key) == task.get(key) for key in
                        ('id', 'attempt', 'discussion_version', 'output_state', 'submission_plan', 'dependency_hashes'))
                and _saved_inputs(full, shown, inputs, workspace),
                'scope_denied', 'Inspect the exact saved candidate and forecast before delegation')
    edits = [] if saved_only else args['edits']
    paths = [e['path'] for e in edits]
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
    for edit in edits:
        path = edit['path']
        target = hashlib.sha256(clean_bytes(edit['content'].encode())).hexdigest()
        if target != hashes[path]:
            before[path] = target
            steps.append({'edit': {**edit, 'expected_hash': hashes[path]}, 'after': digest(before)})
    require(saved_only or steps, 'invalid_input', 'Candidate does not change the shown inputs')
    assignment = {'kind': 'verify', 'bot_id': args['verify_with'], 'title': 'Independent verification',
                  'completion': [args['question']], 'write_scope': sorted(reports), 'request_measurement': True,
                  'dependencies': sorted(inputs | {task['submission_plan']['path']}), 'after_tasks': []}
    intent = [task['id'], task['attempt'], full['development']['state']['id'], args]
    binding = {'check_only': True, 'check_basis': _saved_basis(full)} if saved_only else {}
    return {**binding, 'task': task['id'], 'attempt': task['attempt'], 'discussion': task['discussion_version'],
            'state_id': full['development']['state']['id'], 'edits': steps, 'assignment': assignment,
            'intent': digest([action, binding, *intent] if saved_only else intent)}


def resume(plan, full):
    task = full['task']
    saved_only = plan.get('check_only', False)
    if saved_only and (plan['edits'] or plan['check_basis'] != _saved_basis(full)):
        return None
    if not (_manager(full, saved_only=saved_only) and plan['task'] == task['id'] and plan['attempt'] == task['attempt']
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
