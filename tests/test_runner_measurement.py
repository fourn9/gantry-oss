"""Real supervised commands bind observations to an approved input projection."""
import hashlib
import json
from pathlib import Path
import sys
import unittest

import test_continuity as fixtures
from gantry.model import Fault
from gantry.runner import run_contract, tick


PROBE = """
from hashlib import sha256
import json
from pathlib import Path

assert not Path("undeclared.txt").exists()
assert not Path("result.json").exists()
check = json.loads(Path("plan.json").read_bytes())["checks"][0]
value = int(Path("input.txt").read_bytes())
report = {key: check[key] for key in ("conditions", "evaluator", "environment")}
report.update(status="completed", inputs={p: sha256(Path(p).read_bytes()).hexdigest() for p in check["inputs"]},
              measurements={"travel": {"value": value, "unit": "mm"}}, limitations=["Static input only"])
Path("result.json").write_text(json.dumps(report))
"""


class MeasurementRunnerTests(unittest.TestCase):
    for method in ('setUp', 'tearDown', 'call', 'artifact', 'policy', 'connect', 'detail', 'contract', 'initialize'):
        locals()[method] = getattr(fixtures.ContinuityTests, method)

    def bind(self, script=PROBE, runtime_hash=None, inputs=None, scoped=False):
        paths = inputs or ['input.txt', 'probe.py']
        check = {'id': 'travel', 'scope': 'travel', 'required': True, 'components': ['rail'],
                 'inputs': paths, 'report': 'result.json',
                 'criteria': [{'metric': 'travel', 'unit': 'mm', 'max': 10}],
                 'conditions': {'mode': 'static'}, 'environment': {'runtime': 'Python'},
                 'evaluator': {'name': 'dimensional-check', 'version': '1'}}
        plan = json.dumps({'version': 1, 'components': [{'id': 'rail', 'paths': [paths[0]]}], 'checks': [check]})
        if scoped:
            definition = json.loads(plan)
            definition.update(runner_plan_scope='check', common_units='mm')
            definition['checks'].insert(0, {**check, 'id':'unrelated'})
            definition['components'].append({'id':'cover','paths':['undeclared.txt']})
            plan = json.dumps(definition)
        executable_hash = hashlib.sha256(Path(sys.executable).read_bytes()).hexdigest()
        self.recipe = {'argv': [sys.executable, '-I', '-B', 'probe.py'], 'measurement': {
            'plan_path': 'plan.json', 'plan_sha256': hashlib.sha256(plan.encode()).hexdigest(),
            'check_id': 'travel', 'input_coverage': 'declared_complete',
            'runtime_files': {sys.executable: runtime_hash or executable_hash}}}
        files = {'plan.json': plan, 'probe.py': script, 'input.txt': '12', 'undeclared.txt': 'other design data'}
        older = {key: check[key] for key in ('conditions', 'evaluator', 'environment')}
        older.update(status='completed', inputs={p: hashlib.sha256(files[p].encode()).hexdigest() for p in paths if p in files},
                     measurements={'travel': {'value': 8, 'unit': 'mm'}}, limitations=['Prior observation'])
        self.snapshot = self.artifact({**files, 'result.json': json.dumps(older)})
        self.session = self.connect()
        self.state = self.initialize()
        return self.propose_measurement()

    def propose_measurement(self):
        state = self.state
        contract = self.contract()
        contract['completion'].pop('verdict_file')
        milestone = next(m for m in self.detail()['milestones'] if m['status'] == 'pending')
        contract = self.call('mentor_propose', {'session_id': self.session['id'], 'input_state': state['id'],
            'evidence': [state['id']], 'milestone_id': milestone['id'], 'contract': contract})
        self.folder = self.root/'runs'/contract['id']/'attempt-1'
        return contract

    def execute(self, contract, client=None):
        return run_contract(client or self.client, contract['id'], {'test': self.recipe}, self.root/'runs', .04)

    def test_ambiguous_numbers_are_not_checkpointed_or_blocked_in_registration(self):
        contract = self.bind(script=PROBE + """
raw = Path('result.json').read_text()
Path('result.json').write_text(raw.replace('"value": 12','"value": 12, "value": 8'))
""")
        e = self.execute(contract)
        self.assertEqual(e['engineering_verdict'],'unknown')
        self.assertNotIn('observation_step',e)
        self.assertNotEqual(self.detail()['contracts'][0]['status'],'done')

    def test_project_inputs_and_capture_fresh_observation_once_across_lost_finish_ack(self):
        contract = self.bind()
        real = self.client
        class LoseAcknowledgement:
            def call(self, name, args=None, key=None):
                response = real.call(name, args, key)
                if name == 'finish_execution':
                    raise OSError('finish response lost')
                return response
        with self.assertRaises(OSError):
            self.execute(contract, LoseAcknowledgement())
        receipt_bytes = (self.folder/'receipt.json').read_bytes()
        result = self.execute(contract)
        record = json.loads((self.folder/'measurement.json').read_bytes())
        self.assertEqual((self.folder/'receipt.json').read_bytes(), receipt_bytes)
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(record['problems'], [])
        self.assertEqual(sorted(record['inputs']), ['input.txt', 'probe.py'])
        self.assertEqual(record['execution_id'], result['id'])
        self.assertEqual(record['job_id'], json.loads(receipt_bytes)['job_id'])
        report = (self.folder/'workspace/result.json').read_bytes()
        self.assertEqual(json.loads(report)['measurements']['travel']['value'], 12)
        self.assertEqual(record['report_sha256'], hashlib.sha256(report).hexdigest())
        published, = self.call('get_development_state', {'state_id': result['input_state']})['measurement_plan']['items']
        self.assertEqual((published['execution_id'], published['applicability'], published['status']),
                         (result['id'], 'reusable', 'fail'))
        self.assertEqual(published['comparisons'][0]['observation'], {'value': 12, 'unit': 'mm'})
        self.assertEqual(self.detail()['session']['used_executions'], 1)
        self.assertTrue(self.call('replay')['matched'])

    def test_scoped_runner_verifies_full_plan_and_delivers_only_bound_check_to_command(self):
        script = PROBE + """
plan = json.loads(Path("plan.json").read_bytes())
assert [c["id"] for c in plan["checks"]] == ["travel"]
assert [c["id"] for c in plan["components"]] == ["rail"]
assert plan["common_units"] == "mm"
"""
        execution = self.execute(self.bind(script=script, scoped=True))
        self.assertEqual(execution['status'], 'completed')
        observed = json.loads((self.folder/'measurement.json').read_bytes())
        self.assertEqual(observed['plan_sha256'], self.recipe['measurement']['plan_sha256'])
        self.assertNotEqual(observed['check_plan_sha256'], observed['plan_sha256'])
        plan = self.call('get_development_state', {'state_id':self.state['id']})['measurement_plan']
        self.assertFalse(plan['partial'])
        items = {item['check_id']:item for item in plan['items']}
        self.assertEqual(set(items), {'travel','unrelated'})
        row = items['travel']
        self.assertEqual((row['applicability'],row['check_plan_sha256']),('reusable',observed['check_plan_sha256']))
        sibling = items['unrelated']
        self.assertEqual((sibling['plan_path'], sibling['applicability'], sibling['reasons']),
                         ('plan.json','rerun',['no_runner_measurement']))

    def test_missing_or_modified_input_and_runtime_never_launch(self):
        for options in ({'inputs': ['absent']}, {'runtime_hash': '0'*64}):
            with self.subTest(options=options):
                contract = self.bind(**options)
                result = self.execute(contract)
                self.assertEqual(result['status'], 'failed')
                self.assertFalse((self.folder/'receipt.json').exists())
                record = json.loads((self.folder/'measurement.json').read_bytes())
                self.assertTrue(record['problems'])
                self.assertIsNone(record['report_sha256'])

    def test_missing_report_and_nonzero_exit_cannot_resurrect_old_evidence(self):
        for script in ('pass', 'open("result.json", "w").write("{}")', PROBE + '\nraise SystemExit(2)',
                       PROBE + '\nopen("input.txt", "wb").write(b"3")'):
            with self.subTest(script=script[:10]):
                result = self.execute(self.bind(script))
                self.assertEqual(result['status'], 'failed')
                record = json.loads((self.folder/'measurement.json').read_bytes())
                self.assertTrue(record['problems'])
                self.assertIsNone(record['report_sha256'])

    def test_tick_executes_a_requested_repeat_on_the_same_state(self):
        first = self.execute(self.bind())
        repeated = self.propose_measurement()
        result = tick(self.client, self.session['id'], None, {'test': self.recipe}, self.root)
        self.assertIn('execution', result)
        self.assertEqual(result['execution']['contract_id'], repeated['id'])
        self.assertNotEqual(result['execution']['measurement_id'], first['measurement_id'])
        self.assertEqual(self.detail()['session']['used_executions'], 2)

    def test_tick_cannot_reuse_measurements_with_missing_or_changed_configuration(self):
        self.execute(self.bind())
        repeated = self.propose_measurement()
        for installed in ({}, {'test': {'argv': [sys.executable, '-V']}}):
            with self.subTest(installed=installed):
                with self.assertRaises(Fault) as fault:
                    tick(self.client, self.session['id'], None, installed, self.root)
                self.assertEqual(fault.exception.code, 'recipe_not_allowed')
        self.assertEqual(self.detail()['session']['used_executions'], 1)
        contract = next(c for c in self.detail()['contracts'] if c['id'] == repeated['id'])
        self.assertEqual(contract['status'], 'proposed')
        self.assertNotIn('reuse_receipt', contract)

    def test_unregistered_recipe_history_cannot_stand_in_for_a_missing_local_recipe(self):
        first = self.bind()
        started = self.call('start_execution', {'contract_id': first['id'], 'version': first['version']})['execution']
        old = self.call('finish_execution', {'execution_id': started['id'], 'output_snapshot': self.snapshot,
            'exit_code': 0, 'execution_status': 'completed', 'capture': {'scope': 'saved files', 'missing': []},
            'unverified': ['physical behavior'], 'summary': 'Older worker completion', 'hypothesis': 'trial',
            'rationale': 'Prior saved outputs'})
        self.assertNotIn('measurement_id', old)
        self.propose_measurement()
        with self.assertRaises(Fault) as fault:
            tick(self.client, self.session['id'], None, {}, self.root)
        self.assertEqual(fault.exception.code, 'recipe_not_allowed')
        self.assertEqual(self.detail()['session']['used_executions'], 1)

    def test_core_declines_cached_completion_for_a_known_measurement_recipe(self):
        self.execute(self.bind())
        repeated = self.propose_measurement()
        decision = self.call('reuse_contract', {'contract_id': repeated['id'], 'version': repeated['version']})
        self.assertFalse(decision['reused'])
        self.assertIn('measurement_execution_required', decision['reasons'])

    def test_tick_reuses_an_approved_matching_ordinary_recipe(self):
        self.state = self.initialize()
        first = self.execute(self.propose_measurement())
        self.propose_measurement()
        result = tick(self.client, self.session['id'], None, {'test': self.recipe}, self.root)
        receipt = result['reuse']['contract']['reuse_receipt']
        self.assertEqual(receipt['source_execution'], first['id'])
        self.assertEqual(self.detail()['session']['used_executions'], 1)
