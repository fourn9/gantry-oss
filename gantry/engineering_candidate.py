"""An explicit proposal over the saved change head. Never selects a design."""
import base64
import json

from . import candidate_guard
from .connection_policy import safe_path
from .development import in_scope
from .measurement_evidence import _artifact_access
from .model import Fault, canonical, digest, require, uid
from .production_records import safe_payload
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
        from .engineering_progress import premises, LIMIT
        path = safe_path(rule['progress_path'])
        require(path in files and path not in inputs, 'invalid_input', 'Freeze the saved planning source')
        require(files[path]['size'] <= LIMIT, 'invalid_input', 'Use a bounded plan')
        sources = premises(b''.join(core.store.verified_parts(files[path])))
        require(not sources.intersection(inputs), 'scope_denied', 'Keep planning premises fixed')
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
    if change and change.get('checked_head') != state_id and candidate_guard.permitted(progress, saved=True):
        actions.append('request_saved_engineering_check')
    if allowed is not None:
        actions = [action for action in actions if action in allowed]
    result = dict(state_id=state_id, inputs=inputs, work_progress=progress, actions=actions,
                  change_id=change and change['id'], change_version=change and change['version'],
                  check=rule, gaps=brief['gaps'], formal_adoption=False)
    if change and change.get('checked_head') == state_id:
        result['contract_id'] = change['candidate_contract']
    result['work_basis'] = digest([actor['id'], result, brief['engineering_basis'], session['version']])
    return result


def checkpoint(core, s, actor, state, session, work, a, fx, n, con):
    changed = candidate_guard.replacements(work['inputs'], a['edits'])
    rule = work['check']
    if work['change_id']:
        change = core._change(s, actor, {'change_id':work['change_id'], 'version':work['change_version']})
    else:
        change = core.cmd_begin_change(s, actor, dict(state_id=state['id'], title='Offline draft',
            purpose=a['rationale'], write_scope=rule['inputs'], dependencies=rule['inputs'],
            assignee=actor['id']), fx, n, con)
    # Reuse immutable chunks from the exact saved snapshot. Never round-trip binary data through a model.
    manifest = dict(core._manifest(s, state['snapshot']))
    manifest.update(core.store.capture({p:base64.b64encode(v).decode() for p,v in changed.items()}))
    capture = state['capture']
    artifact = core._entry(uid('artifact'), 'artifact_snapshot', session['zone'],
        dict(files=manifest, capture_scope=capture['scope'], missing_dependencies=capture['missing'],
             restorable=True, source={'states':[state['id']]}), None)
    core._save_entry(s, fx, artifact)
    args = dict(change_id=change['id'], version=change['version'], snapshot=artifact['revision_id'],
                summary='Candidate for offline verification', rationale=a['rationale'],
                unfinished=state['unfinished'], work_status='working', capture=capture)
    return core.cmd_checkpoint_change(s, actor, args, fx, n, con)['state']


def propose(core, s, actor, a, fx, n, con, *, saved):
    safe_payload(a)
    action = 'request_saved_engineering_check' if saved else 'prepare_engineering_candidate'
    needs = {'get_engineering_work', 'request_engineering_check'}
    if not saved:
        needs.update({'capture_artifact', 'begin_change', 'checkpoint_change'})
    require(needs <= set(actor.get('allowed_commands', needs)), 'unauthorized', 'Missing delegated commands')
    for permission in ('record', 'work', 'propose'):
        core.allowed(actor, permission)
    work = view(core, s, actor, a['state_id'], con)
    require(work['work_basis'] == a['work_basis'], 'stale_basis', 'Refresh the work view')
    require(action in work['actions'], 'scope_denied', 'Inspect outstanding conditions or use manual steps')
    state = s['dev_states'][a['state_id']]
    session = s['dev_sessions'][state['session_id']]
    rule = work['check']
    if not saved:
        state = checkpoint(core, s, actor, state, session, work, a, fx, n, con)
    change = current_branch(core, s, actor, state, session, rule)
    require(change.get('checked_head') != state['id'], 'conflict', 'Already requested on this exact head')
    binding = dict(state_id=state['id'], change_id=change['id'], policy_version=session['version'],
                   policy=digest(rule), basis=a['work_basis'], command=action)
    request = dict(recipe=rule['recipe'], recipe_hash=session['recipes'][rule['recipe']],
                   title='Independent offline draft check', rationale=a['rationale'],
                   acceptance='Apply the owner-approved recipe to this exact saved candidate')
    contract = core._request_verdict(s, actor, session, state, request, rule['verdict_file'], fx, n, con,
                                     draft=binding)
    change.update(checked_head=state['id'], candidate_contract=contract['id'])
    core._dev_save(s, fx, 'dev_changes', change)
    return dict(state_id=state['id'], snapshot=state['snapshot'], change_id=change['id'],
                change_version=change['version'], contract_id=contract['id'], status='proposed',
                formal_adoption=False, verification='unverified', continuation='await_runner')


def current(core, s, contract):
    """Used before start, during polling, at finish and on result reads."""
    pin = contract['draft_binding']
    d = s['dev_sessions'][contract['session_id']]
    rule = d.get('candidate_check')
    author = s['principals'].get(contract['proposed_by'], {})
    change = s.get('dev_changes', {}).get(pin['change_id'], {})
    link = s.get('product_sessions', {}).get(d['id'], {})
    signal = s.get('product_signals', {}).get(link.get('signal_id'), {})
    state = s.get('dev_states', {}).get(pin['state_id'], {})
    return bool(rule and d['mode'] == 'execute' and d['version'] == pin['policy_version']
                and rule['base_state'] == d.get('active_state') and digest(rule) == pin['policy']
                and contract['generation'] == d['generation'] and state.get('snapshot') == contract['input_snapshot']
                and change.get('head') == pin['state_id'] == contract['input_state']
                and change.get('candidate_contract') == contract['id']
                and author.get('enabled', True) and author.get('id') == change.get('assignee')
                and (author.get('expires_at') is None or author['expires_at'] > core.clock())
                and (author['id'] in d['actors'] or author['id'] == d['owner'])
                and d['id'] not in s.get('review_teams', {}) and not d.get('automation_project')
                and link.get('outcome', 'open') == 'open'
                and (not link.get('signal_id') or signal.get('revision_id') == link.get('source_revision')))


def result(core, s, actor, contract_id, con):
    c = core._dev_get(s, 'dev_contracts', contract_id)
    session = core._dev_session(s, actor, c['session_id'])
    require(c.get('draft_binding') and actor['id'] == c['proposed_by']
            and 'read_artifact_batch' in actor.get('allowed_commands', ['read_artifact_batch']),
            'unauthorized', 'Use the draft requester credential')
    info = dict(state_id=c['input_state'], snapshot=c['input_snapshot'], contract_id=c['id'],
                change_id=c['draft_binding']['change_id'], formal_adoption=False)
    if (core._external_blocks(s, c) or stale_refs(s, c['requirement_refs'])
            or not _artifact_access(core, actor, con, c['input_snapshot'])):
        return dict(info, status='stale')
    if c['status'] in ('proposed', 'running'):
        return dict(info, status=c['status'], reasons=c.get('last_check', {}).get('reasons', []))
    submission = c.get('submission') or {}
    execution = s.get('dev_executions', {}).get(submission.get('execution_id'), {})
    if not (submission.get('valid') and execution.get('valid') and execution.get('contract_id') == c['id']
            and execution.get('input_state') == c['input_state'] and execution.get('actor') != actor['id']
            and _artifact_access(core, actor, con, submission.get('snapshot'))):
        return dict(info, status='invalid', reasons=execution.get('reasons', []))
    info.update(execution_id=execution['id'], output_snapshot=submission['snapshot'],
                verdict_file=c['completion']['verdict_file'], runner=execution['actor'])
    item = core._manifest(s, submission['snapshot']).get(info['verdict_file'])
    if item and item['size'] <= 16384:
        try:
            from .engineering_progress import _unique_fields
            report = json.loads(candidate_guard.text(b''.join(core.store.verified_parts(item))),
                                object_pairs_hook=_unique_fields)
            require(isinstance(report, dict) and report.get('verdict') == submission['engineering_verdict'],
                    'invalid_input', 'Inconsistent result')
            safe_payload(report)
            info['report'] = report
        except (ValueError, Fault, RecursionError, UnicodeError):
            return dict(info, status='invalid', reasons=['report_unavailable'])
    else:
        return dict(info, status='incomplete', reasons=['inspect_verdict_file'])
    if submission['condition_met'] and not core._dependency_current(s,actor,c,session):
        return dict(info, status='invalid', reasons=['evidence_invalid'])
    return dict(info, status='passed' if submission['condition_met'] else 'failed')


def continuation(core, s, actor, args, con):
    """Delivery and unchanged polls produce no extra hypotheses, reviews or model jobs."""
    info = result(core, s, actor, args['contract_id'], con)
    status = info['status']
    info['continuation'] = {
        'proposed': 'await_runner', 'running': 'await_runner', 'stale': 'refresh',
        'passed': 'review_evidence', 'failed': 'revise_or_review',
    }.get(status, 'inspect')
    basis = digest([actor['id'], info])
    if basis == args.get('if_result_basis') and status in ('proposed', 'running', 'passed', 'failed'):
        info = {k: info[k] for k in ('contract_id', 'state_id', 'status', 'continuation', 'formal_adoption')}
        info['unchanged'] = True
    return dict(info, result_basis=basis)
