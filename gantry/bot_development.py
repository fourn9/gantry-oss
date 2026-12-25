"""Bot-owned development, independent of Mentor reviews and their job queue.

Uses Core transactions, continuity checkpoints and persistent Bot identities.
Assignments express delegated work, never formal adoption or a physical pass.
"""
import copy

from .contracts import register, S, A, I
from .development import in_scope
from . import bot_selection, bot_dependencies, bot_submission, crew_transfer
from .bot_dependencies import TERMINAL
from .development_contracts import CAPTURE
from .continuity_contracts import CONTEXT
from .model import require, uid, digest
from .persistent_bots import VERSION, FLAG
from .requirement_traceability import REFS, selected_refs, stale_refs
from .bot_followups import FOLLOWUPS, validate_followups, bind_followups
from .requirement_mapping import LINKS

PAGE = {'after': S, 'limit': {'type': 'integer', 'minimum': 1, 'maximum': 100}}
TASK = {'bot_id': S, 'state_id': S, 'kind': {'enum': ['plan', 'develop', 'verify', 'integrate', 'report']},
        'title': S, 'completion': A, 'write_scope': A, 'dependencies': A, 'after_tasks': A}
ASSIGNMENT = {'type': 'object', 'properties': TASK, 'required': list(TASK), 'additionalProperties': False}
# Optional branch label; the task/state IDs remain authoritative identities.
TASK['candidate_id'] = S
TASK['submission_checks'] = bot_submission.SUBMISSION_CHECKS
TASK['request_measurement'] = FLAG
TASK['input_policy'] = {'enum':['order_only','use_output']}
TASK['requirement_refs'] = REFS
TASK['issue_ids'] = {**A, 'maxItems': 40}
EDIT = {'type': 'object', 'properties': {'path': S, 'content': {'type': 'string'}},
        'required': ['path', 'content'], 'additionalProperties': False}
REPORT = {'summary': S, 'rationale': S, 'unverified': A,
          'status': {'enum': ['completed', 'waiting', 'blocked', 'failed']},
          'assignments': {'type': 'array', 'maxItems': 16, 'items': ASSIGNMENT},
          'integrate_changes': {'type': 'array', 'maxItems': 32, 'items': {
              'type': 'object', 'properties': {'id': S, 'version': I},
              'required': ['id', 'version'], 'additionalProperties': False}}}
REPORT_REQUIRED = list(REPORT)
REPORT['followups'] = FOLLOWUPS
REPORT['observation_refs'] = crew_transfer.PUBLISH
REPORT['verification_task_id'] = {**S, 'type':['string','null']}
# Shared with the standalone endpoint; optional for saved reports/older clients.
LEARNING_USE = {'memory_id': S,
    'action_ids': {'type': 'array', 'minItems': 1, 'maxItems': 40, 'items': {**S, 'maxLength': 4000}},
    'change': {**S, 'maxLength': 4000}, 'condition_check': {**S, 'maxLength': 4000}}
REPORT['experience_uses'] = {'type': ['array', 'null'], 'maxItems': 40, 'items': {
    'type': 'object', 'properties': LEARNING_USE, 'required': list(LEARNING_USE), 'additionalProperties': False}}
REPORT['experience_check'] = {'type': ['object', 'null'], 'properties': {
    'verdict': {'enum':['supported_for_scope','contradicted','inconclusive']}, 'reason': S,
    'action_ids': {'type':'array','minItems':1,'maxItems':40,'items':S}},
    'required':['verdict','reason','action_ids'], 'additionalProperties':False}
BOT_ANSWER = {'type': 'object', 'properties': {**REPORT, 'edits': {'type': 'array', 'maxItems': 100, 'items': EDIT}},
              'required': [*REPORT_REQUIRED, 'edits'], 'additionalProperties': False}
register('integrate_bot_task', {'task_id': S, 'fence': S, 'state_id': S, 'changes': {**REPORT['integrate_changes'], 'minItems': 1}, 'summary': S, 'preview': FLAG}, ['task_id','fence','state_id','changes','summary'])
register('propose_bot_requirements', {'task_id': S, 'fence': S, 'links': LINKS, 'summary': S}, ['task_id','fence','links','summary'])
register('configure_bot_project', {'session_id': S, 'organization_id': S, 'version': VERSION,
    'goal': S, 'acceptance': A, 'lead_bot_id': S, 'enabled': FLAG},
    ['session_id', 'organization_id', 'version', 'goal', 'acceptance', 'lead_bot_id', 'enabled'])
register('bind_development_bot', {'session_id': S, 'bot_id': S, 'principal_id': S, 'version': VERSION,
    'write_scope': A, 'can_assign': FLAG, 'can_integrate': FLAG, 'enabled': FLAG},
    ['session_id', 'bot_id', 'principal_id', 'version', 'write_scope', 'can_assign', 'can_integrate', 'enabled'])
register('assign_bot_task', {'session_id': S, 'requested_by_bot': S, 'parent_task_id': S, **TASK},
    ['session_id', *ASSIGNMENT['required']])
register('get_bot_project list_bot_tasks', {'session_id': S, **PAGE}, ['session_id'])
register('get_bot_task', {'task_id': S}, ['task_id'])
register('get_bot_requirements', {'task_id': S, **PAGE}, ['task_id'])
register('claim_bot_task', {'task_id': S, 'version': I, 'runtime_fence': S}, ['task_id', 'version', 'runtime_fence'])
register('check_bot_task', {'task_id': S, 'fence': S, 'before_action': FLAG, 'before_measurement': FLAG}, ['task_id', 'fence'])
register('checkpoint_bot_task', {'task_id': S, 'fence': S, 'snapshot': S, 'summary': S,
    'rationale': S, 'unfinished': A, 'capture': CAPTURE, 'context': CONTEXT},
    ['task_id', 'fence', 'snapshot', 'summary', 'rationale', 'unfinished', 'capture'])
register('finish_bot_task', {'task_id': S, 'fence': S, 'dispatch_only': FLAG, 'report': {
    'type': 'object', 'properties': REPORT, 'required': REPORT_REQUIRED, 'additionalProperties': False}},
    ['task_id', 'fence', 'report'])
register('hold_bot_task', {'task_id': S, 'fence': S, 'reason': S}, ['task_id', 'fence', 'reason'])
register('recover_bot_task', {'task_id': S, 'version': I, 'runtime_fence': S, 'confirm_stopped': S},
    ['task_id', 'version', 'runtime_fence', 'confirm_stopped'])
register('cancel_bot_task', {'task_id': S, 'include_descendants': FLAG, 'expected_descendants': A,
    'requested_by_bot': S, 'version': I, 'reason': S},
    ['task_id', 'version', 'reason'])
register('send_bot_message', {'task_id': S, 'from_bot_id': S, 'body': S,
    'kind': {'enum': ['question', 'answer', 'objection', 'dependency', 'handoff', 'report']},
    'blocking': FLAG, 'reply_to': S, 'evidence': A},
    ['task_id', 'from_bot_id', 'body', 'kind', 'blocking', 'evidence'])
register('resolve_bot_message', {'message_id': S, 'reason': S, 'evidence': A}, ['message_id', 'reason', 'evidence'])

def _fixed_context(context):
    """Evidence may advance; assignment premises require reassessment."""
    fixed = copy.deepcopy(context)
    fixed.get('environment', {}).pop('engineering', None)
    return fixed


class BotDevelopmentMixin:
    def _bd_project(self, s, actor, sid, active=True):
        d = self._dev_session(s, actor, sid)
        p = self._dev_get(s, 'bot_projects', sid)
        org = self._dev_get(s, 'organizations', p['organization_id'])
        if active:
            require(p['enabled'] and org['enabled'], 'mode_disabled', 'Bot development is disabled')
            require(not s.get('review_automation', {}).get(sid, {}).get('enabled'),
                    'conflict', 'Disable legacy review automation before running Bot development')
        return p, d

    def _bd_binding(self, s, sid, bid):
        return self._dev_get(s, 'bot_bindings', digest([sid, 'development:' + bid]))

    def _bd_actor(self, s, actor, sid, bid):
        p, d = self._bd_project(s, actor, sid)
        b = self._bd_binding(s, sid, bid)
        bot, org = self._persistent_identity(s, bid)
        require(b['enabled'] and bot['enabled'] and org['id'] == p['organization_id'],
                'mode_disabled', 'Bot binding is disabled')
        require(b['principal_id'] == actor['id'], 'unauthorized', 'Act only as your bound Bot')
        self.allowed(actor, 'work')
        return b, bot, p, d

    def _bd_owner(self, actor, p):
        return actor['kind'] == 'human' and actor['id'] == p['owner']

    def _bd_subordinate(self, s, manager, target):
        seen = set()
        while target and target not in seen:
            if target == manager: return True
            seen.add(target)
            target = self._dev_get(s, 'persistent_bots', target)['parent_bot_id']
        return False

    def _bd_task_rows(self, s, sid, con):
        return [self._dev_get(s, 'bot_tasks', r[0]) for r in con.execute(
            'SELECT id FROM records WHERE collection=? AND session_id=? ORDER BY id', ('bot_tasks', sid))]

    @staticmethod
    def _bd_public(task):
        return {k: copy.deepcopy(v) for k, v in task.items() if k not in {'fence', 'runtime_fence', 'stamp'}}

    def cmd_configure_bot_project(self, s, actor, a, fx, n, con):
        d = self._dev_session(s, actor, a['session_id']); self._dev_human(actor, d)
        org = self._organization_owner(s, actor, a['organization_id'])
        require(d['owner'] == org['owner'] and d.get('active_state'), 'invalid_input', 'Initialize an owner-matched development state')
        bot, _ = self._persistent_identity(s, a['lead_bot_id'])
        require(bot['organization_id'] == org['id'], 'scope_denied', 'Lead belongs to another organization')
        old = s.get('bot_projects', {}).get(d['id'], {})
        require(a['version'] == old.get('version', 0), 'stale_basis', 'Bot project changed')
        require(not old or old['organization_id'] == org['id'], 'scope_denied', 'Organization is immutable')
        require(a['acceptance'], 'invalid_input', 'Explicit acceptance conditions required')
        if a['enabled']:
            require(not s.get('review_automation', {}).get(d['id'], {}).get('enabled'), 'conflict', 'Disable review automation first')
            require(not any(j['status'] in {'pending', 'running', 'failed', 'interrupted'} for j in
                s.get('mentor_jobs', {}).values() if j['session_id'] == d['id']),
                'conflict', 'Reconcile legacy jobs, or use a separate Bot development session')
        if old and a['enabled'] and not old['enabled']:
            require(not any(t['status'] in {'running', 'held', 'waiting'} for t in self._bd_task_rows(s, d['id'], con)),
                    'conflict', 'Reconcile stopped Bot tasks before re-enabling the project')
        return self._dev_save(s, fx, 'bot_projects', dict(a, id=d['id'], owner=actor['id'],
            workflow='bot_development', version=a['version'] + 1, created_seq=s['seq'] + 1))

    def cmd_bind_development_bot(self, s, actor, a, fx, n, con):
        p, d = self._bd_project(s, actor, a['session_id'], active=False)
        self._organization_owner(s, actor, p['organization_id']); self._dev_human(actor, d)
        bot, org = self._persistent_identity(s, a['bot_id'])
        require(org['id'] == p['organization_id'], 'scope_denied', 'Bot belongs to another organization')
        principal = s['principals'].get(a['principal_id'])
        require(principal and principal.get('enabled', True) and a['principal_id'] in d['actors'],
                'unauthorized', 'Explicit participating principal required')
        self._dev_session(s, principal, d['id']); self.allowed(principal, 'work')
        self._dev_paths(a['write_scope'], True)
        require(all(in_scope(path, d['write_scope']) for path in a['write_scope']), 'scope_denied', 'Binding exceeds session scope')
        role = 'development:' + bot['id']; key = digest([d['id'], role])
        old = s.get('bot_bindings', {}).get(key, {})
        require(a['version'] == old.get('version', 0), 'stale_basis', 'Binding changed')
        require(all(not b['enabled'] or b['principal_id'] == a['principal_id'] for b in self._bot_bindings(s, bot['id'], con)),
                'unauthorized', 'Persistent Bot must retain its delegated principal across active bindings')
        rt = s.get('bot_runtimes', {}).get(bot['id'])
        require(not rt or rt['principal_id'] == a['principal_id'], 'unauthorized', 'Runtime principal differs')
        return self._dev_save(s, fx, 'bot_bindings', dict(a, id=key, role=role, workflow='bot_development',
            subject_id=bot['id'], version=a['version'] + 1, created_seq=s['seq'] + 1))

    def _bd_assign(self, s, actor, a, fx, n, con, consultation=False, standing=None, studio=None, handoff=None):
        p, d = self._bd_project(s, actor, a['session_id']); self.allowed(actor, 'work')
        b = self._bd_binding(s, d['id'], a['bot_id']); bot, org = self._persistent_identity(s, a['bot_id'])
        require(b['enabled'] and bot['enabled'] and org['id'] == p['organization_id'], 'mode_disabled', 'Assignee disabled')
        if handoff is not None:
            self._handoff_accept_authority(s,actor,handoff,con)
        elif studio is not None:
            self._studio_task_authority(s, actor, studio['change'], studio['mode'])
            require(studio['change']['session_id'] == d['id'], 'scope_denied', 'Studio request belongs to another project')
        elif standing is not None:
            self._continuation_valid(s, actor, standing)
            require(standing['bot_id'] == a['bot_id'] and standing['session_id'] == a['session_id'],
                    'unauthorized', 'Standing responsibility cannot assign another Bot')
        elif not self._bd_owner(actor, p):
            sender, _, _, _ = self._bd_actor(s, actor, d['id'], a.get('requested_by_bot'))
            require(consultation or sender['can_assign'] and self._bd_subordinate(s, sender['bot_id'], b['bot_id']),
                    'unauthorized', 'Assignment exceeds the manager delegation')
        require(not consultation or a['kind'] == 'report' and not a['write_scope'],
                'unauthorized', 'Consultation grants no edit scope')
        state = self._continuity_state(s, actor, a['state_id'])
        require(state['session_id'] == d['id'], 'scope_denied', 'Input belongs to another project')
        require(a['completion'], 'invalid_input', 'Task completion conditions required')
        self._dev_paths(a['write_scope'], True); self._dev_paths(a['dependencies'])
        require(all(in_scope(path, b['write_scope']) and in_scope(path, d['write_scope']) for path in a['write_scope']),
                'scope_denied', 'Task exceeds delegated scope')
        manifest = self._manifest(s, state['snapshot'])
        require(set(a['dependencies']) <= set(manifest), 'invalid_input', 'Dependency must exist in the input state')
        require(len(a['after_tasks']) == len(set(a['after_tasks'])), 'invalid_input', 'Duplicate prerequisite')
        if a['after_tasks']:
            a.setdefault('input_policy', 'use_output' if a['kind'] == 'verify' else 'order_only')
        else:
            require(a.get('input_policy') != 'use_output', 'invalid_input', 'Choose a prerequisite for use_output')
        for dep in a['after_tasks']:
            other = self._dev_get(s, 'bot_tasks', dep)
            require(other['session_id'] == d['id'], 'scope_denied', 'Cross-project dependency')
        parent = a.get('parent_task_id')
        if parent:
            old = self._dev_get(s, 'bot_tasks', parent)
            require(all(in_scope(path, old['write_scope']) for path in a['write_scope']),
                    'scope_denied', 'Child scope exceeds this assignment')
            if old.get('candidate_id'): a.setdefault('candidate_id', old['candidate_id'])
            a.setdefault('requirement_refs', copy.deepcopy(old.get('requirement_refs', [])))
            a.setdefault('issue_ids', copy.deepcopy(old.get('issue_ids', [])))
            require(old['session_id'] == d['id'] and old['status'] == 'running', 'invalid_state', 'Parent must be running')
            bot_dependencies.check_wait(s, old, a['after_tasks'])
            if a['kind'] == 'verify':
                bot_submission.check_reviewer(s, old, bot['id'], b['principal_id'])
            require(not self._bd_subordinate(s, bot['id'], old['bot_id']) or bot['id'] == old['bot_id'],
                    'invalid_input', 'Child work cannot be assigned to a parent manager')
        task = dict(a, id=uid('btask'), workflow='bot_development', subject_id=bot['id'], principal_id=b['principal_id'],
            status='pending', version=1, attempt=0, generation=d['generation'], discussion_version=0,
            dependency_hashes={path: manifest[path]['hash'] for path in a['dependencies']},
            children=[], reports=[], created_seq=s['seq'] + 1, created_at=self.clock(), author=actor['id'])
        if parent: self._inherit_continuation(old, task)
        task['requirement_refs'] = selected_refs(s, state['context'], a.get('requirement_refs'))
        bot_submission.check_assignment(s, b, task)
        bot_submission.freeze(self, s, state, task)
        if task.get('request_measurement'):
            task['measurement_request'] = bot_submission.measurement_request(self, s, task)
        self._issue_assignment(s, actor, task, fx)
        self._dev_save(s, fx, 'bot_tasks', task)
        n.append({'type': 'bot_assignment', 'target': d['id'], 'session_id': d['id'], 'task_id': task['id'], 'zones': [d['zone']]})
        return self._bd_public(task)

    def cmd_assign_bot_task(self, s, actor, a, fx, n, con):
        require(not a.get('parent_task_id'), 'invalid_input', 'Create child work through the fenced parent report')
        task = self._bd_assign(s, actor, a, fx, n, con)
        if task['after_tasks']:
            bot_dependencies.propagate(self, s, task['session_id'], fx, n, con)
        return self._bd_public(s['bot_tasks'][task['id']])

    def cmd_get_bot_project(self, s, actor, a, fx, n, con):
        p, d = self._bd_project(s, actor, a['session_id'], active=False)
        return {'project': p, 'session': d, 'mentor_required': False,
                'bindings': [copy.deepcopy(b) for b in s.get('bot_bindings', {}).values()
                             if b['session_id'] == d['id'] and b.get('workflow') == 'bot_development']}

    def cmd_list_bot_tasks(self, s, actor, a, fx, n, con):
        self._bd_project(s, actor, a['session_id'], active=False)
        limit = a.get('limit', 30)
        rows = con.execute('SELECT id FROM records WHERE collection=? AND session_id=? AND id>? ORDER BY id LIMIT ?',
            ('bot_tasks', a['session_id'], a.get('after', ''), limit + 1)).fetchall()
        return {'items': [self._bd_public(s['bot_tasks'][r[0]]) for r in rows[:limit]],
                'next_cursor': rows[limit-1][0] if len(rows) > limit else None}

    def _bd_stamp(self, s, actor, task, con):
        self._check_continuation_task(s, actor, task)
        bot_submission.check_baseline(self, s, task)
        from .bot_experience_checks import validate
        validate(self, s, task, con)
        b, bot, p, d = self._bd_actor(s, actor, task['session_id'], task['bot_id'])
        require(not task.get('studio_request_id') or actor['kind']=='agent','unauthorized','Studio Bot execution requires an agent identity')
        require(d['mode'] == 'execute', 'mode_disabled', 'Bot execution is not delegated')
        require(d['generation'] == task['generation'], 'stale_basis', 'Project baseline changed; assign a new task')
        require(all(in_scope(path, b['write_scope']) and in_scope(path, d['write_scope']) for path in task['write_scope']),
                'scope_denied', 'Delegated scope changed')
        require(task['principal_id'] == actor['id'], 'unauthorized', 'Task belongs to another principal')
        require(not stale_refs(s, task.get('requirement_refs', [])), 'stale_basis', 'Requirements changed; reassess and assign a new task')
        rt = self._runtime_fence(s, actor, bot['id'], task['runtime_fence'], con)
        dependencies = []
        for ident in task['after_tasks']:
            dep, chain = bot_dependencies.resolve(s, task['session_id'], ident)
            require(dep['status'] == 'completed', 'dependency_pending', 'Required task has not completed')
            require(not stale_refs(s, dep.get('requirement_refs', [])), 'stale_basis', 'Dependency requirements changed; reassess upstream work')
            dependencies.append([ident, chain])
        ancestors = []; parent = bot['parent_bot_id']
        while parent:
            node = self._dev_get(s, 'persistent_bots', parent)
            ancestors.append([node['id'], node['version']]); parent = node['parent_bot_id']
        return {'project': p['version'], 'session': d['version'], 'binding': b['version'], 'bot': bot['version'],
                'organization': s['organizations'][bot['organization_id']]['version'], 'runtime': rt['version'],
                'discussion': task['discussion_version'], 'dependencies': dependencies, 'ancestors': ancestors}

    def _bd_checked(self, s, actor, a, con):
        task = self._dev_get(s, 'bot_tasks', a['task_id'])
        require(task['status'] == 'running' and task.get('fence') == a['fence'], 'stale_basis', 'Task lease replaced or stopped')
        require(task['stamp'] == self._bd_stamp(s, actor, task, con), 'stale_basis', 'Task context changed')
        return task

    def _bd_messages(self, s, task, con):
        return [self._dev_get(s, 'bot_task_messages', row[0]) for row in con.execute(
            'SELECT id FROM records WHERE collection=? AND subject_id=? ORDER BY created_seq, id', ('bot_task_messages', task['id']))]

    def cmd_get_bot_requirements(self, s, actor, a, fx, n, con):
        task = self._dev_get(s, 'bot_tasks', a['task_id'])
        _, session = self._bd_project(s, actor, task['session_id'], active=False)
        limit = a.get('limit', 30)
        entries = sorted((v for v in s['entries'].values() if v['type'] == 'requirement'
            and not v.get('retracted') and v['zone'] == session['zone'] and v['id'] > a.get('after','')), key=lambda v:v['id'])
        return {'items':[{'reference':{'requirement_id':v['id'],'revision_id':v['revision_id']},
                    'description':v['data'].get('description',v['id']),
                    'verification_checks':v['data'].get('verification_checks',[])} for v in entries[:limit]],
                'next_cursor':entries[limit-1]['id'] if len(entries)>limit else None,
                'purpose':'Available definitions, not assigned requirements or fulfillment'}

    def cmd_get_bot_task(self, s, actor, a, fx, n, con):
        task = self._dev_get(s, 'bot_tasks', a['task_id'])
        p, d = self._bd_project(s, actor, task['session_id'], active=False)
        bot, org = self._persistent_identity(s, task['bot_id'])
        result = {'task': self._bd_public(task), 'project': p,
            'zone': d['zone'],
            'development': self.cmd_get_development_state(s, actor, {'state_id': task.get('output_state', task['state_id'])}, fx, n, con),
            'children': [self._bd_public(self._dev_get(s, 'bot_tasks', ident)) for ident in task['children']],
            'messages': self._bd_messages(s, task, con), 'bot': bot, 'organization': org,
            'limits': {'write_scope': task['write_scope'], 'constraints': d['constraints'], 'formal_adoption': False}}
        result['team'] = [{'binding': copy.deepcopy(b), 'bot': copy.deepcopy(s['persistent_bots'][b['bot_id']])}
            for b in s.get('bot_bindings', {}).values()
            if b['session_id'] == d['id'] and b.get('workflow') == 'bot_development' and b['enabled']]
        pending = list(task['children']); candidates = []; visited = set()
        while pending and len(visited) < 100:
            ident = pending.pop(0)
            if ident in visited: continue
            visited.add(ident); child = self._dev_get(s, 'bot_tasks', ident); pending.extend(child['children'])
            if child.get('change_id'):
                change = self._dev_get(s, 'dev_changes', child['change_id'])
                candidates.append({'task_id': ident, 'status': child['status'], 'candidate_id': child.get('candidate_id'), 'change': change})
        result['own_change'] = self._dev_get(s, 'dev_changes', task['change_id']) if task.get('change_id') else None
        result['design_assessment'] = self.cmd_get_design_assessment(s, actor, {
            'baseline_state_id': task['state_id'], 'state_id': task.get('output_state', task['state_id'])}, fx, n, con)
        result['design_assessment']['task_requirement_refs'] = copy.deepcopy(task.get('requirement_refs', []))
        result['candidate_changes'] = candidates
        result['stop_scope'] = bot_dependencies.stop_scope(s, task)
        if task.get('selection_id'):
            result['selection'] = self._dev_get(s, 'bot_decisions', task['selection_id'])
        from .bot_followups import view as followup_view
        result.update(followup_view(s, task))
        result['issues'] = self._issue_context(s, actor, task, con)
        result['candidates_truncated'] = bool(pending)
        if self._binding_access(s, actor, self._bd_binding(s, task['session_id'], task['bot_id'])):
            result['memory'] = self._persistent_memory_page(s, actor, bot, org, {'limit': 30}, con, recent=True)
            result['learning_plan'] = self._learning_context(s, actor, task)
        result['working_state'] = self._working_context(s, actor, task)
        result.update(self._crew_context(s, actor, task, con))
        if task.get('experience_check'):
            from .bot_experience_checks import view
            result['experience_check'] = view(self, s, actor, task, con)
        result.update(self._studio_bot_context(s, task))
        link = s.get('product_sessions', {}).get(task['session_id'], {})
        signal = s.get('product_signals', {}).get(link.get('signal_id'))
        if signal and signal['revision_id'] == link.get('source_revision'):
            result.update(self._production_context(s, actor, signal, con))
        result['onboarding'] = self._crew_setup_context(s, actor, task)
        if task.get('handoff_from'):
            result['handoff'] = copy.deepcopy(s['bot_handoffs'][task['handoff_from']])
            result['predecessors'] = [self._bd_public(s['bot_tasks'][ident]) for ident in task.get('predecessor_task_ids',[])]
        return result

    def cmd_claim_bot_task(self, s, actor, a, fx, n, con):
        task = self._dev_get(s, 'bot_tasks', a['task_id'])
        require(task['version'] == a['version'] and task['status'] == 'pending', 'conflict', 'Task is not pending at this version')
        others=[t for t in s.get('bot_tasks',{}).values() if t['principal_id']==actor['id'] and t['id']!=task['id'] and t['status'] in {'running','held','handoff_requested'}]
        require(not others or task.get('studio_mode')!='ask' and not any(t.get('studio_mode')=='ask' for t in others),
                'capacity_pending','A read-only Ask requires an exclusive executor identity')
        task['runtime_fence'] = a['runtime_fence']; task['stamp'] = self._bd_stamp(s, actor, task, con)
        d = self._dev_session(s, actor, task['session_id'])
        require(sum(t['status'] == 'running' for t in self._bd_task_rows(s, d['id'], con)) < d['max_parallel'],
                'capacity_pending', 'Delegated concurrency reached')
        require(d['max_executions'] is None or d['used_executions'] < d['max_executions'], 'budget_exhausted', 'Execution allowance reached')
        bot_dependencies.bind_inputs(self, s, task)
        d['used_executions'] += 1; self._dev_save(s, fx, 'dev_sessions', d)
        task.update(status='running', version=task['version'] + 1, attempt=task['attempt'] + 1, fence=uid('bclaim'))
        self._dev_save(s, fx, 'bot_tasks', task)
        return {'task': task, 'context': self.cmd_get_bot_task(s, actor, {'task_id': task['id']}, fx, n, con)}

    def cmd_check_bot_task(self, s, actor, a, fx, n, con):
        task = self._bd_checked(s, actor, a, con)
        if a.get('before_action') or a.get('before_measurement'):
            self._learning_guard(s, actor, task, con)
        if a.get('before_measurement'):
            bot_submission.recheck_measurement(self, s, task, con)
        return {'allowed': True, 'task_id': task['id'], 'attempt': task['attempt']}

    def cmd_checkpoint_bot_task(self, s, actor, a, fx, n, con):
        return self._bd_checkpoint(s, actor, a, fx, n, con, work_status='working')

    def _bd_begin_change(self, s, actor, task, args, fx, n, con):
        # Use a Core-assigned backlink. A different hierarchy can consume
        # this shared change by ID without a parent/child relationship.
        change = self.cmd_begin_change(s, actor, args, fx, n, con)
        change['producer_task_id'] = task['id']
        return self._dev_save(s, fx, 'dev_changes', change)

    def _bd_checkpoint(self, s, actor, a, fx, n, con, *, work_status):
        task = self._bd_checked(s, actor, a, con); self.allowed(actor, 'record')
        require(task['write_scope'], 'scope_denied', 'This assignment has no file write scope')
        if 'context' in a:
            current = self._continuity_state(s, actor, task.get('output_state', task['state_id']))
            require(_fixed_context(a['context']) == _fixed_context(current['context']),
                    'scope_denied', 'Bot evidence checkpoint cannot change goals or constraints; request reassessment and new assignment')
        if not task.get('change_id'):
            change = self._bd_begin_change(s, actor, task, {'state_id': task.get('output_state', task['state_id']), 'title': task['title'],
                'purpose': task['title'], 'write_scope': task['write_scope'], 'dependencies': task['dependencies'],
                'assignee': actor['id'], 'requirement_refs': task.get('requirement_refs', [])}, fx, n, con)
            if task.get('integration') and (task.get('selection_id') or task.get('parent_task_id')
                                               or task.get('studio_request_id')):
                # Keep the immutable integrated head as the checkpoint parent.
                # The shared diff must still include the selected design.
                origin = s['dev_states'][task['state_id']]
                before = self._manifest(s, origin['snapshot'])
                change.update(base_state=origin['id'], dependency_hashes={
                    p: before[p]['hash'] for p in task['dependencies']})
                self._dev_save(s, fx, 'dev_changes', change)
            task['change_id'] = change['id']
        change = self._dev_get(s, 'dev_changes', task['change_id'])
        result = self.cmd_checkpoint_change(s, actor, {'change_id': change['id'], 'version': change['version'],
            **{k: a[k] for k in ('snapshot', 'summary', 'rationale', 'unfinished', 'capture')},
            **({'context': a['context']} if 'context' in a else {}), 'work_status': work_status}, fx, n, con)
        task.update(output_state=result['state']['id'], version=task['version'] + 1)
        self._dev_save(s, fx, 'bot_tasks', task)
        return result

    def cmd_propose_bot_requirements(self, s, actor, a, fx, n, con):
        from .requirement_mapping import validate_links, mapped_context
        task = self._bd_checked(s, actor, a, con)
        require(task.get('studio_mode') != 'ask', 'scope_denied', 'Ask cannot create a change')
        require(a['links'], 'invalid_input', 'At least one sourced requirement link required')
        state = self._continuity_state(s, actor, task.get('output_state', task['state_id']))
        refs = validate_links(self, s, actor, a['links'], self._manifest(s, state['snapshot']))
        context = mapped_context(state['context'], a['links'], refs, {'task_id':task['id'],'author':actor['id']})
        change = self.cmd_begin_change(s, actor, {'state_id':state['id'],'title':a['summary'],
            'purpose':'Proposed requirement mapping','assignee':actor['id'],'write_scope':task['write_scope'],
            'dependencies':task['dependencies']}, fx,n,con)
        result = self.cmd_checkpoint_change(s,actor,{'change_id':change['id'],'version':change['version'],
            'snapshot':state['snapshot'],'summary':a['summary'],'rationale':'Sourced requirement link proposal; existing acceptance unchanged',
            'unfinished':['Requirement mapping needs review; verification is still required'], 'work_status':'working',
            'context':context,'capture':{'scope':'Existing saved files; metadata-only mapping proposal','missing':[]}},fx,n,con)
        result['change'] = self.cmd_share_change(s,actor,{'change_id':change['id'],'version':result['change']['version']},fx,n,con)['change']
        return {**result,'proposed':True,'formal_adoption':False,'active_task_unchanged':True}

    def cmd_integrate_bot_task(self, s, actor, a, fx, n, con):
        task = self._bd_checked(s, actor, a, con)
        self._learning_guard(s, actor, task, con)
        result = self._bd_integrate(s, actor, task, a, fx, n, con)
        if result['integrated']:
            task['version'] += 1
            self._dev_save(s, fx, 'bot_tasks', task)
        return {**result, 'task': self._bd_public(task), 'formal_adoption': False}

    def _bd_integrate(self, s, actor, task, a, fx, n, con):
        binding = self._bd_binding(s, task['session_id'], task['bot_id'])
        require(task.get('studio_mode') != 'ask' and binding['can_integrate'],
                'unauthorized', 'Integration is not delegated to this Bot')
        require(not task.get('output_state'), 'invalid_state',
                'Integration requires an unedited task; preserve saved edits in a separate change')
        require(a['state_id'] == task['state_id'], 'stale_basis', 'Integration target is not the pinned task input')
        preview = a.get('preview', False)
        if not preview:
            bot_selection.check(s, task, a['changes'])
        for ref in a['changes']:
            change = self._dev_get(s, 'dev_changes', ref['id'])
            require(all(in_scope(path, binding['write_scope']) and in_scope(path, task['write_scope'])
                for path in self._changed(s, s['dev_states'][change['base_state']]['snapshot'], s['dev_states'][change['head']]['snapshot'])),
                'scope_denied', 'Integration exceeds delegated write scope')
        result = self.cmd_integrate_changes(s, actor, {'state_id': a['state_id'],
            'changes': a['changes'], 'summary': a['summary']}, fx, n, con, preview=preview)
        require(not result['conflicts'], 'conflict', 'Candidate integration remains unresolved', conflicts=result['conflicts'])
        require(_fixed_context(result['state']['context']) == _fixed_context(s['dev_states'][task['state_id']]['context']),
                'scope_denied', 'Integrated assignment premises changed; select the candidate in a new assignment')
        if not preview:
            task.update(output_state=result['state']['id'], integration={
                'state_id': result['state']['id'], 'decision_id': task.get('selection_id'),
                'changes': result['state']['integrated_changes']})
        return result

    def _bd_save_candidate(self, s, actor, task, status, fx, n, con):
        # A parent needs a shareable change even when the subordinate only
        # integrated. Preserve the actual integration and its provenance.
        if not (task.get('studio_request_id') or task.get('parent_task_id')):
            return
        if task.get('output_state') and not task.get('change_id'):
            integrated=s['dev_states'][task['output_state']]
            change=self._bd_begin_change(s,actor,task,{'state_id':task['state_id'],'title':task['title']+' · Candidate',
                'purpose':'Integrated Bot candidate; not formally adopted','write_scope':task['write_scope'],
                'dependencies':task['dependencies'],'assignee':actor['id'],'requirement_refs':task.get('requirement_refs',[])},fx,n,con)
            saved=self.cmd_checkpoint_change(s,actor,{'change_id':change['id'],'version':change['version'],
                'snapshot':integrated['snapshot'],'context':integrated['context'],'summary':integrated['summary'],
                'rationale':'Candidate from integration '+integrated['id'],'unfinished':integrated['unfinished'],
                'capture':integrated['capture'],'work_status':{'cancelled':'paused', 'blocked':'paused'}.get(
                    status,status)},fx,n,con)
            self.cmd_share_change(s,actor,{'change_id':change['id'],'version':saved['change']['version']},fx,n,con)
            task.update(change_id=change['id'],integrated_state=integrated['id'],output_state=saved['state']['id'])
            self._dev_save(s,fx,'bot_tasks',task)

    @staticmethod
    def _bd_ready(s, task):
        return (task['status'] == 'waiting'
                and all(s['bot_tasks'][i]['status'] in TERMINAL for i in task['children'])
                and not any(s['bot_task_messages'][i]['status'] == 'open' for i in task.get('consultations', [])))

    def _bd_wake_parent(self, s, task, fx, n, con):
        if not task.get('parent_task_id'): return
        parent = self._dev_get(s, 'bot_tasks', task['parent_task_id'])
        if self._bd_ready(s, parent):
            parent.update(status='pending', version=parent['version'] + 1)
            self._dev_save(s, fx, 'bot_tasks', parent)
            n.append({'type': 'bot_reports_ready', 'session_id': parent['session_id'], 'target': parent['session_id'],
                'task_id': parent['id'], 'zones': [s['dev_sessions'][parent['session_id']]['zone']]})

    def cmd_finish_bot_task(self, s, actor, a, fx, n, con):
        task = self._bd_checked(s, actor, a, con); self.allowed(actor, 'record')
        report = copy.deepcopy(a['report'])
        dispatch = a.get('dispatch_only', False)
        if dispatch:
            from .crew_progress import check_dispatch
            check_dispatch(report)
        b = self._bd_binding(s, task['session_id'], task['bot_id'])
        if report['status'] in ('completed', 'waiting') or report['assignments'] or report['integrate_changes']:
            self._learning_guard(s, actor, task, con)
        validate_followups(self, s, actor, task, report)
        require(task.get('studio_mode') != 'ask' or (not report['assignments'] and not report['integrate_changes']),
                'scope_denied', 'Ask cannot delegate edits or integrate candidates')
        if report['status'] == 'completed':
            require(not any(m['blocking'] and m['status'] != 'resolved' for m in self._bd_messages(s, task, con)),
                    'dependency_pending', 'Resolve blocking discussion before completing work')
            require(all(s['bot_tasks'][i]['status'] in TERMINAL for i in task['children']),
                    'dependency_pending', 'Child work is still active')
        # Reports are shared with project peers; these explanations are private
        # to the executor and owner, through the existing learning-use records.
        uses = report.pop('experience_uses', None) or []
        require(len({u['memory_id'] for u in uses}) == len(uses), 'invalid_input', 'Duplicate memory use in report')
        for use in uses:
            # Same transaction as the report: invalid links or later failures
            # roll back all links. Never infer use or bypass the standalone checks.
            self.cmd_record_bot_learning_use(s, actor,
                {'task_id': task['id'], 'fence': a['fence'], **use}, fx, n, con)
        from .bot_experience_checks import finish
        finish(self, s, actor, task, report, fx, con)
        require(not report['assignments'] or report['status'] == 'waiting', 'invalid_input', 'Parent must wait for assigned work')
        assigned = []
        for assignment in report['assignments']:
            child = self._bd_assign(s, actor, {**assignment, 'session_id': task['session_id'],
                'requested_by_bot': task['bot_id'], 'parent_task_id': task['id']}, fx, n, con)
            task['children'].append(child['id'])
            assigned.append(child['id'])
        bind_followups(report, assigned)
        outstanding = any(s['bot_tasks'][i]['status'] not in TERMINAL for i in task['children'])
        questions = [s['bot_task_messages'][i] for i in task.get('consultations', [])]
        require(report['status'] != 'waiting' or outstanding or any(q['status'] == 'open' for q in questions),
                'invalid_input', 'Waiting requires child work or a consultation that is still open. Review the returned outcome first')
        if report['integrate_changes']:
            self._bd_integrate(s, actor, task, {'state_id': task['state_id'],
                'changes': report['integrate_changes'], 'summary': report['summary']}, fx, n, con)
        bot_submission.verify(self, s, actor, task, report, a['fence'], fx, n, con)
        crew_transfer.publish(self, s, actor, task, report, con)
        if report['status'] == 'completed':
            bot_selection.check_submission(self, s, task)
        if report['status'] in TERMINAL:
            self._bd_save_candidate(s, actor, task, report['status'], fx, n, con)
        if task.get('change_id'):
            change = self._dev_get(s, 'dev_changes', task['change_id'])
            if change['sharing'] == 'local' and change['checkpoints']:
                self.cmd_share_change(s, actor, {'change_id': change['id'], 'version': change['version']}, fx, n, con)
        task['reports'].append({'attempt': task['attempt'], 'report': report, 'principal_id': actor['id'],
            'state_id': task.get('output_state', task['state_id']), 'seq': s['seq'] + 1,
            'input_versions': copy.deepcopy(task['stamp']),
            'environment': copy.deepcopy(s['bot_runtimes'][task['bot_id']]['environment'])})
        task['reports'][-1]['design_assessment'] = self.cmd_get_design_assessment(s, actor, {
            'baseline_state_id': task['state_id'], 'state_id': task.get('output_state', task['state_id'])}, fx, n, con)
        task['reports'][-1]['design_assessment']['task_requirement_refs'] = copy.deepcopy(task.get('requirement_refs', []))
        if dispatch:
            task['reports'][-1]['dispatch_only'] = True
        task.update(status=report['status'], version=task['version'] + 1); task.pop('fence', None)
        self._dev_save(s, fx, 'bot_tasks', task)
        team = {'session_id': task['session_id'], 'version': s['bot_projects'][task['session_id']]['version']}
        from .bot_learning_basis import captured_inputs
        state_id = task.get('output_state', task['state_id'])
        capture = captured_inputs(self, s, task, state_id, s['seq']+1, con)
        memory = self._save_bot_memory(s, fx, team, actor, dict(session_id=task['session_id'], role=b['role'],
            state_id=state_id, visibility='role', observation=report['summary'], applicability='Recheck this task, state and acceptance before reuse.',
            limitations=report['unverified'], evidence=[task['id'], state_id], **capture,
            assessment='inconclusive', source='measurement_dispatch' if dispatch else 'bot_development',
            job_id=task['id']))
        org = s['organizations'][s['persistent_bots'][task['bot_id']]['organization_id']]
        if not dispatch and org.get('share_reflections'):
            self._bd_share_memory(s, actor, org, memory, fx)
        self._working_report(s, actor, task, fx)
        if not dispatch:
            self._learning_enqueue(s, actor, task, fx)
        self._bd_wake_parent(s, task, fx, n, con)
        if task['status'] in TERMINAL: self._crew_return_response(s, task, fx, n)
        self._studio_return_bot_report(s, actor, task, fx, n, con)
        if task['status'] in TERMINAL or assigned:
            bot_dependencies.propagate(self, s, task['session_id'], fx, n, con)
        return {'task': self._bd_public(s['bot_tasks'][task['id']]), 'memory_id': memory['id'], 'formal_adoption': False}

    def _bd_share_memory(self, s, actor, org, memory, fx):
        # Internal helper only (not a registered API).
        self._dev_save(s, fx, 'organization_memories', dict(id=digest([org['id'], memory['id']]),
            organization_id=org['id'], subject_id=org['id'], memory_id=memory['id'], session_id=memory['session_id'],
            reason='Bot outcome reflection under owner sharing policy', organization_version=org['version'],
            shared_by=actor['id'], created_seq=s['seq'] + 1))

    def cmd_hold_bot_task(self, s, actor, a, fx, n, con):
        # Capture an interruption even when a dependency/profile changed; no edits or success accepted.
        task = self._dev_get(s, 'bot_tasks', a['task_id']); self._dev_session(s, actor, task['session_id'])
        require(task['principal_id'] == actor['id'] and task.get('fence') == a['fence'] and task['status'] == 'running',
                'unauthorized', 'Only the claimed executor may hold this task')
        task.update(status='held', hold_reason=a['reason'], version=task['version'] + 1)
        self._dev_save(s, fx, 'bot_tasks', task)
        return self._bd_public(task)

    def cmd_recover_bot_task(self, s, actor, a, fx, n, con):
        task = self._dev_get(s, 'bot_tasks', a['task_id'])
        require(task['version'] == a['version'] and task['status'] in {'running', 'held'}, 'conflict', 'Task changed or cannot be recovered')
        old_runtime = task['runtime_fence']; task['runtime_fence'] = a['runtime_fence']
        require(old_runtime != a['runtime_fence'], 'conflict', 'Stop the previous runtime before recovery')
        require(task['stamp'] == self._bd_stamp(s, actor, task, con), 'stale_basis', 'Changed context requires a new assignment')
        task.update(status='running', fence=uid('bclaim'), version=task['version'] + 1,
            recovery={'reason': a['confirm_stopped'], 'principal_id': actor['id'], 'at': self.clock()})
        self._dev_save(s, fx, 'bot_tasks', task)
        return {'task': task, 'context': self.cmd_get_bot_task(s, actor, {'task_id': task['id']}, fx, n, con)}

    def cmd_cancel_bot_task(self, s, actor, a, fx, n, con):
        task = self._dev_get(s, 'bot_tasks', a['task_id']); p, _ = self._bd_project(s, actor, task['session_id'], active=False)
        if not self._bd_owner(actor, p):
            b, _, _, _ = self._bd_actor(s, actor, task['session_id'], a.get('requested_by_bot'))
            require(b['can_assign'] and self._bd_subordinate(s, b['bot_id'], task['bot_id']), 'unauthorized', 'Manager authority required')
        require(task['version'] == a['version'] and task['status'] not in TERMINAL, 'conflict', 'Task already ended or changed')
        scope = bot_dependencies.stop_scope(s, task)
        if 'expected_descendants' in a:
            require(sorted(a['expected_descendants']) == sorted(scope['descendants']), 'stale_basis',
                    'Delegated work changed. Review the stop scope again')
        ids = [task['id']] + (scope['descendants'] if a.get('include_descendants') else [])
        # Check every delegation before revoking any lease, including after a role change.
        if not self._bd_owner(actor, p):
            require(all(self._bd_subordinate(s, b['bot_id'], s['bot_tasks'][i]['bot_id']) for i in ids),
                    'unauthorized', 'A descendant is outside this manager delegation')
        for ident in ids:
            item = self._dev_get(s, 'bot_tasks', ident)
            if item.get('handoff_id'):
                h = self._dev_get(s, 'bot_handoffs', item['handoff_id'])
                h.update(phase='cancelled', version=h['version']+1)
                self._dev_save(s, fx, 'bot_handoffs', h)
            item.update(status='cancelled', version=item['version']+1, cancellation=a['reason'],
                        cancelled_by=actor['id'], cancellation_root=task['id'])
            item.pop('fence', None)
            self._bd_save_candidate(s, actor, item, 'cancelled', fx, n, con)
            self._dev_save(s, fx, 'bot_tasks', item)
            self._bd_wake_parent(s, item, fx, n, con)
            self._crew_return_response(s, item, fx, n)
            self._studio_return_bot_report(s, actor, item, fx, n, con)
        bot_dependencies.propagate(self, s, task['session_id'], fx, n, con)
        return self._bd_public(s['bot_tasks'][task['id']])

    def _bd_evidence(self, s, actor, sid, refs):
        for ref in refs:
            obj = next((s[t][ref] for t in ('dev_states', 'bot_tasks', 'bot_task_messages', 'bot_actions', 'bot_decisions', 'bot_issues') if ref in s.get(t, {})), None)
            require(obj and obj['session_id'] == sid, 'invalid_input',
                    'Evidence must use saved state, task, message, action, decision or issue IDs from this project. '
                    'For file evidence, cite its saved state ID and describe the path and hash in the rationale; '
                    'file paths and hashes alone are not record IDs.')

    def cmd_send_bot_message(self, s, actor, a, fx, n, con):
        task = self._dev_get(s, 'bot_tasks', a['task_id'])
        self._bd_actor(s, actor, task['session_id'], a['from_bot_id'])
        self._bd_evidence(s, actor, task['session_id'], a['evidence'])
        if a.get('reply_to'):
            parent = self._dev_get(s, 'bot_task_messages', a['reply_to'])
            require(parent['task_id'] == task['id'], 'scope_denied', 'Reply belongs to another task')
        msg = dict(a, id=uid('bmessage'), subject_id=task['id'], session_id=task['session_id'], status='open',
                   principal_id=actor['id'], created_seq=s['seq'] + 1)
        self._dev_save(s, fx, 'bot_task_messages', msg)
        task['discussion_version'] += 1; self._dev_save(s, fx, 'bot_tasks', task)
        return msg

    def cmd_resolve_bot_message(self, s, actor, a, fx, n, con):
        msg = self._dev_get(s, 'bot_task_messages', a['message_id'])
        p, _ = self._bd_project(s, actor, msg['session_id'])
        if not self._bd_owner(actor, p):
            self._bd_actor(s, actor, msg['session_id'], msg['from_bot_id'])
            require(actor['id'] == msg['principal_id'], 'unauthorized', 'Only author or owner can resolve')
        self._bd_evidence(s, actor, msg['session_id'], a['evidence'])
        if msg.get('response_task_id'):
            from .bot_experience_checks import view
            check = view(self, s, actor, self._dev_get(s, 'bot_tasks', msg['response_task_id']), con)
            if check is not None:
                # Resolving acknowledges/discards a response; it cannot make a
                # stale opinion usable. Preserve that distinction in history.
                msg['experience_check_resolution'] = {'available': check['available'],
                    'reason': check.get('reason'), 'formal_adoption': False}
        require(not msg.get('response_task_id') or msg['status'] != 'open',
                'dependency_pending', 'Read the consultation response before resolving')
        require(msg['status'] in {'open', 'answered', 'failed', 'blocked', 'cancelled'}, 'conflict', 'Already resolved')
        msg.update(status='resolved', resolution=a, resolved_by=actor['id'])
        self._dev_save(s, fx, 'bot_task_messages', msg)
        task = self._dev_get(s, 'bot_tasks', msg['task_id']); task['discussion_version'] += 1
        self._dev_save(s, fx, 'bot_tasks', task)
        return msg
