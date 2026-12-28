"""Inspection, execution and adoption are deliberately separate facts."""
import unittest

from gantry.model import Fault
import test_runner_measurements as fixtures


class InspectionDecisions(unittest.TestCase):
    source = fixtures.RunnerMeasurementTests

    def setUp(self):
        self.f = self.source()
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        self.f.prepare(scoped=True)

    def evaluate(self, e, **extra):
        return self.f.call('record_state_evaluation', dict(
            state_id=self.f.base['id'], execution_id=e['id'], scope='Width at bench', **extra))

    def contract(self, e):
        return next(x for x in self.f.detail()['contracts'] if x['id']==e['contract_id'])

    def view(self):
        return self.f.call('get_development_state', {'state_id':self.f.base['id']})

    def test_label_cannot_override_violation_or_release_dependent(self):
        e = self.f.record(verdict='pass', requested=True)
        self.assertEqual(e['status'], 'completed')
        self.assertEqual(e['engineering_verdict'], 'fail')
        self.assertEqual(e['inspection']['declared'], 'pass')
        self.assertIn('conflicting_verdict', e['inspection']['reasons'])
        self.assertFalse(self.contract(e)['submission']['condition_met'])
        self.assertEqual(self.evaluate(e)['verdict'], 'fail')
        self.assertEqual(self.view()['status']['verification'], 'fail')
        m = next(x for x in self.f.detail()['milestones'] if x['status']=='pending')
        dependent = self.f.contract()
        dependent['completion'].pop('verdict_file')
        c = self.f.call('mentor_propose', dict(session_id=e['session_id'], milestone_id=m['id'],
            input_state=e['input_state'], evidence=[e['input_state']],
            contract={**dependent,'dependencies':[e['contract_id']]}))
        self.assertFalse(self.f.start(c)['allowed'])
        self.assertTrue(self.f.call('replay')['matched'])

    def test_missing_capture_on_first_attempt_and_nonzero_do_not_pass(self):
        for receipt in (dict(omit_capture=True),dict(exit_code=1)):
            with self.subTest(receipt):
                e = self.f.record(verdict='pass',width=11,requested=True,**receipt)
                self.assertEqual(e['engineering_verdict'],'unknown')
                self.assertFalse(self.contract(e)['submission']['condition_met'])
                self.assertEqual(self.evaluate(e)['verdict'],'unknown')
                self.assertNotEqual(self.view()['status']['verification'],'pass')

    def test_violation_without_label_is_still_a_failure(self):
        e = self.f.record(requested=True)
        self.assertEqual(self.evaluate(e)['verdict'],'fail')

    def test_failed_observation_cannot_be_superseded_by_retry_or_new_contract(self):
        e = self.f.record(requested=True,verdict='fail')
        fail = self.evaluate(e)
        retry = self.f.record(retry=self.contract(e),verdict='pass',width=10)
        self.evaluate(retry)
        self.assertFalse(self.contract(retry)['submission']['condition_met'])
        with self.assertRaises(Fault):
            self.evaluate(retry,corrects=fail['id'],correction_reason='Overwrite')
        current = self.f.record(requested=True,verdict='pass',width=10)
        self.assertFalse(self.contract(current)['submission']['condition_met'])
        self.evaluate(current)
        self.assertEqual(self.view()['status']['verification'],'fail')
        self.assertNotEqual(self.view()['measurement_plan']['items'][0]['decision'],'reusable')

    def test_same_contract_named_correction_retains_original(self):
        e = self.f.record(requested=True,width=10)
        old = self.evaluate(e)
        retry = self.f.record(retry=self.contract(e),verdict='pass',width=10)
        self.evaluate(retry)
        self.assertEqual(self.view()['status']['verification'],'unknown')
        self.assertFalse(self.contract(retry)['submission']['condition_met'])
        new = self.evaluate(retry,corrects=old['id'],correction_reason='Label was missing, identical measurement')
        detail = self.view()
        self.assertTrue(self.contract(retry)['submission']['condition_met'])
        self.assertEqual(detail['status']['verification'],'pass')
        original = next(r for r in detail['evaluations'] if r['id']==old['id'])
        self.assertEqual((original['verdict'],original['corrected_by']),('unknown',new['id']))
        self.assertEqual(detail['status']['adoption'],'unadopted')
        self.assertTrue(self.f.call('replay')['matched'])

    def test_stale_or_unmatched_output_cannot_claim_an_obligation(self):
        from gantry import inspection
        c = self.f.contract()
        c['completion']['verdict_file']='other.json'
        with self.f.service.store.connect() as con, self.assertRaises(Fault):
            inspection.pin(self.f.service,self.f.service.store.state(con),self.f.base,c)

    def test_unbound_unknown_cannot_be_replaced(self):
        old = self.f.record(requested=True,verdict='pass',width=10,omit_capture=True)
        first = self.evaluate(old)
        retry = self.f.record(retry=self.contract(old),verdict='pass',width=10)
        with self.assertRaises(Fault):
            self.evaluate(retry,corrects=first['id'],correction_reason='No prior evidence')
        self.assertNotEqual(self.view()['status']['verification'],'pass')

    def test_missing_metric_does_not_hide_known_failure(self):
        from gantry.physical_evidence import evaluate
        check = self.f.check
        check['criteria'].append({'metric':'weight','unit':'g','min':10})
        report = {k:check[k] for k in ('conditions','environment','evaluator')}
        report.update(inputs={'input.txt':'a','probe.py':'b'},status='completed',limitations=[],
                      measurements={'width':{'value':16,'unit':'mm'}})
        self.assertEqual(evaluate(check,report,report['inputs'])['status'],'fail')
        self.assertEqual(evaluate(check,{**report,'conditions':{}},report['inputs'])['status'],'unknown')

    def test_other_required_checks_prevent_whole_state_pass(self):
        import json
        from gantry.model import canonical, digest
        plan = json.loads(self.f.files['plan.json'])
        plan['checks'][1].update(required=True,report='other.json')
        self.f.files['plan.json'] = canonical(plan)
        self.f.config['plan_sha256'] = digest(plan)
        self.f.snapshot = self.f.artifact(self.f.files)
        self.f.session = self.f.connect()
        self.f.base = self.f.initialize()
        e = self.f.record(requested=True,verdict='pass',width=10)
        self.assertEqual(self.evaluate(e)['verdict'],'pass')
        self.assertEqual(self.view()['status']['verification'],'unknown')

    def test_previous_unknown_followed_by_a_different_submission_cannot_disappear(self):
        import test_measurement_scope
        f = test_measurement_scope.ScopedFixture()
        f.setUp()
        self.addCleanup(f.tearDown)
        f.scoped()
        f.capture(requested=True,width=10)
        e = f.capture(width=10)
        latest = next(c for c in f.detail()['contracts'] if c['id']==e['contract_id'])
        row, = f.view(f.base)['items']
        self.assertEqual(row['decision'],'hold')
        self.assertIn('uncorrected_observation', row['reasons'])
        self.assertFalse(latest['submission']['condition_met'])
        self.assertEqual(f.view(f.change(**{'notes.txt':'unrelated'}))['items'][0]['decision'],'hold')

    def test_same_size_receipt_corruption_does_not_release_dependencies(self):
        e = self.f.record(requested=True,width=10,verdict='pass')
        self.assertEqual(self.evaluate(e)['verdict'],'pass')
        c = self.contract(e)
        m = next(x for x in self.f.detail()['milestones'] if x['status']=='pending')
        dependent = self.f.contract()
        dependent['completion'].pop('verdict_file')
        other = self.f.call('mentor_propose',dict(session_id=e['session_id'],milestone_id=m['id'],
            input_state=e['input_state'],evidence=[e['input_state']],
            contract={**dependent,'dependencies':[c['id']]}))
        logs = self.f.call('restore_artifact',dict(revision_id=e['logs_snapshot'],metadata_only=True))
        info = logs['manifest']['files']['receipt.json']
        blob = self.f.service.store.blobs/info['hash']
        original = blob.read_bytes()
        try:
            blob.write_bytes(b'0'*len(original))
            self.assertNotEqual(self.view()['status']['verification'],'pass')
            self.assertFalse(self.f.start(other)['allowed'])
            self.assertEqual(self.evaluate(e)['verdict'],'unknown')
        finally:
            blob.write_bytes(original)

    def test_same_length_legacy_input_damage_blocks_brief_evaluation_and_next_launch(self):
        e = self.f.record(requested=True, width=10, verdict='pass')
        self.assertEqual(self.evaluate(e)['verdict'], 'pass')
        c = self.contract(e)
        m = next(x for x in self.f.detail()['milestones'] if x['status']=='pending')
        dependent = self.f.contract()
        dependent['completion'].pop('verdict_file')
        other = self.f.call('mentor_propose', dict(session_id=e['session_id'], milestone_id=m['id'],
            input_state=e['input_state'], evidence=[e['input_state']],
            contract={**dependent, 'dependencies':[c['id']]}))
        source = self.f.call('restore_artifact', dict(revision_id=e['input_snapshot'], metadata_only=True))
        blob = self.f.service.store.blobs/source['manifest']['files']['input.txt']['hash']
        original = blob.read_bytes()
        try:
            blob.write_bytes(b'0'*len(original))
            with self.assertRaises(Fault) as full_view:
                self.view()
            self.assertEqual(full_view.exception.code, 'integrity_error')
            view = self.f.call('get_engineering_context',dict(state_id=e['input_state'],purpose='verify'))
            self.assertEqual(view['status']['verification'], 'unknown')
            self.assertIn('source_evidence_checksum_failed',view['measurements'][0]['reasons'])
            self.assertEqual(self.evaluate(e)['verdict'],'unknown')
            self.assertFalse(self.f.start(other)['allowed'])
        finally:
            blob.write_bytes(original)

    def test_another_success_cannot_vouch_for_a_damaged_evaluated_receipt(self):
        original = self.f.record(requested=True, width=10, verdict='pass')
        self.assertEqual(self.evaluate(original)['verdict'], 'pass')
        followup = self.f.record(requested=True, width=11, verdict='pass')
        self.assertEqual(followup['engineering_verdict'], 'pass')
        logs = self.f.call('restore_artifact', dict(revision_id=original['logs_snapshot'],metadata_only=True))
        blob = self.f.service.store.blobs/logs['manifest']['files']['measurement.json']['hash']
        raw = blob.read_bytes()
        try:
            blob.write_bytes(b'0'*len(raw))
            view = self.view()
            self.assertEqual(view['measurement_plan']['items'][0]['execution_id'], followup['id'])
            self.assertEqual(view['status']['verification'], 'unknown')
            self.assertEqual(view['evaluations'][0]['verdict'],'unknown')
        finally:
            blob.write_bytes(raw)
