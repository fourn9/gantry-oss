"""An explicit proposal over the saved change head. Never selects a design."""
from . import candidate_guard
from .connection_policy import safe_path
from .development import in_scope
from .measurement_evidence import _artifact_access
from .model import canonical, digest, require
from .requirement_traceability import stale_refs


def configure(core, s, actor, session, rule):
    require(session['mode'] == 'execute' and session.get('active_state')
            and rule['recipe'] in session['recipes'], 'invalid_input',
            'Approve a registered offline recipe on the current selection')
    base = core._continuity_state(s, actor, session['active_state'])
    files = core._manifest(s, base['snapshot'])
    inputs, out = rule['inputs'], safe_path(rule['verdict_file'])
    require(len(inputs) == len(set(inputs)) and out not in files
            and all(safe_path(p) in files for p in inputs)
            and all(in_scope(p, session['write_scope']) for p in [*inputs, out]),
            'scope_denied', 'Use distinct existing inputs and a new scoped verdict')
    if 'progress_path' in rule:
        path = safe_path(rule['progress_path'])
        require(path in files and path not in inputs, 'invalid_input', 'Freeze the saved planning source')
    session['candidate_check'] = dict(rule, base_state=base['id'])


def current_branch(core, s, actor, state, session, rule):
    if state['id'] == rule['base_state']:
        return None
    change = core._dev_get(s, 'dev_changes', state.get('change_id'))
    require(change['assignee'] == actor['id'] and change['session_id'] == session['id']
            and change['sharing'] == 'local', 'scope_denied', 'Use your own unshared draft')
    require(change['base_state'] == rule['base_state'] and change['head'] == state['id'],
            'stale_basis', 'Refresh the current change head')
    base = s['dev_states'][change['base_state']]
    diff = core._changed(s, base['snapshot'], state['snapshot'])
    require(diff and set(diff) <= set(rule['inputs']) and state['context'] == base['context'],
            'scope_denied', 'Preserve the declared context and fixed inputs')
    return change


def view(core, s, actor, state_id, con):
    state = core._continuity_state(s, actor, state_id)
    session = core._dev_session(s, actor, state['session_id'])
    rule = session.get('candidate_check')
    require(rule and session['mode'] == 'execute', 'mode_disabled', 'No offline draft check delegated')
    require(not session.get('automation_project') and session['id'] not in s.get('review_teams', {})
            and not state.get('incident'), 'analysis_required', 'Use the existing review or incident workflow')
    require(session.get('active_state') == rule['base_state'] and not core._tool_blocked(s, state)
            and not stale_refs(s, state['context'].get('requirement_refs', [])),
            'stale_basis', 'Refresh the selection, requirements and sources')
    allowed = actor.get('allowed_commands')
    require((allowed is None or {'read_artifact_batch', 'get_engineering_context'} <= set(allowed))
            and _artifact_access(core, actor, con, state['snapshot']), 'unauthorized', 'Read access required')
    change = current_branch(core, s, actor, state, session, rule)
    request = {'state_id': state_id, 'purpose': 'plan', 'baseline_state_id': rule['base_state']}
    if 'progress_path' in rule:
        request['progress_path'] = rule['progress_path']
    brief = core.cmd_get_engineering_context(s, actor, request, [], [], con)
    require(brief['engineering_basis'] and 'source_revision_changed' not in brief['gaps'],
            'stale_basis', 'Read the full evidence and current source before proceeding')
    manifest = core._manifest(s, state['snapshot'])
    inputs = {}
    for path in rule['inputs']:
        require(path in manifest and manifest[path]['size'] <= 16384, 'scope_denied', 'Use complete small inputs')
        inputs[path] = candidate_guard.text(b''.join(core.store.verified_parts(manifest[path])))
    require(len(canonical(inputs).encode()) <= candidate_guard.LIMIT, 'invalid_input', 'Reduce the input size')
    progress = brief.get('work_progress')
    actions = []
    if candidate_guard.permitted(progress, saved=False):
        actions.append('prepare_engineering_candidate')
    if change and candidate_guard.permitted(progress, saved=True):
        actions.append('request_saved_engineering_check')
    result = dict(state_id=state_id, inputs=inputs, work_progress=progress, actions=actions,
                  change_id=change and change['id'], change_version=change and change['version'],
                  check=rule, gaps=brief['gaps'], formal_adoption=False)
    result['basis'] = digest([result, brief['engineering_basis'], session['version']])
    return result
