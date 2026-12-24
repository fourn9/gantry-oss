"""Workflow prerequisites. These checks never select or merge a design."""
from collections import defaultdict, deque

from .model import require

TERMINAL = {'completed', 'failed', 'blocked', 'cancelled'}


def resolve(s, sid, ident):
    chain = []
    seen = set()
    while True:
        require(ident not in seen, 'invalid_state', 'Cyclic task handoff')
        seen.add(ident)
        task = s['bot_tasks'][ident]
        require(task['session_id'] == sid, 'scope_denied', 'Cross-project dependency')
        chain.append([ident, task['version']])
        if not task.get('successor_task_id'):
            return task, chain
        ident = task['successor_task_id']


def check_wait(s, parent, prerequisites):
    """A parent implicitly waits for every new child, including via consultations."""
    pending = list(prerequisites)
    seen = set()
    while pending:
        other, _ = resolve(s, parent['session_id'], pending.pop())
        require(other['id'] != parent['id'], 'invalid_input',
                'Cyclic dependency. A delegated task cannot wait for this manager to finish')
        if other['id'] in seen or other['status'] in TERMINAL:
            continue
        seen.add(other['id'])
        pending.extend(other['after_tasks'])
        pending.extend(other['children'])
        for mid in other.get('consultations', []):
            question = s['bot_task_messages'][mid]
            if question['status'] == 'open':
                pending.append(question['response_task_id'])


def stop_scope(s, task):
    # Questions to other departments are not ownership of their work.
    active, pending, seen = [], list(task['children']), set()
    while pending:
        child, _ = resolve(s, task['session_id'], pending.pop())
        if child['id'] in seen:
            continue
        seen.add(child['id'])
        if child['status'] not in TERMINAL:
            active.append(child['id'])
        pending.extend(child['children'])
    return {'descendants':active, 'consultations_included':False,
            'running':[i for i in active if s['bot_tasks'][i]['status'] in {'running','held','handoff_requested'}]}


def _has_ancestor(s, state_id, ancestor):
    pending = [state_id]
    seen = set()
    while pending:
        ident = pending.pop()
        if ident == ancestor:
            return True
        if ident not in seen:
            seen.add(ident)
            pending.extend(s['dev_states'][ident]['parents'])
    return False


def inputs(core, s, task):
    """Return (reason to block, originating task versions). Only explicit outputs count."""
    sources = []
    pending = False
    use_output = task.get('input_policy') == 'use_output'
    for ident in task['after_tasks']:
        upstream, _ = resolve(s, task['session_id'], ident)
        if upstream['status'] not in TERMINAL:
            pending = True
            continue
        src = dict(requested_task_id=ident, task_id=upstream['id'], version=upstream['version'],
                   state_id=upstream.get('output_state'), status=upstream['status'])
        if upstream['status'] != 'completed':
            return 'prerequisite_' + upstream['status'], [src]
        if use_output and not src['state_id']:
            return 'missing_output', [src]
        sources.append(src)
    if pending or not use_output or task.get('input_sources'):
        return None, []
    outputs = {r['state_id'] for r in sources}
    original = s['dev_states'][task['state_id']]
    if len(outputs) != 1:
        return 'multiple_outputs', sources
    state = s['dev_states'][sources[0]['state_id']]
    if state['session_id'] != task['session_id'] or not _has_ancestor(s, state['id'], original['id']):
        return 'different_baseline', sources
    from .bot_development import _fixed_context
    if _fixed_context(state['context']) != _fixed_context(original['context']):
        return 'premises_changed', sources
    manifest = core._manifest(s, state['snapshot'])
    pin = task.get('submission_plan')
    if pin and manifest.get(pin['path'], {}).get('hash') != pin['sha256']:
        return 'acceptance_changed', sources
    if not set(task['dependencies']).issubset(manifest):
        return 'missing_dependency', sources
    return None, sources


def bind_inputs(core, s, task):
    # Called after the lease, scope, requirement and prerequisite checks, before
    # spending one execution or constructing any Worker context.
    reason, sources = inputs(core, s, task)
    require(not reason, 'dependency_pending', 'Reassess the blocked prerequisite', reason=reason)
    if sources:
        state = s['dev_states'][sources[0]['state_id']]
        manifest = core._manifest(s, state['snapshot'])
        task.update(assigned_state_id=task['state_id'], state_id=state['id'], input_sources=sources,
                    dependency_hashes={p:manifest[p]['hash'] for p in task['dependencies']})


def propagate(core, s, sid, fx, n, con):
    """Close unsatisfiable waits, even for offline workers. No child impersonation."""
    reverse = defaultdict(list)
    inspect = deque()
    ids = {row[0] for row in con.execute(
        "SELECT id FROM records WHERE collection='bot_tasks' AND session_id=? "
        "AND COALESCE(json_extract(body,'$.value.status'),json_extract(body,'$.status'))='pending'", (sid,))}
    # This transaction may have created a new dependent or woken a parent.
    ids.update(e['key'] for e in fx if e['table'] == 'bot_tasks')
    for ident in sorted(ids):
        task = s['bot_tasks'][ident]
        if task['session_id'] != sid or task['status'] != 'pending' or not task['after_tasks']:
            continue
        inspect.append(task['id'])
        for dep in task['after_tasks']:
            source, _ = resolve(s, sid, dep)
            reverse[source['id']].append(task['id'])
    while inspect:
        ident = inspect.popleft()
        if s['bot_tasks'][ident]['status'] != 'pending':
            continue
        task = core._dev_get(s, 'bot_tasks', ident)
        reason, sources = inputs(core, s, task)
        if not reason:
            continue
        task.update(status='blocked', version=task['version']+1,
                    dependency_failure={'reason':reason, 'sources':sources})
        core._dev_save(s, fx, 'bot_tasks', task)
        n.append(dict(type='bot_dependency_blocked', session_id=sid, target=sid, task_id=ident,
                      zones=[s['dev_sessions'][sid]['zone']]))
        core._bd_wake_parent(s, task, fx, n, con)
        inspect.extend(reverse[ident])
