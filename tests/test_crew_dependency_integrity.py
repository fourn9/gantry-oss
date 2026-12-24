"""Input selection, wait graph and independent branch stopping on a real ledger."""
from pathlib import Path
import unittest
import test_bot_development as fixtures


class DependencyTests(unittest.TestCase):
    def setUp(self):
        self.c = fixtures.BotDevelopmentTests()
        self.c.setUp()
        self.addCleanup(self.c.tearDown)

    def view(self, task):
        return self.c.owner.call('get_bot_task', {'task_id': task['id']})['task']

    def finish(self, task, worker, **kw):
        c = self.c
        client = c.clients[task['bot_id']]
        ref = {'task_id':task['id'], 'version':task['version'], 'runtime_fence':worker.runtime['fence']}
        current = client.call('claim_bot_task', ref)['task']
        return self.report(client, current, **kw)

    def report(self, client, current, **kw):
        answer = self.c.answer(**kw)
        answer.pop('edits')
        return client.call('finish_bot_task', {'task_id':current['id'], 'fence':current['fence'],
                                                'report':answer})['task']

    def cancel(self, task, **kw):
        return self.c.owner.call('cancel_bot_task', {'task_id':task['id'], 'version':task['version'],
                                  'reason':'Stop experiment', **kw})

    def test_verify_defaults_to_exact_output_but_regression_can_pin_original(self):
        c = self.c
        prior = c.task('designer')
        args = dict(kind='verify', write_scope=[], dependencies=['mechanical.txt'], after_tasks=[prior['id']])
        successor = c.task('control', **args)
        regression = c.task('control', **args, input_policy='order_only')
        reads = {}
        def observe(ctx, *_):
            reads[ctx['task']['id']] = Path(ctx['workspace'], 'mechanical.txt').read_text()
            return {'output':c.answer()}
        with c.worker('control', observe) as downstream:
            downstream.tick()
            self.assertFalse(reads)
            with c.worker('designer') as upstream:
                done = upstream.tick()[0]['task']
            downstream.tick()
        bound = self.view(successor)
        self.assertEqual(reads, {successor['id']:'2', regression['id']:'1'})
        self.assertEqual(bound['state_id'], done['output_state'])
        self.assertEqual(bound['assigned_state_id'], c.base['id'])
        self.assertNotEqual(bound['dependency_hashes'], successor['dependency_hashes'])
        self.assertEqual(bound['input_sources'][0]['version'], done['version'])
        self.assertTrue(c.owner.call('replay')['matched'])

    def test_follow_acknowledged_successor(self):
        c = self.c
        prior = c.task('designer')
        downstream = c.task('control', kind='verify', write_scope=[], after_tasks=[prior['id']])
        h = c.owner.call('request_bot_handoff', {'task_id':prior['id'],'version':1,
            'to_bot_id':'mechanical','reason':'Transfer design'})
        ack = c.clients['designer'].call('acknowledge_bot_handoff',{'handoff_id':h['id'],'version':h['version'],
            'confirm_stopped':'Stopped before claim','summary':'Take over', 'unfinished':['Edit']})
        with c.worker('mechanical', lambda *_:{'output':c.answer(edits=[{'path':'mechanical.txt','content':'new'}])}) as peer:
            accepted = c.clients['mechanical'].call('accept_bot_handoff', {'handoff_id':h['id'],
                'version':ack['version'], 'runtime_fence':peer.runtime['fence']})
            out = peer.tick()[0]['task']
        with c.worker('control', lambda *_:{'output':c.answer()}) as verifier:
            verifier.tick()
        bound = self.view(downstream)
        self.assertEqual(bound['state_id'], out['output_state'])
        self.assertEqual(bound['input_sources'][0]['task_id'], accepted['successor_task_id'])

    def test_incompatible_prerequisites_wake_manager_without_spending_verifier_attempt(self):
        c = self.c
        a, b = c.task('designer'), c.task('control')
        root = c.task()
        with c.worker('lead') as lead:
            parent = self.finish(root, lead, status='waiting', assignments=[c.assignment('mechanical',
                kind='verify', write_scope=[], after_tasks=[a['id'],b['id']])])
        for bot in ('designer','control'):
            with c.worker(bot) as w:
                w.tick()
        gate = self.view({'id':parent['children'][0]})
        self.assertEqual((gate['status'],gate['attempt']),('blocked',0))
        self.assertEqual(gate['dependency_failure']['reason'], 'multiple_outputs')
        self.assertEqual(self.view(root)['status'], 'pending')

    def test_failure_and_cancel_propagate_to_offline_dependents_once(self):
        c = self.c
        a = c.task('designer')
        b = c.task('control', after_tasks=[a['id']])
        d = c.task('mechanical', after_tasks=[b['id']])
        self.cancel(a)
        for item in [b,d]:
            self.assertEqual(self.view(item)['status'], 'blocked')
            self.assertEqual(self.view(item)['attempt'], 0)
        self.assertTrue(c.owner.call('replay')['matched'])

    def test_parent_and_transitive_wait_cycles_are_rejected_before_save(self):
        c = self.c
        root = c.task()
        chained = c.task('control', after_tasks=[root['id']])
        with c.worker('lead') as w:
            client = c.clients['lead']
            task = client.call('claim_bot_task', {'task_id':root['id'],'version':1,
                'runtime_fence':w.runtime['fence']})['task']
            for dep in [root, chained]:
                c.fault('invalid_input', lambda:self.report(client, task, status='waiting',
                    assignments=[c.assignment('designer', after_tasks=[dep['id']])]))
            self.assertFalse(self.view(root)['children'])

    def test_stop_scope_is_explicit_and_preserves_unrelated_peer(self):
        c = self.c
        independent = c.task('control')
        with c.worker('lead') as lead:
            root = self.finish(c.task(), lead, status='waiting', assignments=[c.assignment('mechanical')])
        with c.worker('mechanical') as manager:
            mid = self.finish(self.view({'id':root['children'][0]}), manager, status='waiting',
                              assignments=[c.assignment('designer')])
        leaf = self.view({'id':mid['children'][0]})
        scope = c.owner.call('get_bot_task',{'task_id':root['id']})['stop_scope']
        self.assertEqual(set(scope['descendants']), {mid['id'],leaf['id']})
        self.cancel(root, include_descendants=True)
        for t in [root,mid,leaf]: self.assertEqual(self.view(t)['status'], 'cancelled')
        self.assertEqual(self.view(independent)['status'], 'pending')
        self.assertTrue(c.owner.call('replay')['matched'])
