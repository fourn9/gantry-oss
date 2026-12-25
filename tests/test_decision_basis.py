"""Inventory rank is not a decision dependency. Scope and corrections matter at both fences."""
import unittest
import test_crew_memory_integrity as fx

from gantry.model import Fault


class PlanBasisTests(unittest.TestCase):
    setUp = fx.CrewMemoryIntegrityTests.setUp
    task = fx.CrewMemoryIntegrityTests.task
    teach = fx.CrewMemoryIntegrityTests.teach
    reflect = fx.CrewMemoryIntegrityTests.reflect
    finish = fx.CrewMemoryIntegrityTests.finish

    def prepare(self, limit=1):
        c = self.c
        worker = self.enterContext(c.worker('designer'))
        peer = self.enterContext(c.worker('control'))
        self.ref = c.claimed(worker,self.task())
        self.other = c.claimed(peer,c.task('control',title='Check clamp clearance',
                                          dependencies=['control.txt']),'control')
        self.packet = self.designer.call('prepare_bot_learning',{**self.ref,'limit':limit})

    def submit(self):
        return self.designer.call('submit_bot_learning_plan',
            {**self.ref,'plan_id':self.packet['id'],'output':self.c.plan_output(self.packet)})

    def test_disjoint_peer_note_matching_every_word_is_only_a_new_candidate(self):
        self.prepare()
        self.c.seed(self.other,'Clamp clearance during fixture alignment',name='control')
        result = self.submit()
        self.assertEqual(result['basis_check']['discovery_only'],1)
        self.assertEqual(result['output']['decisions'],[])
        self.c.seed(self.other,'Clamp clearance during fixture alignment',name='control')
        self.assertNotIn('replan_required',self.designer.call('refresh_bot_task',self.ref))
        self.assertTrue(self.c.owner.call('replay')['matched'])

    def test_prior_top_hit_survives_an_equal_rank_change(self):
        self.teach()
        self.prepare()
        c = self.c
        peer = c.clients['control']
        p = peer.call('prepare_bot_learning',self.other)
        peer.call('submit_bot_learning_plan',{**self.other,'plan_id':p['id'],'output':c.plan_output(p)})
        self.reflect('control',self.other,paths=['control.txt'],observation='Clamp clearance during fixture alignment')
        result = self.submit()
        self.assertEqual(result['basis_check']['discovery_only'],2)
        self.assertEqual(result['recall']['items'],self.packet['recall']['items'])

    def test_same_scope_cannot_hide_under_the_top_k_before_or_after_registration(self):
        self.teach()
        self.prepare()
        other = self.enterContext(self.c.worker('mechanical'))
        ref = self.c.claimed(other,self.task('mechanical'),'mechanical')
        new = self.c.seed(ref,'A new condition',name='mechanical')
        with self.assertRaises(Fault) as caught:
            self.submit()
        self.assertEqual(caught.exception.code,'stale_basis')
        self.assertIn(new['id'],caught.exception.details['memory_ids'])
        self.packet = self.designer.call('prepare_bot_learning', {**self.ref,'limit':1})
        self.assertIn(new['id'],[m['id'] for m in self.packet['recall']['items']])
        self.packet = self.designer.call('prepare_bot_learning', {**self.ref,'limit':1})
        self.assertIn(new['id'],[m['id'] for m in self.packet['recall']['items']])
        self.submit()
        late = self.c.seed(ref,'Updated condition',name='mechanical')
        stale = self.designer.call('refresh_bot_task',self.ref)['replan_required']
        self.assertIn(late['id'],stale['memory_ids'])
        self.c.fault('stale_basis',lambda:self.finish('designer',self.ref,'completed'))

    def test_unscoped_peer_update_needs_review(self):
        self.prepare()
        self.submit()
        worker = self.enterContext(self.c.worker('mechanical'))
        ref = self.c.claimed(worker,self.c.task('mechanical',dependencies=[]),'mechanical')
        mystery = self.c.seed(ref,'No captured input paths',name='mechanical')
        result = self.designer.call('refresh_bot_task',self.ref)
        self.assertIn(mystery['id'],result['replan_required']['memory_ids'])

    def test_declared_dependency_overrides_path_disjointness(self):
        from gantry.decision_basis import dependency_relation
        graph = [(['board.sch'],['supply.json']),(['supply.json'],['imu.txt'])]
        self.assertEqual(dependency_relation(['board.sch'], ['imu.txt'], graph), 'dependent')
        self.assertEqual(dependency_relation(['parts/'], ['parts/motor/a'], []), 'dependent')
        self.assertEqual(dependency_relation(['board.sch'], ['log.txt'], graph), 'disjoint')
        self.assertEqual(dependency_relation(['board.sch'], [], graph), 'unknown')

    def test_indirect_measurement_and_subject_relations_survive_registration(self):
        from gantry.decision_basis import measurement_links, dependency_relation
        row = dict(plan_path='plan.json',inputs={'control':'1'},
                   scope_evidence={'declared':dict(subject_path='assembly',
                        branches={'run':['tilt']}),'coverage':'attested_for_declared_branches'})
        links = measurement_links(dict(items=[row],partial=False))
        self.assertEqual(dependency_relation(['control'],['tilt'],links),'dependent')
        self.assertEqual(dependency_relation(['assembly'],['control'],links),'dependent')
        for info in (dict(items=[],partial=True),dict(items=[{}],partial=False)):
            self.assertEqual(dependency_relation(['control'],['tilt'],measurement_links(info)),'unknown')
