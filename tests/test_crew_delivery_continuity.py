"""A selected output survives an interrupted verifier and a concurrent alternative."""
import hashlib
from pathlib import Path
import unittest

from gantry.bot_worker import environment_manifest
from gantry.crew_handoff import handoff_index
from gantry.model import Fault
import test_crew_tool_evidence as fixtures

PLAN = {'plan_path':'physical-plan.json', 'check_ids':['load'], 'independent':True}


class TransferPreviewTests(unittest.TestCase):
    def test_manager_can_still_delegate_its_own_distinct_scope_of_verification(self):
        from gantry.bot_submission import check_assignment
        state = {'bot_tasks':{'parent':{'submission_checks':PLAN}}}
        for override in ({'plan_path':'other.json'}, {'check_ids':['separate']}, {'kind':'develop'}):
            task = {'bot_id':'manager','kind':'verify','parent_task_id':'parent','submission_checks':dict(PLAN)}
            if 'kind' in override:
                task.update(override)
            else:
                task['submission_checks'].update(override)
            check_assignment(state, {'can_assign':True}, task)

    def test_detailed_shift_notes_are_bounded_and_discoverable(self):
        full = {'id':'transfer','from_bot_id':'former','state_id':'checkpoint',
                'summary':'Notes'*2000, 'unfinished':['First', 'B'*5000]}
        item = handoff_index({'handoff':full, 'task':{'state_id':'v','handoff_from':'transfer'},
                              'development':{'state':{'id':'v'}}})['transfer']
        self.assertLess(len(str(item)), 3000)
        self.assertEqual(item['unfinished'], ['First'])
        self.assertEqual(item['omitted_unfinished'], 1)
        self.assertEqual(item['full_notes']['pointer'], '/handoff')
        self.assertTrue(item['summary_truncated'])
        self.assertEqual(len(full['summary']), 10000)


class DeliveryContinuityTests(unittest.TestCase):
    def setUp(self):
        c = self.c = fixtures.CrewToolEvidenceTests()
        c.setUp()
        self.addCleanup(c.tearDown)
        for role in ('lead','control','mechanical'):
            c.owner.call('bind_development_bot', {'session_id':c.sid, 'bot_id':role,
                'principal_id':role, 'version':1, 'write_scope':c.tool_scope,
                'can_assign':role=='lead', 'can_integrate':role=='lead', 'enabled':True})

    def get(self, task):
        return self.c.owner.call('get_bot_task', {'task_id':task})

    def claim(self, role, task, runtime):
        result = self.c.clients[role].call('claim_bot_task', {'task_id':task,
            'version':self.get(task)['task']['version'], 'runtime_fence':runtime.runtime['fence']})
        return {'task_id':task, 'fence':result['task']['fence']}

    def finish(self, ref, **updates):
        payload = self.c.answer(**updates)
        payload.pop('edits')
        return self.c.clients['lead'].call('finish_bot_task', {**ref,'report':payload})['task']

    def test_cannot_request_independent_delivery_from_a_non_manager(self):
        c = self.c
        with self.assertRaises(Fault) as rejected:
            c.task('control', kind='develop', write_scope=c.tool_scope, submission_checks=PLAN)
        self.assertEqual(rejected.exception.code, 'invalid_input')
        self.assertIn('can_assign', str(rejected.exception))

    def test_verifier_assignment_cannot_copy_the_managers_independence_requirement(self):
        c = self.c
        parent = c.task('lead',kind='integrate',write_scope=c.tool_scope,submission_checks=PLAN)['id']
        with c.worker('lead', lambda *_:None) as w:
            ref = self.claim('lead',parent,w)
            assignment = c.assignment('control', kind='verify', write_scope=['stress.json'])
            with self.assertRaises(Fault) as rejected:
                self.finish(ref,status='waiting',assignments=[{**assignment,'submission_checks':PLAN}])
            self.assertEqual(rejected.exception.code, 'invalid_input')
            self.assertIn('independent', str(rejected.exception))
            current = self.get(parent)['task']
            self.assertEqual((current['status'],current['children'],current['reports']), ('running',[],[]))
            self.assertEqual(current['submission_checks'], PLAN)
            saved = self.finish(ref,status='waiting',assignments=[{**assignment,
                'submission_checks':{**PLAN,'independent':False}}])
            child, = saved['children']
            self.assertFalse(self.get(child)['task']['submission_checks']['independent'])
            self.assertTrue(saved['submission_checks']['independent'])
        self.assertTrue(c.owner.call('replay')['matched'])

    def test_worker_can_correct_the_verifier_contract_before_dispatch(self):
        from gantry.bot_worker import environment_manifest
        c = self.c
        c.configs['lead']['agent_loop'] = True
        rt = c.owner.call('get_persistent_bot', {'bot_id':'lead'})['runtime']
        c.owner.call('configure_bot_runtime', {'bot_id':'lead','principal_id':'lead',
            'version':rt['version'],'enabled':True,'environment':environment_manifest(c.configs['lead'])})
        parent = c.task('lead',kind='integrate',write_scope=c.tool_scope,submission_checks=PLAN)
        seen = []
        def infer(ctx, *_):
            seen.append(ctx.get('last_result'))
            self.assertIn('direct verifier', ctx['action_guide']['finish'])
            job = c.assignment('control',kind='verify',write_scope=['stress.json'])
            if len(seen)==1:
                job['submission_checks'] = PLAN
            else:
                self.assertEqual(len(seen),2)
                self.assertEqual(seen[-1]['error'], 'invalid_input')
                self.assertIn('independent',seen[-1]['message'])
            return c.action('finish',c.answer(status='waiting',assignments=[job]))
        with c.worker('lead',infer) as w:
            w.tick()
        self.assertEqual(len(seen),2)
        result = self.get(parent['id'])['task']
        self.assertEqual(result['submission_checks'], PLAN)
        self.assertEqual(result['status'],'waiting')
        child, = result['children']
        self.assertNotIn('submission_checks',self.get(child)['task'])
        self.assertTrue(c.owner.call('replay')['matched'])

    def test_a_direct_verifier_must_supply_its_own_receipts_even_if_it_can_delegate(self):
        c = self.c
        c.owner.call('bind_development_bot', {'session_id':c.sid, 'bot_id':'mechanical',
            'principal_id':'mechanical', 'version':2, 'write_scope':c.tool_scope,
            'can_assign':True, 'can_integrate':False, 'enabled':True})
        parent = c.task('lead', kind='integrate', write_scope=c.tool_scope, submission_checks=PLAN)
        with c.worker('lead', lambda *_:None) as w:
            ref = self.claim('lead',parent['id'],w)
            with self.assertRaises(Fault) as rejected:
                self.finish(ref,status='waiting',assignments=[c.assignment('mechanical',kind='verify',
                    write_scope=['stress.json'], submission_checks=PLAN)])
            self.assertEqual(rejected.exception.code,'invalid_input')
            self.assertIn('direct',str(rejected.exception))
            self.assertEqual(self.get(parent['id'])['task']['children'],[])

    def test_changed_verification_plan_in_prerequisite_is_blocked_before_claim(self):
        c = self.c
        session = c.owner.call('development_state', {'session_id': c.sid})['session']
        c.owner.call('configure_development', {**c.policy, 'session_id':c.sid,'version':session['version'],
            'reason':'Revise this acceptance', 'write_scope':c.tool_scope+['physical-plan.json','control.txt']})
        c.owner.call('bind_development_bot', {'session_id':c.sid,'bot_id':'lead','principal_id':'lead',
            'version':2,'write_scope':c.tool_scope+['physical-plan.json'],
            'can_assign':True,'can_integrate':True,'enabled':True})
        source = c.task('lead', kind='develop',write_scope=['physical-plan.json'])
        check = c.task('control', kind='verify', write_scope=['stress.json'],
            after_tasks=[source['id']], submission_checks={**PLAN, 'independent':False})
        with c.worker('lead', lambda *_:None) as w:
            ref = self.claim('lead',source['id'],w)
            c.plan['checks'][0]['criteria'][0]['max']+=1
            c.clients['lead'].call('checkpoint_bot_task',{**ref,'snapshot':c.artifact({'mechanical.txt':'1','control.txt':'1'}),
                'summary':'New limit', 'rationale':'Separate acceptance', 'unfinished':[],
                'capture':{'scope':'fixture','missing':[]}})
            self.finish(ref)
        later = self.get(check['id'])['task']
        self.assertEqual((later['status'],later['attempt']), ('blocked',0))
        self.assertEqual(later['dependency_failure']['reason'],'acceptance_changed')
        self.assertTrue(c.owner.call('replay')['matched'])

    def test_replacement_verifier_restarts_on_selected_input_never_copies_a_partial_report(self):
        c = self.c
        c.configure_tool()
        tool = c.configs['designer']['local_tools']['stress']['argv']
        tool[2] = tool[2].replace('counter.write_text(str(runs))', 'pass')
        rt = c.owner.call('get_persistent_bot',{'bot_id':'designer'})['runtime']
        c.owner.call('configure_bot_runtime',{'bot_id':'designer','version':rt['version'],
            'principal_id':'designer','enabled':True,'environment':environment_manifest(c.configs['designer'])})
        parent = c.task('lead',kind='integrate',write_scope=c.tool_scope,submission_checks=PLAN)['id']
        manager = c.clients['lead']
        with c.worker('lead',lambda *_:None) as w:
            self.finish(self.claim('lead',parent,w), status='waiting', assignments=[
                c.assignment(role,kind='develop',candidate_id=label,write_scope=['mechanical.txt'])
                for role,label in [('mechanical','first'),('control','second')]])
            def edit(ctx,*_):
                return {'output':c.answer(edits=[{'path':'mechanical.txt','content':ctx['task']['candidate_id']}])}
            for role in ['mechanical','control']:
                with c.worker(role,edit) as participant:
                    self.assertEqual(participant.tick()[0]['task']['status'],'completed')
            a, b = self.get(parent)['candidate_changes']
            ref = self.claim('lead',parent,w)
            decision = manager.call('record_bot_decision',{**ref,'verdict':'select','targets':[a['task_id']],
                'rationale':'Choose first proposal','alternatives':['second'],'conditions':['Run load check'],
                'evidence':[a['change']['head']]})
            first = a['change']
            state = manager.call('integrate_bot_task',{**ref,'state_id':c.base['id'],
                'changes':[{'id':first['id'],'version':first['version']}],'summary':'Selected'})['state']
            with self.assertRaises(Fault) as conflict:
                self.finish(ref,status='waiting',assignments=[c.assignment('mechanical',kind='verify',
                    state_id=state['id'],write_scope=['stress.json'],dependencies=['mechanical.txt'])])
            self.assertEqual(conflict.exception.code, 'unauthorized')
            check = self.finish(ref,status='waiting',assignments=[c.assignment('control',kind='verify',
                state_id=state['id'],write_scope=['stress.json'],dependencies=['mechanical.txt'])])['children'][-1]
            with c.worker('control', lambda *_:None) as original:
                old = self.claim('control',check,original)
                # An incomplete old report exists. The other design advances independently.
                cp = c.clients['control'].call('checkpoint_bot_task',{**old,
                    'snapshot':c.artifact({'mechanical.txt':'first','control.txt':'1','stress.json':'incomplete'}),
                    'summary':'Interrupted', 'rationale':'No result', 'unfinished':['Run check'],
                    'capture':{'scope':'draft','missing':[]}})
                other = c.owner.call('checkpoint_change',{'change_id':b['change']['id'],'version':b['change']['version'],
                    'snapshot':c.artifact({'mechanical.txt':'later','control.txt':'1'}),'work_status':'working',
                    'summary':'Other branch','rationale':'Alternative','unfinished':[],'capture':{'scope':'test','missing':[]}})
                c.owner.call('share_change',{'change_id':other['change']['id'],'version':other['change']['version']})
                with self.assertRaises(Fault) as conflict:
                    c.owner.call('request_bot_handoff',{'task_id':check,'version':self.get(check)['task']['version'],
                        'to_bot_id':'mechanical','reason':'Requested reviewer authored the selected candidate'})
                self.assertEqual(conflict.exception.code, 'unauthorized')
                h = c.owner.call('request_bot_handoff',{'task_id':check,'version':self.get(check)['task']['version'],
                    'to_bot_id':'designer','reason':'Shift change'})
            ack = c.owner.call('acknowledge_bot_handoff',{'handoff_id':h['id'],'version':h['version'],
                'confirm_stopped':'Worker exited','summary':'Interrupted check','unfinished':['Run check']})
            seen = []
            def inspect(ctx,*_):
                seen.append(ctx)
                if ctx['round']==0:
                    self.assertEqual(Path(ctx['workspace'],'mechanical.txt').read_text(),'first')
                    self.assertFalse(Path(ctx['workspace'],'stress.json').exists())
                    return c.action('tool',{'name':'stress'})
                return c.action('finish',c.answer())
            with c.worker('designer',inspect) as recipient:
                successor = c.clients['designer'].call('accept_bot_handoff',{'handoff_id':h['id'],
                    'version':ack['version'],'runtime_fence':recipient.runtime['fence']})['successor_task_id']
                self.assertEqual(self.get(successor)['task']['state_id'],state['id'])
                self.assertEqual(recipient.tick()[0]['task']['status'],'completed')
            self.assertEqual(seen[0]['handoff']['transfer']['unfinished'],['Run check'])
            self.assertEqual(seen[0]['handoff']['transfer']['state_id'], cp['state']['id'])
            self.assertEqual(seen[0]['handoff']['transfer']['restart_state_id'],state['id'])
            resumed = self.claim('lead',parent,w)
            with self.assertRaises(Fault):
                self.finish(resumed, verification_task_id=check)
            result = self.finish(resumed, verification_task_id=successor)
        self.assertEqual(result['integration']['decision_id'], decision['id'])
        receipt = result['verified_submission']
        self.assertEqual(receipt['verification_task_ids'], [successor])
        self.assertEqual(receipt['hashes']['mechanical.txt'],hashlib.sha256(b'first').hexdigest())
        self.assertEqual(self.get(check)['task']['output_state'],cp['state']['id'])
        self.assertFalse(receipt['formal_adoption'])
        self.assertTrue(c.owner.call('replay')['matched'])

    def test_independent_reviewer_excludes_nested_authors_but_not_other_departments(self):
        # The designer's change is packaged by a manager before it reaches the lead.
        c = self.c
        c.owner.call('bind_development_bot', {'session_id':c.sid,'bot_id':'mechanical',
            'principal_id':'mechanical','version':2,'write_scope':c.tool_scope,'can_assign':True,
            'can_integrate':True,'enabled':True})
        top = c.task('lead', kind='integrate', write_scope=c.tool_scope, submission_checks=PLAN)['id']
        def submit(role, ref, **updates):
            report = c.answer(**updates)
            report.pop('edits')
            return c.clients[role].call('finish_bot_task', {**ref,'report':report})['task']
        def candidate(task):
            change = self.get(task)['task']['change_id']
            parent = self.get(task)['task']['parent_task_id']
            item = next(r['change'] for r in self.get(parent)['candidate_changes'] if r['change']['id']==change)
            return {'id':change,'version':item['version']}
        with c.worker('lead',lambda *_:None) as lead, c.worker('mechanical',lambda *_:None) as mgr:
            mid = submit('lead',self.claim('lead', top, lead),status='waiting',assignments=[
                c.assignment('mechanical',kind='integrate',write_scope=c.tool_scope)])['children'][0]
            leaf = submit('mechanical', self.claim('mechanical',mid,mgr),status='waiting',assignments=[
                c.assignment('designer',kind='develop',write_scope=['mechanical.txt'])])['children'][0]
            with c.worker('designer',lambda *_:{'output':c.answer(edits=[
                    {'path':'mechanical.txt','content':'nested design'}])}) as worker:
                self.assertEqual(worker.tick()[0]['task']['status'], 'completed')
            submit('mechanical',self.claim('mechanical',mid,mgr),integrate_changes=[candidate(leaf)])
            ref = self.claim('lead',top,lead)
            saved = c.clients['lead'].call('integrate_bot_task',{**ref,'state_id':c.base['id'],
                'changes':[candidate(mid)],'summary':'Integrate department result'})['state']
            def verify(role):
                return submit('lead',ref,status='waiting',assignments=[c.assignment(role,kind='verify',
                    state_id=saved['id'],write_scope=['stress.json'],dependencies=['mechanical.txt'])])
            with self.assertRaises(Fault) as conflict:
                verify('designer')
            self.assertEqual(conflict.exception.code,'unauthorized')
            self.assertEqual(verify('control')['status'], 'waiting')
            self.assertTrue(c.owner.call('replay')['matched'])
            # Another request can import this same shared change by ID, with
            # no parent/child or selection edges of its own.
            other = c.task('lead',kind='integrate',write_scope=c.tool_scope,submission_checks=PLAN)['id']
            ref = self.claim('lead',other,lead)
            saved = c.clients['lead'].call('integrate_bot_task',{**ref,'state_id':c.base['id'],
                'changes':[candidate(mid)],'summary':'Reuse shared work'})['state']
            with self.assertRaises(Fault) as conflict:
                verify('designer')
            self.assertEqual(conflict.exception.code,'unauthorized')
            self.assertTrue(c.owner.call('replay')['matched'])
