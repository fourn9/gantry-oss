"""Carry a recurring symptom into a development change and observe an external rollout."""
import json
from .development import in_scope
from .manifest_store import unpack
from .model import Fault, digest, require, uid
from .production_checks import observed
from .production_cases import lesson_key
from .production_recall import fault_result, recurring
from .production_records import safe_payload
from .requirement_traceability import stale_refs


def cohort(policy_id, revision):
    return 'process_' + digest([policy_id,revision])


def summarize(con, proposal, revision, applied_at, after):
    # One row per observation. Report an explicit bound even on heavily retried lines.
    rows = con.execute("SELECT body FROM records WHERE collection='production_samples' AND subject_id=? "
                       "ORDER BY created_seq,id LIMIT 10001", (cohort(proposal['policy_id'],revision),))
    units, failures = {}, set()
    truncated = False
    for index, (body,) in enumerate(rows):
        if index == 10000:
            truncated = True
            break
        row = unpack(con,json.loads(body))
        if applied_at is not None and (row['observed_at'] >= applied_at) != after:
            continue
        serial = row['unit']
        units.setdefault(serial,None)
        result = row['results'].get(proposal['check_id'])
        if result:
            if units[serial] is None:
                units[serial] = result['status'] if row['conditions'] == proposal['conditions'] else 'unknown'
            if result.get('code') == proposal['code']:
                failures.add(serial)
    assessed = sum(status in {'pass','fail'} for status in units.values())
    return {'process_revision':revision,'observed_units':len(units),'assessed_units':assessed,
            'unknown_units':len(units)-assessed,'first_pass_units':sum(v=='pass' for v in units.values()),
            'recurring_units':len(failures),'truncated':truncated,
            'coverage':'Submitted units only. First result under comparable test conditions. Recurrence counts any report of this code once per serial.'}


class ProductionFeedbackMixin:
    def _sample_process(self, s, fx, policy, event, checks):
        results = {}
        for row in event['results']:
            reasons = set(checks[row['id']]['reasons']) - {'fail'}
            results[row['id']] = {'status':'unknown' if reasons else row['status'],'code':row.get('code')}
        self._dev_save(s,fx,'production_samples',{
            'id':event['id'], 'created_seq':event['created_seq'], 'unit':event['unit'],
            'subject_id':cohort(policy['id'],event['process_revision']), 'conditions':event['conditions'],
            'observed_at':self._timestamp(event['occurred_at']), 'results':results})

    def cmd_propose_process_change(self, s, actor, a, fx, n, con):
        policy, unit = self._unit_basis(s,actor,a)
        event, group = self._failure(s,unit,a['failure_id'],a['check_id'])
        author = self._factory_author(s,actor,a,con,event)
        require(policy['id']==event['policy_id'] and event['process_revision'] and
                unit['faults'].get(a['check_id']) == event['id'], 'stale_basis', 'Pin the current failure')
        occurrence = recurring(con,policy,group)
        require(occurrence['recurring'], 'evidence_invalid', 'Not enough distinct units with this symptom')
        base = self._field_project_state(s,actor,a['project_id'],a['state_id'])
        session = self._dev_session(s,actor,base['session_id'])
        link = s.get('product_sessions',{}).get(session['id'],{})
        require(link.get('signal_id')==event['signal_id'] and link.get('source_revision')==event['signal_revision'],
                'scope_denied','Use the development session linked to this failure')
        require(session['active_state']==base['id'] and link['outcome']=='open', 'stale_basis','Refresh the working state')
        require(a['recipe'] in session['recipes'], 'recipe_not_allowed', 'Choose a delegated regression recipe')
        self._dev_paths(a['paths'])
        require(len(set(a['paths']))==len(a['paths']) and all(in_scope(p,session['write_scope']) for p in a['paths']),
                'scope_denied','Name only delegated files')
        if author.get('task_id'):
            task = s['bot_tasks'][author['task_id']]
            require(task['session_id']==session['id'] and task['state_id']==base['id'],
                    'scope_denied','Use the task baseline')
        proposal = {k:v for k,v in a.items() if k not in {'task_id','fence','basis','intent'}}
        proposal.update(**author, **occurrence, id=uid('improvement'), session_id=session['id'],
                        subject_id=lesson_key(event['id'],a['check_id']),
                        policy_id=policy['id'], policy_version=policy['version'], created_seq=s['seq']+1,
                        conditions=event['conditions'], previous_revision=event['process_revision'],
                        code=fault_result(event,a['check_id'])['code'], recipe_hash=session['recipes'][a['recipe']])
        self._factory_activity(s,actor,fx,n,policy,'improvement',proposal['id'],unit=unit['unit'])
        self._milestone(s,fx,n,session,'submission',a['title'],[base['id'],event['signal_revision'],proposal['id']])
        return self._dev_save(s,fx,'process_changes',proposal)

    def _process_basis(self, s, actor, a):
        proposal = self._dev_get(s,'process_changes',a['process_change_id'])
        policy = self._factory_policy(s,actor,proposal['project_id'])
        session = self._dev_session(s,actor,proposal['session_id'])
        if 'state_id' in a:
            require(proposal['id'] not in s.get('process_rollouts',{}), 'conflict','Already reported as applied')
            require(policy['id']==proposal['policy_id'] and session.get('active_state')==a['state_id']
                    and session['recipes'].get(proposal['recipe'])==proposal['recipe_hash']
                    and s['product_sessions'][session['id']]['outcome']=='open',
                    'stale_basis', 'Refresh the selected change, recipe or policy')
        return proposal, policy, session

    def _process_candidate(self, s, actor, proposal, state_id):
        state = self._continuity_state(s,actor,state_id)
        require(not self._tool_blocked(s,state),'stale_basis','Refresh tool inputs')
        base = self._continuity_state(s,actor,proposal['state_id'])
        require(state['session_id']==proposal['session_id'] and state['id']!=base['id'],
                'evidence_invalid','Select a changed state from the same development session')
        change = s.get('dev_changes',{}).get(state.get('change_id'),{})
        shared = (change.get('head')==state_id and change.get('base_state')==base['id'] and
                  change.get('sharing') in {'shared','integrated'})
        integrated = state.get('integrated_changes') and state['parents'][0]==base['id']
        require(shared or integrated, 'stale_basis','Share the current change based on this proposal')
        paths = self._changed(s,base['snapshot'],state['snapshot'])
        require(paths and set(paths)<=set(proposal['paths']), 'scope_denied','Change differs from the proposed scope')
        require(state['context']==base['context'], 'stale_basis','Reassess changes to requirements or conditions')
        return state

    @staticmethod
    def _process_contract_current(s, contract):
        proposal = s['process_changes'][contract['process_change_id']]
        state = s['dev_states'][contract['input_state']]
        change = s.get('dev_changes',{}).get(state.get('change_id'),{})
        return (s['production_policy_heads'][proposal['project_id']]['version']==proposal['policy_version']
                and (state.get('integrated_changes') or change.get('head')==state['id'])
                and proposal['id'] not in s.get('process_rollouts',{}))

    def cmd_request_process_regression(self, s, actor, a, fx, n, con):
        proposal, policy, session = self._process_basis(s,actor,a)
        state = self._process_candidate(s,actor,proposal,a['state_id'])
        result = self._request_verdict(s,actor,session,state,proposal,a['verdict_file'],fx,n,con,
                                       process_id=proposal['id'])
        self._factory_activity(s,actor,fx,n,policy,'regression',result['id'],process_change_id=proposal['id'])
        return result

    def _process_evidence(self, s, actor, proposal, state, evaluation_id, con):
        detail = self._development_view(s,actor,state['id'],con,preview=False)
        evaluation = next((e for e in detail['evaluations'] if e['id']==evaluation_id and e['applicable']),None)
        require(evaluation and evaluation['verdict']=='pass' and detail['status']['verification']=='pass',
                'evidence_invalid','A passing evaluation of this exact state is required')
        execution = s['dev_executions'][evaluation['execution_id']]
        contract = s['dev_contracts'][execution['contract_id']]
        require(contract.get('process_change_id')==proposal['id'] and contract['status']=='done'
                and contract['submission']['execution_id']==execution['id']
                and contract['submission']['condition_met'] and execution['exit_code']==0
                and execution['recipe_hash']==proposal['recipe_hash']
                and contract['completion']['verdict_file'] in execution['changed_paths']
                and not stale_refs(s,contract.get('requirement_refs',[])),
                'evidence_invalid','An applicable process regression and unchanged requirements are required')
        return execution

    def cmd_record_process_rollout(self, s, actor, a, fx, n, con):
        safe_payload(a)
        proposal, policy, session = self._process_basis(s,actor,a)
        project = s['product_projects'][proposal['project_id']]
        self._dev_human(actor,project)
        state = self._process_candidate(s,actor,proposal,a['state_id'])
        execution = self._process_evidence(s,actor,proposal,state,a['evaluation_id'],con)
        self._field_project_artifact(s,actor,project,a['artifact_revision'])
        require(a['artifact_revision'] not in {state['snapshot'],execution['output_snapshot']},
                'evidence_invalid','Attach a separate external deployment receipt')
        stamp = self._timestamp(a['applied_at'])
        require(self._timestamp(s['production_observations'][proposal['failure_id']]['occurred_at']) < stamp
                and max(execution['finished_at'],s['dev_evaluations'][a['evaluation_id']]['at'])
                <= int(stamp * 1000) <= self.clock(),
                'invalid_input','Applied time must follow the incident and passing regression')
        require(observed(a['process_revision']) and a['process_revision']!=proposal['previous_revision'],
                'invalid_input','Use the revision actually installed by the operator')
        record = {k:v for k,v in a.items() if k not in {'basis','intent'}}
        record.update(id=proposal['id'],subject_id=policy['id'],created_seq=s['seq']+1,session_id=session['id'],
                      confirmed_by=actor['id'],execution_id=execution['id'],deployment_performed=False)
        self._factory_activity(s,actor,fx,n,policy,'rollout',proposal['id'],process_revision=a['process_revision'])
        return self._dev_save(s,fx,'process_rollouts',record)

    def cmd_get_process_change(self, s, actor, a, fx, n, con):
        proposal, policy, session = self._process_basis(s,actor,a)
        rollout = s.get('process_rollouts',{}).get(proposal['id'])
        when = self._timestamp(rollout['applied_at']) if rollout else None
        reasons = [] if policy['id']==proposal['policy_id'] else ['inspection_policy_changed']
        if rollout:
            state = s['dev_states'][rollout['state_id']]
            if self._tool_blocked(s,state):
                reasons.append('tool_inputs_changed')
            try:
                self._process_evidence(s,actor,proposal,state,rollout['evaluation_id'],con)
            except Fault as exc:
                if exc.code not in {'invalid_input','evidence_invalid','not_found'}:
                    raise
                reasons.append('regression_unavailable')
            try:
                self._dev_artifact(s,rollout['artifact_revision'])
            except Fault as exc:
                if exc.code not in {'invalid_input','evidence_invalid','not_found'}:
                    raise
                reasons.append('receipt_unavailable')
        return {'proposal':proposal, 'rollout':rollout, 'policy_current':policy['id']==proposal['policy_id'],
                'evidence_current':not reasons if rollout else None,'review_reasons':reasons,
                'before':summarize(con,proposal,proposal['previous_revision'],when,False),
                'after':summarize(con,proposal,rollout['process_revision'],when,True) if rollout else None}
