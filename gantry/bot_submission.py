"""Optional evidence-backed delivery for Crew tasks. Ordinary sharing stays unverified."""
from .contracts import A, S
from .model import require
from .requirement_traceability import stale_refs, _subset_refs

SUBMISSION_CHECKS = {'type':'object', 'properties':{'plan_path':S,
    'check_ids':{**A, 'minItems':1, 'maxItems':40}, 'independent':{'type':'boolean'}},
    'required':['plan_path','check_ids'], 'additionalProperties':False}


def freeze(core, s, state, task):
    settings = task.get('submission_checks')
    if settings:
        plan, _ = core._issue_plan(s, state, settings['plan_path'], settings['check_ids'], [],
                                   task.get('requirement_refs', []))
        task['submission_plan'] = plan


def check_baseline(core, s, task):
    if task.get('submission_plan'):
        pin = task['submission_plan']
        snapshot = s['dev_states'][task['state_id']]['snapshot']
        require(core._manifest(s, snapshot).get(pin['path'], {}).get('hash') == pin['sha256'],
                'stale_basis', 'Submission plan changed. Reassess the task')


def verify(core, s, actor, task, report, fence, fx, notices, con):
    settings = task.get('submission_checks')
    child_id = report.get('verification_task_id')
    require(not child_id or (settings and report['status'] == 'completed'), 'invalid_input',
            'Use a verification task only for checked completion')
    if not settings or report['status'] != 'completed':
        return
    pin = task['submission_plan']
    base = s['dev_states'][task['state_id']]
    original, checks = core._issue_plan(s, base, pin['path'], settings['check_ids'], [], task['requirement_refs'])
    require(original == pin, 'stale_basis', 'Assignment acceptance changed')
    assigned = s['dev_states'][task.get('output_state', task['state_id'])]
    verifier, state = task, assigned
    if child_id:
        require(child_id in task['children'] and not report['integrate_changes'],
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
        require(child_id and verifier['principal_id'] != task['principal_id'] and verifier['bot_id'] != task['bot_id'],
                'evidence_required', 'Delegate to a separate verification Bot and cite verification_task_id')
    receipt = core._verified_checks(s, state, pin, checks, [verifier['id']], verifier['created_seq'], con,
                                     {(verifier['id'], verifier['attempt'])})
    if child_id:
        # The child is read-only except for declared evidence. Copy the exact
        # verified snapshot and context through the normal scope/permission checks.
        delivered = core.cmd_checkpoint_bot_task(s, actor, {
            'task_id':task['id'], 'fence':fence, 'snapshot':state['snapshot'], 'context':state['context'],
            'summary':report['summary'], 'rationale':report['rationale'], 'unfinished':report['unverified'],
            'capture':state['capture']}, fx, notices, con)
        task.update(s['bot_tasks'][task['id']])
        require(delivered['state']['snapshot'] == state['snapshot'] and delivered['state']['context'] == state['context'],
                'evidence_required', 'Destination no longer represents the checked output')
    task['verified_submission'] = {**receipt, 'state_id':task.get('output_state',task['state_id']),
        'verification_state_id':state['id'], 'verification_attempt':verifier['attempt'],
        'plan':pin, 'formal_adoption':False}
