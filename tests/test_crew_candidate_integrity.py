"""A decision names real task outputs. Provisional comparison never publishes them."""
import unittest

import test_bot_development as fixtures


class SelectionTests(unittest.TestCase):
    def setUp(self):
        c = self.c = fixtures.BotDevelopmentTests()
        c.setUp()
        self.addCleanup(c.tearDown)
        self.client = c.clients['lead']
        self.parent = c.task(kind='integrate')
        with c.worker('lead') as lead:
            self.claim(lead, self.parent)
            result = self.finish(status='waiting', assignments=[
                c.assignment('designer', candidate_id=k) for k in ('A', 'B')])
        def edit(ctx, *_):
            return {'output': c.answer(edits=[{'path':'mechanical.txt','content':ctx['task']['candidate_id']}])}
        with c.worker('designer', edit) as w:
            w.tick()
        view = c.owner.call('get_bot_task', {'task_id':self.parent['id']})
        self.choices = {v['candidate_id']:v for v in view['candidate_changes']}
        lead = self.enterContext(c.worker('lead'))
        self.claim(lead, view['task'])
        self.first = self.select('A')

    def claim(self, worker, task):
        claim = self.client.call('claim_bot_task', {'task_id':task['id'],'version':task['version'],
            'runtime_fence':worker.runtime['fence']})
        self.ref = {'task_id':task['id'], 'fence':claim['task']['fence']}

    def finish(self, **kw):
        report = self.c.answer(**kw)
        report.pop('edits')
        return self.client.call('finish_bot_task',{**self.ref, 'report':report})['task']

    def select(self, letter):
        item = self.choices[letter]
        return self.client.call('record_bot_decision',{**self.ref, 'verdict':'select',
            'targets':[item['task_id']], 'rationale':'Prefer '+letter, 'evidence':[item['change']['head']],
            'alternatives':['A or B'], 'conditions':['Check fit']})

    def refs(self, letter):
        ch = self.choices[letter]['change']
        return [dict(id=ch['id'], version=ch['version'])]

    def integrate(self, letter, **extra):
        return self.client.call('integrate_bot_task', {**self.ref,'state_id':self.c.base['id'],
            'changes':self.refs(letter),'summary':'Combine', **extra})

    def test_other_output_rejected_at_both_boundaries_then_reselected(self):
        self.c.fault('conflict',lambda:self.integrate('B'))
        self.c.fault('conflict',lambda:self.finish(integrate_changes=self.refs('B')))
        second = self.select('B')
        self.assertEqual(second['supersedes'], self.first['id'])
        result = self.finish(integrate_changes=self.refs('B'))
        receipt = result['integration']
        self.assertEqual(receipt['decision_id'],second['id'])
        self.assertEqual(receipt['state_id'], result['output_state'])
        self.assertEqual(receipt['changes'][0]['state_id'],self.choices['B']['change']['head'])
        self.assertTrue(self.c.owner.call('replay')['matched'])

    def test_rejected_selection_cannot_be_followed_by_empty_delivery(self):
        self.c.fault('conflict', lambda: self.integrate('B'))
        self.c.fault('conflict', lambda: self.finish())
        self.integrate('A')
        self.assertEqual(self.finish()['status'], 'completed')

    def test_comparison_preserves_task_and_exact_versions(self):
        preview = self.integrate('B',preview=True)
        self.assertFalse(preview['integrated'])
        self.assertTrue(preview['comparison_only'])
        self.assertNotIn('output_state',self.client.call('get_bot_task',{'task_id':self.parent['id']})['task'])
        applied = self.integrate('A')
        self.c.fault('conflict',lambda:self.select('B'))
        self.assertEqual(self.finish()['integration']['state_id'], applied['state']['id'])

    def test_new_version_of_same_change_requires_a_fresh_decision(self):
        change = self.choices['A']['change']
        newer = self.c.owner.call('share_change',{'change_id':change['id'],'version':change['version']})
        change.update(newer['change'])
        self.c.fault('conflict',lambda:self.integrate('A'))
        self.select('A')
        self.assertTrue(self.integrate('A')['integrated'])

    def test_preserve_unverified_change_but_do_not_silently_replace_selected_design(self):
        self.integrate('A')
        self.client.call('checkpoint_bot_task',{**self.ref,'snapshot':self.c.artifact({
            'mechanical.txt':'B','control.txt':'1'}),'summary':'Different mechanical output',
            'rationale':'Control case','unfinished':[],'capture':{'scope':'fixture','missing':[]}})
        self.c.fault('conflict',lambda:self.finish())
        self.assertEqual(self.finish(status='blocked')['status'],'blocked')

    def test_post_integration_evidence_does_not_drop_the_design_from_shared_diff(self):
        merged = self.integrate('A')
        self.client.call('checkpoint_bot_task',{**self.ref,'snapshot':self.c.artifact({
            'mechanical.txt':'A','control.txt':'evidence'}),'summary':'Check notes',
            'rationale':'Follow-up','unfinished':[],'capture':{'scope':'fixture','missing':[]}})
        done = self.finish()
        view = self.c.owner.call('get_bot_task', {'task_id':done['id']})
        self.assertEqual(view['own_change']['base_state'], self.c.base['id'])
        self.assertEqual(done['integration']['state_id'],merged['state']['id'])
        self.assertEqual(view['own_change']['head'],done['output_state'])
        self.assertTrue(self.c.owner.call('replay')['matched'])
