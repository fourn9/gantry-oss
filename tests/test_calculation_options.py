"""Use a real supervised calculation. Never turn a suggestion into a check or a pass."""
import hashlib
from pathlib import Path
import sys
import unittest

from gantry.model import Fault,canonical,digest
import test_runner_measurement as fixtures


class CalculationOptions(unittest.TestCase):
    for method in ('setUp','tearDown','call','artifact','policy','connect','detail','contract',
                   'initialize','propose_measurement','execute'):
        locals()[method]=getattr(fixtures.MeasurementRunnerTests,method)

    def setup_calculation(self, relation='direct', factor='1', declare=True, *, trace=True, value='12'):
        script=fixtures.PROBE+"""
report['scope_observation']=dict(version=1,observer='calc-v1',subject_sha256=report['inputs']['fixture.json'],
    branches={'model':dict(trace_id='v1',dependencies={})},exceptions=[],counterevidence=[])
Path('result.json').write_text(json.dumps(report))
"""
        check = dict(id='travel',scope='travel',required=True,components=['guide'],
            inputs=['probe.py','input.txt','fixture.json'],report='result.json',conditions={'frame':'mm'},
            evaluator={'name':'simulation','version':'1'},environment={'engine':'fixed'},
            criteria=[dict(metric='travel',unit='mm',max=10)],evidence_scope=dict(version=1,
                subject_path='fixture.json',requirement_revision='r1',criterion_revision='a1',
                procedure_revision='p1',branches={'model':[]}))
        if declare:
            check['calculation']=dict(version=1,kind='pure',metric='travel',parameter='input.txt',
                unit='mm',relation=relation,factor=factor,minimum='1',maximum='25',digits=3)
        plan=dict(version=1,components=[dict(id='guide',paths=['input.txt'])],checks=[check],runner_plan_scope='check')
        fixture=dict(version=1,unit='sim',assembly='A',configuration='static',exceptions=[],counterevidence=[])
        self.snapshot=self.artifact({'probe.py':script if trace else fixtures.PROBE,'input.txt':value,'plan.json':canonical(plan),
            'fixture.json':canonical(fixture),'notes.txt':'memo'})
        config=dict(plan_path='plan.json',plan_sha256=digest(plan),check_id='travel',
            input_coverage='declared_complete',runtime_files={sys.executable:hashlib.sha256(Path(sys.executable).read_bytes()).hexdigest()})
        self.recipe=dict(argv=[sys.executable,'-I','-B','probe.py'],measurement=config)
        self.session=self.connect()
        self.state=self.initialize()
        self.args = dict(state_id=self.state['id'],plan_path='plan.json',check_id='travel',recipe='test',
            goals=[dict(id='near',value='12',tolerance='0',unit='mm'),
                   dict(id='far',value='9',tolerance='0.010',unit='mm')])
        return self.propose_measurement()

    def options(self,**changes):
        return self.call('get_calculation_options',{**self.args,**changes})

    def check_missing_trace(self, value, expected):
        c = self.setup_calculation(trace=False, value=value)
        e = self.execute(c)
        self.assertEqual((e['status'],e['engineering_verdict']),('completed',expected))
        self.assertIn('observation_step',e)
        item, = self.call('get_development_state',{'state_id':self.state['id']})['measurement_plan']['items']
        self.assertIn('scope_observation_missing',item['reasons'])
        self.assertEqual(item['decision'],'hold')
        self.assertNotEqual(self.options()['decision'],'reuse')
        self.assertNotEqual(self.detail()['contracts'][0]['status'],'done')

    def test_missing_trace_preserves_violation_without_blocking_publication(self):
        self.check_missing_trace('12','fail')

    def test_missing_trace_blocks_positive_use_without_blocking_publication(self):
        self.check_missing_trace('9','unknown')

    def test_one_out_of_target_observation_can_answer_two_questions_without_a_pass(self):
        c=self.setup_calculation()
        before=self.options()
        self.assertEqual(before['decision'],'run')
        self.assertEqual(before['goals'][1]['suggestions']['formula'],'9.000')
        e=self.execute(c)
        self.assertEqual(e['engineering_verdict'],'fail')
        plan=self.options()
        self.assertEqual(plan['decision'],'reuse')
        self.assertEqual([r['result'] for r in plan['goals']],['inside','outside'])
        self.assertEqual(plan['goals'][1]['suggestions'],{'formula':'9.000','history':'9.000'})
        self.assertFalse(plan['verification'])
        record=self.call('record_calculation_comparison',{**self.args,'if_fingerprint':plan['fingerprint']})
        self.assertEqual(record['execution_id'],e['id'])
        trace=self.call('get_change_trace',{'state_id':self.state['id']})
        self.assertEqual(trace['calculations'][0]['id'],record['id'])
        self.assertEqual(self.detail()['session']['used_executions'],1)
        self.assertNotEqual(self.detail()['contracts'][0]['status'],'done')
        self.assertEqual(self.options(strategy='fresh')['decision'],'run')
        self.assertTrue(self.call('replay')['matched'])

    def test_invalidated_results_cannot_be_reintroduced(self):
        c=self.setup_calculation()
        e=self.execute(c)
        prior=self.options()
        self.call('invalidate_submission',dict(contract_id=e['contract_id'],
            version=self.detail()['contracts'][0]['version'],reason='Bad procedure'))
        self.assertEqual(self.options()['decision'],'hold')
        with self.assertRaises(Fault):
            self.call('record_calculation_comparison',{**self.args,'if_fingerprint':prior['fingerprint']})

    def test_formula_and_history_are_independent_and_bounded(self):
        c=self.setup_calculation('inverse','144')
        self.execute(c)
        self.assertEqual(self.options(strategy='history')['goals'][1]['suggestions'],{'history':'16.000'})
        formula=self.options(strategy='formula')
        self.assertEqual(formula['goals'][1]['suggestions'],{'formula':'16.000'})
        self.assertEqual(formula['goals'][1]['result'],'unmeasured')
        for v in ('0','1e9999999','NaN'):
            with self.assertRaises(Fault):
                self.options(goals=[{**self.args['goals'][0],'value':v}])
        out=self.options(goals=[{**self.args['goals'][0],'value':'0.1'}])['goals'][0]
        self.assertFalse(out['suggestions'])
        self.assertEqual(out['result'],'outside')
        with self.assertRaises(Fault):
            self.options(goals=[{**self.args['goals'][0],'unit':'cm'}])

    def test_no_advice_for_undeclared_physical_operation(self):
        self.execute(self.setup_calculation(declare=False))
        self.assertEqual(self.options()['decision'],'hold')

    def test_policy_replacement_with_same_recipe_invalidates_reuse(self):
        self.execute(self.setup_calculation())
        self.assertEqual(self.options()['decision'],'reuse')
        d=self.detail()['session']
        self.call('configure_development',dict(session_id=d['id'],version=d['version'],reason='Fresh authorization',**self.policy()))
        self.assertEqual(self.options()['decision'],'hold')

    def test_each_target_and_declared_scope_are_part_of_the_basis(self):
        c = self.setup_calculation()
        first = self.options()
        self.execute(c)
        with self.assertRaises(Fault):
            self.call('record_calculation_comparison', dict(self.args,if_fingerprint=first['fingerprint']))
        now = self.options()
        with self.assertRaises(Fault):
            self.call('record_calculation_comparison', dict(self.args,goals=self.args['goals'][:1],
                      if_fingerprint=now['fingerprint']))
        self.assertEqual(self.options(recipe='unrelated')['decision'],'hold')
        self.assertEqual(self.options(check_id='unrelated')['decision'],'hold')
        self.assertFalse(self.call('get_change_trace',dict(state_id=self.state['id']))['calculations'])

    def test_boundaries_are_inclusive_and_rounding_cannot_create_eligibility(self):
        self.execute(self.setup_calculation())
        rows = self.options(goals=[dict(id='exact',unit='mm',value='12.1',tolerance='0.1'),
            dict(id='off',unit='mm',value='12.100000000001',tolerance='0.1'),
            dict(id='low',unit='mm',value='0.9999',tolerance='0')])['goals']
        self.assertEqual([g['result'] for g in rows],['inside','outside','outside'])
        self.assertFalse(rows[2]['suggestions'])
