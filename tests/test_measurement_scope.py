"""A measurement may be sound evidence of failure, or of only a subset of a procedure."""
import json
import unittest
from unittest.mock import patch

import test_runner_measurements as base
from gantry.model import canonical, digest
from gantry import measurement_evidence


class ScopedFixture(unittest.TestCase):
    for method in ('setUp', 'tearDown', 'call', 'artifact', 'policy', 'connect', 'detail', 'contract',
                   'initialize', 'start', 'finish', 'begin', 'checkpoint', 'prepare', 'select', 'record',
                   'view', 'change', 'revise_plan', 'requirement'):
        locals()[method] = getattr(base.RunnerMeasurementTests, method)

    def scoped(self, edit=None):
        self.prepare(scoped=True)
        self.fixture = dict(version=1, unit='u3', assembly='fit1', configuration='bench3',
                            exceptions=[], counterevidence=[])
        self.files.update({'fixture.json':canonical(self.fixture), 'pose.txt':'north'})
        self.scope = dict(version=1, subject_path='fixture.json', requirement_revision='dim-v1',
            procedure_revision='probe-v1', criterion_revision='limit-v1',
            branches={'static':[], 'load':['pose.txt']})
        self.check['evidence_scope'] = self.scope
        plan = json.loads(self.files['plan.json'])
        plan['checks'] = [self.check]
        if edit: edit(plan)
        self.plan_hash = digest(plan)
        self.files['plan.json'] = canonical(plan)
        self.config['plan_sha256'] = self.plan_hash
        self.snapshot = self.artifact(self.files)
        self.session = self.connect()
        self.base = self.initialize()
        self.trace = dict(version=1, observer='gauge-v1', subject_sha256=digest(self.fixture),
            branches={'static':{'trace_id':'sample1','dependencies':{}},
                      'load':{'trace_id':'sample2','dependencies':{'pose.txt':base.sha('north')}}},
            exceptions=[], counterevidence=[])

    def capture(self, *, missing=False, **kwargs):
        return self.record({'check_plan_sha256':self.plan_hash},
                           scope_observation=None if missing else self.trace, **kwargs)


class MeasurementScopeTests(ScopedFixture):
    def test_submission_uses_the_same_attestation_even_when_numbers_pass(self):
        from gantry.measurement_scope import submission_pins
        from gantry.model import Fault
        self.scoped()
        with self.service.store.connect() as con:
            s = self.service.store.state(con)
            manifest = self.service._manifest(s, self.base['snapshot'])
            report = {'scope_observation':self.trace}
            self.assertEqual(submission_pins(self.service,self.check,report,manifest),
                             {'pose.txt':base.sha('north'),'fixture.json':digest(self.fixture)})
            self.trace['branches'].pop('load')
            with self.assertRaises(Fault) as caught:
                submission_pins(self.service,self.check,report,manifest)
            self.assertEqual(caught.exception.code,'evidence_required')

    def test_unverified_new_conditions_cannot_be_treated_as_a_runnable_check(self):
        self.scoped()
        self.capture()
        target = self.revise_plan(lambda p:p['checks'][0]['conditions'].update(frame='unknown'))
        item, = self.view(target)['items']
        self.assertEqual(item['decision'],'hold')

    def test_binding_is_durable_and_reuse_is_not_pass_or_adoption(self):
        self.scoped()
        execution = self.capture()
        target = self.change(**{'notes.txt':'unrelated'})
        item, = self.view(target)['items']
        self.assertEqual((item['decision'], item['status']), ('reusable', 'fail'))
        proof = item['scope_evidence']
        self.assertEqual(proof['subject'], self.fixture)
        self.assertEqual(proof['declared'], self.scope)
        self.assertEqual(proof['observed'], self.trace)
        self.assertEqual(proof['criteria_sha256'], digest(self.check['criteria']))
        self.assertEqual(proof['coverage'], 'attested_for_declared_branches')
        self.assertEqual(item['execution_id'], execution['id'])
        self.assertEqual(item['source_state_id'], self.base['id'])
        self.assertTrue(self.call('replay')['matched'])

    def test_physical_refit_and_indirect_dependency_change_only(self):
        self.scoped()
        self.capture()
        for files, reason in [
            ({'fixture.json':canonical({**self.fixture,'assembly':'fit2'})}, 'physical_state_changed'),
            ({'pose.txt':'east'}, 'observed_dependency_changed')]:
            with self.subTest(reason=reason):
                row, = self.view(self.change(**files))['items']
                self.assertEqual((row['decision'],row['applicability']), ('rerun','rerun'))
                self.assertIn(reason, row['reasons'])
                self.assertEqual(row['changes'][0]['path'], next(iter(files)))

    def test_scope_gaps_override_known_changes(self):
        self.scoped()
        self.capture()
        for subject, reason in [
            (dict(self.fixture, assembly='unknown'), 'physical_state_unknown'),
            (dict(self.fixture, exceptions=['unresolved']), 'scope_exception'),
            (dict(self.fixture, counterevidence=['withdrawn']), 'scope_counterevidence'),
            ({'not':'a fixture'}, 'physical_state_unknown')]:
            with self.subTest(reason=reason):
                row, = self.view(self.change(**{'fixture.json':canonical(subject),'pose.txt':'east'}))['items']
                self.assertEqual(row['decision'],'hold')
                self.assertIn(reason,row['reasons'])
                self.assertNotEqual(row['applicability'],'reusable')

    def test_missing_unmatched_partial_and_contradicted_observations(self):
        for action, reason in [
            (lambda t:t['branches'].pop('load'), 'branch_coverage_incomplete'),
            (lambda t:t['branches']['load'].update(dependencies={}), 'dependency_coverage_incomplete'),
            (lambda t:t['branches']['load'].update(dependencies={'unverified.path':'f'*64}), 'dependency_coverage_incomplete'),
            (lambda t:t.update(subject_sha256='a'*64), 'physical_state_mismatch'),
            (lambda t:t['branches']['load'].update(dependencies={'pose.txt':'b'*64}), 'dependency_observation_mismatch'),
            (lambda t:t.update(counterevidence=['event1']), 'scope_counterevidence'),
            (lambda t:t.update(exceptions=['skip']), 'scope_exception'),
            (None,'scope_observation_missing')]:
            with self.subTest(reason=reason):
                self.scoped()
                if action: action(self.trace)
                self.capture(missing=not action)
                row, = self.view(self.base)['items']
                self.assertEqual(row['decision'],'hold')
                self.assertIn(reason, row['reasons'])
                self.assertNotEqual(row['applicability'],'reusable')

    def test_legacy_binary_view_retained_and_strict_decision_holds(self):
        self.prepare()
        self.record()
        item, = self.view(self.base)['items']
        self.assertEqual(item['applicability'],'reusable')
        self.assertEqual(item['decision'],'hold')
        self.assertIn('scope_not_recorded', item['decision_reasons'])

    def test_history_limits_hold_even_for_the_direct_strict_read(self):
        self.scoped()
        self.capture()
        self.capture()
        with patch.object(measurement_evidence,'MAX_ROWS',1):
            plan = self.view(self.base)
        self.assertTrue(plan['partial'])
        self.assertEqual(plan['items'][0]['decision'],'hold')

    def test_known_new_criterion_requires_rerun_unknown_scope_holds(self):
        self.scoped()
        self.capture()
        changed = self.revise_plan(lambda p: p['checks'][0]['criteria'][0].update(max=20))
        row, = self.view(changed)['items']
        self.assertEqual(row['decision'],'rerun')
        self.assertIn('criterion_changed', row['reasons'])
        unscoped = self.revise_plan(lambda p:p['checks'][0].pop('evidence_scope'))
        row, = self.view(unscoped)['items']
        self.assertEqual(row['decision'],'hold')

    def test_direct_input_integrity_before_scoped_reuse(self):
        self.scoped()
        self.capture()
        first, = self.view(self.base)['items']
        blob = self.service.store.blobs/first['inputs']['probe.py']
        raw = blob.read_bytes()
        try:
            blob.write_bytes(bytes([raw[0]^1])+raw[1:])
            row, = self.call('get_engineering_context',{'state_id':self.base['id'],'purpose':'verify'})['measurements']
            self.assertEqual(row['decision'],'hold')
            self.assertIn('source_evidence_checksum_failed',row['reasons'])
        finally:
            blob.write_bytes(raw)

    def test_binary_compatibility_still_exposes_evidence_warning(self):
        self.prepare()
        self.record()
        plan = self.call('get_engineering_context',{'state_id':self.base['id']})['measurement_plan']
        self.assertEqual(plan['items'][0]['decision'],'hold')
        self.assertIn('scope_not_recorded',plan['items'][0]['decision_reasons'])
