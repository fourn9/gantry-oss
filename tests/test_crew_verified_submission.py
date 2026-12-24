"""A project can request checked delivery without changing ordinary sharing."""
import hashlib
import unittest

from gantry.model import Fault
import test_crew_tool_evidence as fixtures


GATE = {'plan_path':'physical-plan.json', 'check_ids':['load']}


class CheckedDelivery(unittest.TestCase):
    def setUp(self):
        self.c = fixtures.CrewToolEvidenceTests()
        self.c.setUp()
        self.addCleanup(self.c.tearDown)

    def exercise(self, mode, edit=False):
        c = self.c
        c.configure_tool(mode)
        task = c.task('designer', write_scope=c.tool_scope, submission_checks=GATE)
        replies = []
        def infer(ctx, *_):
            replies.append(ctx['last_result'])
            if len(replies) == 1:
                return c.action('tool', {'name':'stress'})
            if edit and len(replies) == 2:
                return c.action('edit', {'path':'mechanical.txt','content':'2',
                    'expected_hash':hashlib.sha256(b'1').hexdigest()})
            if len(replies) <= (3 if edit else 2):
                return c.action('finish', c.answer())
            self.assertEqual(len(replies), 4 if edit else 3)
            self.assertEqual(ctx['last_result']['error'], 'evidence_required')
            return c.action('finish', c.answer(status='blocked'))
        with c.worker('designer',infer) as worker:
            result = worker.tick()
        view = c.owner.call('get_bot_task', {'task_id':task['id']})
        self.assertEqual(result[0]['task']['status'], view['task']['status'], result)
        self.assertTrue(c.owner.call('replay')['matched'])
        self.assertEqual(len([a for a in view['actions'] if a['kind']=='tool']), 1)
        return view

    def test_verified_delivery_is_exact_and_unadopted(self):
        full = self.exercise('valid')
        task = full['task']
        self.assertEqual(task['status'], 'completed')
        receipt = task['verified_submission']
        self.assertEqual(receipt['state_id'], task['output_state'])
        self.assertEqual(receipt['verification_task_ids'], [task['id']])
        self.assertIn('load', receipt['checks'])
        self.assertFalse(receipt['formal_adoption'])

    def test_missing_or_invalid_report_blocks_completion_and_keeps_work(self):
        for mode in ('missing', 'inputs', 'failed'):
            with self.subTest(mode=mode):
                full = self.exercise(mode)
                self.assertEqual(full['task']['status'], 'blocked')
                self.assertNotIn('verified_submission', full['task'])
                self.assertTrue(full['task']['reports'])

    def test_edit_after_measurement_cannot_inherit_the_pass(self):
        full = self.exercise('valid', edit=True)
        self.assertEqual(full['task']['status'], 'blocked')
        self.assertNotIn('verified_submission', full['task'])

    def test_repeat_publish_cannot_erase_the_tool_receipt_or_upgrade_a_failure(self):
        c = self.c
        c.configure_tool('valid', second_mode='unchanged')
        for fail in (False, True):
            with self.subTest(repeat_without_fresh_report=fail):
                task = c.task('designer',write_scope=c.tool_scope,submission_checks=GATE)
                seen = []
                def infer(ctx,*_):
                    seen.append(ctx['last_result'])
                    if len(seen)==1:
                        return c.action('tool', {'name':'stress'})
                    if fail and len(seen)==2:
                        return c.action('tool', {'name':'repeat'})
                    if len(seen)==2+int(fail):
                        return c.action('publish_physical', {'plan_path':'physical-plan.json'})
                    if len(seen)==3+int(fail):
                        return c.action('finish', c.answer())
                    return c.action('finish', c.answer(status='blocked'))
                with c.worker('designer',infer) as worker:
                    result = worker.tick()[0]
                self.assertEqual(result['task']['status'], 'blocked' if fail else 'completed')
                self.assertEqual(seen[2+int(fail)]['already_published'], True)
                pinned = seen[1+int(fail)]['evidence_publication']
                self.assertEqual(result['task']['output_state'],pinned['state_id'])
                self.assertEqual(seen[2+int(fail)]['evidence_publication'], pinned)
                self.assertEqual('verified_submission' in result['task'], not fail)
                view = c.owner.call('get_bot_task', {'task_id':task['id']})
                self.assertEqual(sum(a['kind']=='tool' for a in view['actions']), 1+int(fail))
                self.assertTrue(c.owner.call('replay')['matched'])

    def test_read_own_receipts_at_a_stable_version_even_after_recording_the_read(self):
        c = self.c
        c.configure_tool()
        task = c.task('designer',write_scope=c.tool_scope)
        req = {'kind':'actions','limit':10, 'task_id':task['id']}
        seen = []
        def infer(ctx,*_):
            seen.append(ctx['last_result'])
            if len(seen)==1: return c.action('read', {'path':'mechanical.txt'})
            if len(seen)==2: return c.action('records', req)
            if len(seen)==3:
                return c.action('records', {**req, 'page_hash':seen[2]['page_hash'], 'pointer':'/items/0/id'})
            if len(seen)==4:
                return c.action('records', {**req, 'page_hash':'stale', 'pointer':'/items/0/id'})
            return c.action('finish', c.answer())
        with c.worker('designer',infer) as worker:
            result = worker.tick()[0]
        self.assertEqual(result.get('task',{}).get('status'),'completed',result)
        self.assertEqual(seen[3]['value'],seen[2]['items'][0]['id'])
        self.assertEqual(seen[4]['error'],'stale_basis')
        self.assertTrue(c.owner.call('replay')['matched'])

    def test_guard_is_validated_when_delegated(self):
        with self.assertRaises(Fault) as caught:
            self.c.task('designer', submission_checks={**GATE,'check_ids':['unknown']})
        self.assertEqual(caught.exception.code, 'invalid_input')

    def test_separate_verifier_publishes_exact_output_and_manager_only_returns_reports(self):
        self._delegated()

    def test_fresh_review_and_final_submission_reject_a_verifier_of_an_older_candidate(self):
        self._delegated(revise=True)

    def _delegated(self, revise=False):
        from gantry.bot_worker import environment_manifest
        c = self.c
        c.configure_tool()
        params = c.configs['designer']['local_tools']['stress']['argv']
        params[2] = params[2].replace('counter.write_text(str(runs))', 'pass')
        runtime = c.owner.call('get_persistent_bot', {'bot_id': 'designer'})['runtime']
        c.owner.call('configure_bot_runtime', {'bot_id':'designer','version':runtime['version'],
            'principal_id':'designer','enabled':True,'environment':environment_manifest(c.configs['designer'])})
        c.owner.call('bind_development_bot', {'session_id': c.sid, 'bot_id': 'mechanical',
            'principal_id': 'mechanical', 'version': 1, 'write_scope': c.tool_scope,
            'can_assign': True, 'can_integrate': False, 'enabled': True})
        task = c.task('mechanical', write_scope=c.tool_scope, submission_checks={**GATE,'independent':True})
        cid = c.clients['mechanical']
        def claim(w):
            job = c.owner.call('get_bot_task', {'task_id':task['id']})['task']
            running = cid.call('claim_bot_task', {'task_id':task['id'],'version':job['version'],
                'runtime_fence':w.runtime['fence']})['task']
            return dict(task_id=task['id'],fence=running['fence'])
        def report(ref, **fields):
            payload = c.answer(**fields)
            payload.pop('edits')
            return cid.call('finish_bot_task',{**ref,'report':payload})['task']
        with c.worker('mechanical', lambda *_: None) as w:
            ref = claim(w)
            with self.assertRaises(Fault) as missing:
                report(ref)
            self.assertEqual(missing.exception.code, 'evidence_required')
            result = report(ref,status='waiting',assignments=[c.assignment('designer',kind='verify',
                write_scope=['stress.json'],dependencies=['mechanical.txt'])])
            child_id, = result['children']
        def run(ctx, *_):
            if ctx['round'] == 0:
                return c.action('tool', {'name':'stress'})
            return c.action('finish', c.answer())
        with c.worker('designer', run) as worker:
            self.assertEqual(worker.tick()[0]['task']['status'],'completed')
        with c.worker('mechanical', lambda *_: None) as w:
            ref = claim(w)
            review = cid.call('refresh_bot_task',ref)['submission_review']
            record, = review['returns']
            self.assertEqual(record['verification_task_id'], child_id)
            self.assertTrue(record['evidence_matches'])
            self.assertEqual(record['checks'][0]['comparisons'][0]['observation'], {'value':40,'unit':'MPa'})
            self.assertNotIn('verified_submission', c.owner.call('get_bot_task',{'task_id':task['id']})['task'])
            if revise:
                cid.call('checkpoint_bot_task',{**ref,'snapshot':c.artifact({'mechanical.txt':'revised','control.txt':'1'}),
                    'summary':'Changed candidate','rationale':'Evaluate the new variant','unfinished':['Verify again'],
                    'capture':{'scope':'fixture','missing':[]}})
                amended = cid.call('refresh_bot_task',ref)['submission_review']
                self.assertFalse(amended['returns'][0]['evidence_matches'])
                with self.assertRaises(Fault) as stale:
                    report(ref,verification_task_id=child_id)
                self.assertEqual(stale.exception.code, 'evidence_required')
                self.assertEqual(report(ref, status='blocked')['status'], 'blocked')
                self.assertTrue(c.owner.call('replay')['matched'])
                return
            with self.assertRaises(Fault) as wrong:
                report(ref,verification_task_id=task['id'])
            self.assertEqual(wrong.exception.code,'evidence_required')
            result = report(ref,verification_task_id=child_id)
        output = c.owner.call('get_bot_task', {'task_id':task['id']})
        check = c.owner.call('get_bot_task', {'task_id':child_id})
        self.assertEqual(result['verified_submission']['verification_state_id'], check['task']['output_state'])
        self.assertEqual(result['verified_submission']['state_id'], result['output_state'])
        self.assertEqual(check['development']['state']['snapshot'], output['development']['state']['snapshot'])
        self.assertEqual(output['development']['engineering']['checks'][0]['effective_status'], 'pass')
        self.assertEqual(output['development']['state']['work_status'], 'completed')
        self.assertEqual(output['own_change']['status'], 'completed')
        self.assertTrue(c.owner.call('replay')['matched'])
