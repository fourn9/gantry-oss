"""Purpose-bound reads, current evidence, scope boundaries and transactional handoff."""
import unittest
from unittest.mock import patch

import test_measurement_scope as fixtures
from gantry.model import canonical, Fault


class BriefFixture(fixtures.ScopedFixture):
    def read(self, target=None, purpose='handoff', **kw):
        return self.call('get_engineering_context', dict(state_id=(target or self.base)['id'],purpose=purpose,**kw))

    def make_change(self, **files):
        return self.checkpoint(self.begin(self.base,list(self.files)), files={**self.files,**files})


class EngineeringBriefTests(BriefFixture):
    def test_worker_handoff_uses_same_decisions_and_exact_source_pointer(self):
        from gantry.crew_handoff import handoff_index
        self.scoped()
        self.capture()
        target = self.change(**{'pose.txt':'south'})
        detail = self.call('get_development_state', {'state_id':target['id']})
        info = handoff_index({'task':{'state_id':self.base['id']}, 'development':detail})
        view = self.read(target)
        self.assertEqual(info['measurements']['items'], view['measurements'])
        self.assertEqual(info['measurements']['pointer'],'/development/measurement_plan/items')
        self.assertEqual(info['measurement_outcome'],view['measurement_outcome'])
        self.assertFalse(info['formal_adoption'])

    def test_wrong_target_wrong_purpose_and_incomplete_view_cannot_fence_submission(self):
        self.scoped()
        self.capture()
        draft = self.make_change(**{'pose.txt':'west'})
        args = dict(change_id=draft['change']['id'],version=draft['change']['version'])
        for basis in (self.read()['engineering_basis'],self.read(draft['state'],'plan')['engineering_basis']):
            with self.assertRaises(Fault) as err:
                self.call('share_change',{**args,'engineering_basis':basis})
            self.assertEqual(err.exception.code,'stale_basis')

    def test_plan_includes_versions_changes_missing_branch_and_source(self):
        self.scoped()
        self.trace['branches'].pop('load')
        e = self.capture()
        target = self.change(**{'pose.txt':'east'})
        plan = self.read(target,'plan')
        self.assertEqual(plan['target']['state_id'],target['id'])
        self.assertEqual(plan['target']['baseline_state_id'],self.base['id'])
        self.assertEqual(plan['changes'][0]['path'],'pose.txt')
        self.assertEqual(plan['measurement_outcome'],'hold')
        row, = plan['measurements']
        self.assertEqual(row['decision'],'hold')
        self.assertEqual(row['source_state_id'], self.base['id'])
        self.assertIn('branch_coverage_incomplete', row['reasons'])
        self.assertEqual(row['evidence']['snapshot'], e['output_snapshot'])
        self.assertEqual(row['evidence']['path'],'result.json')
        self.assertEqual(row['missing_branches'], ['load'])
        self.assertEqual(row['declared_branches'],['load','static'])
        self.assertEqual(row['observed_branches'],['static'])
        self.assertEqual(row['approved_recipe'],'test')
        self.assertTrue(any(x['owner']=='measurement_owner' and x['check_id']=='width' for x in plan['wait_for']))
        self.assertNotIn('manifest',plan)
        self.assertFalse(plan['formal_adoption'])

    def test_known_reusable_failure_does_not_make_a_ready_package(self):
        self.scoped()
        self.capture()
        r = self.read(purpose='verify')
        self.assertEqual(r['measurements'][0]['decision'],'reusable')
        self.assertEqual(r['measurements'][0]['status'],'fail')
        self.assertEqual(r['measurement_outcome'],'failed_check')
        self.assertEqual(r['status']['verification'],'unverified')
        self.assertFalse(r['formal_adoption'])
        self.assertIn('scope',r['measurements'][0])
        self.assertNotIn('scope',self.read()['measurements'][0])

    def test_positive_match_includes_basis_in_handoff_and_excludes_changed_dependencies(self):
        self.scoped()
        self.capture()
        row, = self.read()['measurements']
        self.assertEqual(row['input_paths'],['input.txt','probe.py'])
        self.assertIn('pose.txt',row['prerequisites'])
        self.assertIn('assembly',row['confirmed_unchanged'])
        self.assertIn('branch_inputs',row['confirmed_unchanged'])
        moved = self.change(**{'pose.txt':'south'})
        row, = self.read(moved)['measurements']
        self.assertNotIn('branch_inputs',row['confirmed_unchanged'])
        self.assertIn('assembly',row['confirmed_unchanged'])
        self.trace['branches'].pop('load')
        self.capture()
        row, = self.read()['measurements']
        self.assertFalse(row['confirmed_unchanged'])

    def test_missing_legacy_and_failed_execution(self):
        self.prepare()
        self.assertEqual(self.read()['measurement_outcome'],'hold')
        self.record()
        self.assertEqual(self.read()['measurements'][0]['decision'],'hold')
        self.record(exit_code=1)
        self.assertEqual(self.read()['measurement_outcome'],'execution_failed')
        self.assertIn('recover_execution',[x['action'] for x in self.read()['wait_for']])

    def test_change_handoff_rechecks_late_evidence_and_keeps_draft_unapproved(self):
        self.scoped()
        self.capture()
        change = self.make_change(**{'notes.txt':'rev 2'})
        state, c = change['state'], change['change']
        before = self.read(state)
        args = dict(change_id=c['id'],version=c['version'],engineering_basis=before['engineering_basis'])
        self.capture()
        with self.assertRaises(Fault) as err:
            self.call('share_change',args)
        self.assertEqual(err.exception.code,'stale_basis')
        now = self.read(state)
        self.assertNotEqual(now['engineering_basis'], before['engineering_basis'])
        receipt = self.call('share_change',{**args, 'engineering_basis':now['engineering_basis']})
        self.assertEqual(receipt['share']['engineering_basis'], now['engineering_basis'])
        shared = self.read(state)
        self.assertEqual(shared['status']['sharing'],'shared')
        self.assertEqual(shared['handoff']['status'],'shared')
        self.assertFalse(shared['formal_adoption'])
        self.assertTrue(self.call('replay')['matched'])

    def test_decision_basis_does_not_expire_for_an_unrelated_note(self):
        self.scoped()
        self.capture()
        token = self.read()['engineering_basis']
        self.artifact({'other.txt':'another unit'})
        self.assertEqual(token,self.read()['engineering_basis'])

    def test_no_change_to_legacy_shape_and_no_positive_conclusion_after_truncation(self):
        self.scoped()
        self.capture()
        self.assertIn('measurement_plan',self.call('get_engineering_context',{'state_id':self.base['id']}))
        with patch('gantry.engineering_brief.ROW_LIMIT',0):
            r = self.read()
        self.assertTrue(r['partial'])
        self.assertEqual(r['measurement_outcome'],'hold')
        self.assertIn('measurements',r['omitted'])
        self.assertIsNone(r['engineering_basis'])
        self.assertLess(len(canonical(r).encode()),98304)
