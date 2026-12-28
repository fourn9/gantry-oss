"""Optional evidence-backed delivery for Crew tasks. Ordinary sharing stays unverified."""
from .contracts import A, S
from .model import canonical, digest, Fault, require
from .requirement_traceability import stale_refs, _subset_refs

SUBMISSION_CHECKS = {'type':'object', 'properties':{'plan_path':S,
    'check_ids':{**A, 'minItems':1, 'maxItems':40}, 'independent':{'type':'boolean'}},
    'required':['plan_path','check_ids'], 'additionalProperties':False}


def check_assignment(s, binding, task):
    """Reject an impossible chain before creating any work or running a tool."""
    requested = task.get('submission_checks', {})
    if not requested.get('independent'):
        return
    parent = task.get('parent_task_id')
    required = s['bot_tasks'][parent].get('submission_checks') if parent else None
    if (required and task['kind'] == 'verify' and requested['plan_path'] == required['plan_path']
            and set(requested['check_ids']).intersection(required['check_ids'])):
        # _assess accepts only the direct verifier's own execution and publication.
        raise Fault('invalid_input',
            'Keep independent on the parent. Its direct verify child runs the tool itself. '
            'Omit submission_checks on that child or require measured checks with independent=false.',
            {'bot_id':task['bot_id']})
    require(binding['can_assign'], 'invalid_input',
            'An independent submission requires a manager with can_assign. '
            'Assign the delivery to a manager who can delegate verification.',
            bot_id=task['bot_id'])


def freeze(core, s, state, task):
    settings = task.get('submission_checks')
    if settings:
        plan, _ = core._issue_plan(s, state, settings['plan_path'], settings['check_ids'], [],
                                   task.get('requirement_refs', []))
        task['submission_plan'] = plan


def measurement_request(core, s, task):
    """A manager may explicitly order one independent, report-only measurement."""
    parent = s.get('bot_tasks', {}).get(task.get('parent_task_id'))
    require(parent and task['kind'] == 'verify' and not task.get('submission_checks')
            and parent.get('submission_checks', {}).get('independent')
            and not task.get('after_tasks') and task['requirement_refs'] == parent['requirement_refs']
            and task['state_id'] == parent.get('output_state', parent['state_id']),
            'invalid_input', 'Use a direct verifier on the exact independently checked candidate')
    checks = parent['submission_checks']
    state = s['dev_states'][task['state_id']]
    pin, items = core._issue_plan(s, state, checks['plan_path'], checks['check_ids'], [], task['requirement_refs'])
    reports = {item['report'] for item in items}
    inputs = {pin['path']} | {p for item in items for p in item['inputs']}
    require(pin == parent['submission_plan'] and not reports.intersection(inputs)
            and set(task['write_scope']) == reports and inputs <= set(task['dependencies']),
            'invalid_input', 'Bind the plan and inputs, delegating only the declared reports')
    return dict(plan=pin, check_ids=checks['check_ids'], state_id=state['id'],
                parent_discussion=parent['discussion_version'])


def recheck_measurement(core, s, task, con):
    request = task.get('measurement_request')
    parent = s.get('bot_tasks', {}).get(task.get('parent_task_id'))
    require(request and parent and parent['status'] == 'waiting' and task['id'] in parent['children']
            and task['attempt'] == 1 and task['discussion_version'] == 0 and not task.get('output_state')
            and not any(m['blocking'] and m['status'] != 'resolved' for m in core._bd_messages(s, parent, con))
            and request == measurement_request(core, s, task),
            'stale_basis', 'Reassess the delegated measurement')
    binding = core._bd_binding(s, parent['session_id'], parent['bot_id'])
    principal = s['principals'].get(parent['principal_id'])
    require(principal and principal.get('enabled', True) and binding['enabled'] and binding['can_assign']
            and binding['principal_id'] == parent['principal_id']
            and binding['version'] == parent['stamp']['binding']
            and core._bd_subordinate(s, parent['bot_id'], task['bot_id']),
            'stale_basis', 'Delegation changed before measurement')
    core._bd_actor(s, principal, parent['session_id'], parent['bot_id'])
    check_reviewer(s, parent, task['bot_id'], task['principal_id'], 'stale_basis')


def check_baseline(core, s, task):
    if task.get('submission_plan'):
        pin = task['submission_plan']
        snapshot = s['dev_states'][task['state_id']]['snapshot']
        require(core._manifest(s, snapshot).get(pin['path'], {}).get('hash') == pin['sha256'],
                'stale_basis', 'Submission plan changed. Reassess the task')


def check_reviewer(s, task, bot_id, principal_id, code='unauthorized'):
    """Check the declared contributors to this delivery, including transferred work."""
    if not task.get('submission_checks', {}).get('independent'):
        return
    # Follow only accepted contributors. A sibling who produced an unselected
    # alternative is eligible. Handoffs and wrapped integrations remain visible.
    pending, seen = [task], set()
    while pending:
        source = pending.pop()
        if source['id'] in seen:
            continue
        seen.add(source['id'])
        require(source['session_id'] == task['session_id'], code, 'Cannot establish contribution across projects')
        require(source['principal_id'] != principal_id and source['bot_id'] != bot_id, code,
                'Use a verifier independent of the submitter and selected contributors')
        pending.extend(s['bot_tasks'][i] for i in source.get('predecessor_task_ids', []))
        pending.extend(s['bot_tasks'][ref['task_id']] for ref in source.get('input_sources', []))
        changes = {ref['id'] for ref in source.get('integration', {}).get('changes', [])}
        targets = set(source['children'])
        if source.get('selection_id'):
            choice = s['bot_decisions'][source['selection_id']]
            changes.update(ref['id'] for ref in choice['selected_changes'])
            targets.update(choice['targets'])
        if not changes:
            continue
        for ident in changes:
            change = s['dev_changes'][ident]
            require(principal_id not in {change['author'], change['assignee']}, code,
                    'An independent verifier cannot author the integrated changes')
            if change.get('producer_task_id'):
                targets.add(change['producer_task_id'])
        # Existing task and decision links also cover deliveries made before
        # producer_task_id was recorded. No scan of unrelated project history.
        for ident in targets:
            child = s['bot_tasks'][ident]
            if child.get('change_id') in changes:
                pending.append(child)


def _assess(core, s, task, child_id, con):
    settings = task['submission_checks']
    pin = task['submission_plan']
    base = s['dev_states'][task['state_id']]
    original, checks = core._issue_plan(s, base, pin['path'], settings['check_ids'], [], task['requirement_refs'])
    require(original == pin, 'stale_basis', 'Assignment acceptance changed')
    assigned = s['dev_states'][task.get('output_state', task['state_id'])]
    verifier, state = task, assigned
    if child_id:
        require(child_id in task['children'],
                'evidence_required', 'Verify the saved candidate with a direct delegated verification task')
        verifier = core._dev_get(s, 'bot_tasks', child_id)
        require(verifier['session_id'] == task['session_id'] and verifier['kind'] == 'verify'
                and verifier['status'] == 'completed' and verifier.get('output_state')
                and verifier['reports'][-1]['state_id'] == verifier['output_state']
                and verifier['state_id'] == assigned['id'], 'evidence_required',
                'Completed verification must refer to this exact version')
        _subset_refs(verifier.get('requirement_refs', []), task['requirement_refs'])
        require(not stale_refs(s, verifier.get('requirement_refs', [])), 'stale_basis', 'Verification requirements changed')
        state = s['dev_states'][verifier['output_state']]
        reports = {check['report'] for check in checks}
        require(set(core._changed(s, assigned['snapshot'], state['snapshot'])) <= reports, 'evidence_required',
                'Verification may return the declared reports only. Submit design edits separately')
        from .bot_development import _fixed_context
        require(_fixed_context(assigned['context']) == _fixed_context(state['context']),
                'evidence_required', 'Verification changed the candidate premises')
    if settings.get('independent'):
        require(child_id, 'evidence_required', 'Delegate to a separate verification Bot and cite verification_task_id')
        check_reviewer(s, task, verifier['bot_id'], verifier['principal_id'], 'evidence_required')
    receipt = core._verified_checks(s, state, pin, checks, [verifier['id']], verifier['created_seq'], con,
                                     {(verifier['id'], verifier['attempt'])})
    return verifier, state, receipt


def review(core, s, task, children, con):
    """Bound the handback in active Worker contexts. Polling task status stays cheap."""
    returned = [c for c in children if c['kind'] == 'verify' and c['status'] == 'completed']
    result = {
        'candidate_state_id':task.get('output_state', task['state_id']),
        'returns':[], 'total':len(returned), 'omitted':max(0, len(returned)-2),
        'scope':'Exact plan, report bytes and execution records checked on refresh. Rechecked at delivery. '
                'Review the findings and limitations. For matching evidence cite verification_task_id in finish. '
                'Do not select or integrate a report as a design or copy the verifier’s observation_refs. '
                'This review neither submits nor adopts a design.'}
    for child in reversed(returned[-2:]):
        row = {'verification_task_id':child['id'], 'input_state':child['state_id'],
               'output_state':child.get('output_state'), 'evidence_matches':False}
        result['returns'].append(row)
        try:
            _, state, receipt = _assess(core, s, task, child['id'], con)
        except Fault as exc:
            if exc.code not in ('stale_basis','evidence_required','invalid_input'):
                raise
            row.update(reason=exc.code, detail=exc.message[:240])
            continue
        row.update(evidence_matches=True, checks=[], receipt_sha256=digest(receipt),
                   checks_omitted=len(receipt['checks']))
        for check in state['context']['environment']['engineering']['checks']:
            if check['id'] not in receipt['checks']:
                continue
            observed = check['physical_result']
            item = {'id':check['id'], 'status':'pass', 'inputs':check['inputs'],
                    'evidence':check['evidence'], 'execution':observed['execution'],
                    'comparisons':observed.get('comparisons', [])}
            if len(canonical(item).encode()) + len(canonical(row).encode()) > 6000:
                break
            row['checks'].append(item)
            row['checks_omitted'] -= 1
    return result


def verify(core, s, actor, task, report, fence, fx, notices, con):
    settings = task.get('submission_checks')
    child_id = report.get('verification_task_id')
    require(not child_id or (settings and report['status'] == 'completed' and not report['integrate_changes']),
            'invalid_input', 'For checked delivery verify the saved candidate before finish')
    if not settings or report['status'] != 'completed':
        return
    verifier, state, receipt = _assess(core, s, task, child_id, con)
    if child_id:
        # The child is read-only except for declared evidence. Copy the exact
        # verified snapshot and context through the normal scope/permission checks.
        delivered = core._bd_checkpoint(s, actor, {
            'task_id':task['id'], 'fence':fence, 'snapshot':state['snapshot'], 'context':state['context'],
            'summary':report['summary'], 'rationale':report['rationale'], 'unfinished':report['unverified'],
            'capture':state['capture']}, fx, notices, con, work_status='completed')
        task.update(s['bot_tasks'][task['id']])
        require(delivered['state']['snapshot'] == state['snapshot'] and delivered['state']['context'] == state['context'],
                'evidence_required', 'Destination no longer represents the checked output')
    task['verified_submission'] = {**receipt, 'state_id':task.get('output_state',task['state_id']),
        'verification_state_id':state['id'], 'verification_attempt':verifier['attempt'],
        'plan':task['submission_plan'], 'formal_adoption':False}
