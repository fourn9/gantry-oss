"""Process feedback with a real local regression, anonymous station observations."""
import base64
import datetime
import sys

from gantry.model import digest
from gantry.runner import run_contract
from test_development import LocalClient
import test_production as fixture

REGRESSION = """import json
from pathlib import Path
passed = Path('config.py').read_text().strip() == "version = '1.5'"
Path('result.json').write_text(json.dumps({'verdict':'pass' if passed else 'fail'}))
"""


class Feedback(fixture.CaseFixtures):
    def setup_incident(self):
        signal = self.prepare('45')
        bundle = self.call('create_product_session',project_id=self.pid,title='Fix recurring error',
            goal='Correct profile selection',snapshot=self.upload(), signal_id=signal['signal_id'])
        self.base, self.sid = bundle['state'], bundle['session']['id']
        self.recipe = dict(argv=[sys.executable, '-I', '-c', REGRESSION],timeout_seconds=10)
        self.session = self.call('configure_development',session_id=self.sid,version=bundle['session']['version'],
            mode='execute',actors=['admin','engineer'],write_scope=['config.py','result.json'],
            recipes={'regression':digest(self.recipe)},max_executions=None,timeout_seconds=30,max_parallel=1,
            reason='Run the fixed comparison program')
        self.pin = dict(project_id=self.pid,unit='45',failure_id=self.heads['45'],expected_head=self.heads['45'],
            check_id='detect',state_id=self.base['id'],paths=['config.py'],recipe='regression',
            title='Fix configuration selection',rationale='Repeated errors',acceptance='Match camera B')

    def start(self):
        self.resolve('12')
        self.resolve('37')
        self.setup_incident()
        self.proposal = self.call('propose_process_change',token=self.agent,**self.pin)

    def develop(self, version='1.5'):
        change = self.call('begin_change',token=self.agent,state_id=self.base['id'],title='Update',
            purpose=self.proposal['title'],assignee='engineer', write_scope=['config.py'],dependencies=['config.py'])
        snapshot = self.call('capture_artifact',token=self.agent,files={
            'config.py':base64.b64encode(f"version = '{version}'".encode()).decode()})['revision_id']
        record = self.call('checkpoint_change',token=self.agent,change_id=change['id'],version=change['version'],
            snapshot=snapshot,summary='Candidate',rationale='Compare firmware',unfinished=['Physical checks'],
            work_status='working',capture=dict(scope='saved files',missing=[]))
        state = record['state']
        self.call('share_change',token=self.agent,change_id=change['id'],version=record['change']['version'])
        self.session = self.call('select_development_state',state_id=state['id'],version=self.session['version'],
                                 reason='Run regression')
        return state

    def regression(self, state):
        contract = self.call('request_process_regression',token=self.agent,process_change_id=self.proposal['id'],
                         state_id=state['id'],verdict_file='result.json')
        self.assertTrue(self.call('check_execution',contract_id=contract['id'])['allowed'])
        execution = run_contract(LocalClient(self.service,self.token),contract['id'],{'regression':self.recipe},
                                 self.directory.parent/'runs',.04)
        return self.call('record_state_evaluation',execution_id=execution['id'],state_id=state['id'],
                         scope='Profile selection')

    def rollout(self, state, evaluation):
        evidence = self.call('upload_project_files',project_id=self.pid,summary='External receipt',
            category='logs',files={'receipt.txt':base64.b64encode(b'line now running p2').decode()})
        self.origin = datetime.datetime.now(datetime.timezone.utc)
        return dict(process_change_id=self.proposal['id'],state_id=state['id'],evaluation_id=evaluation['id'],
                    process_revision='p2',applied_at=self.origin.isoformat(),artifact_revision=evidence['snapshot'],
                    reason='Operator reviewed the regression and external process receipt')

    def test_process_proposal_needs_distinct_units(self):
        self.setup_incident()
        self.deny('evidence_invalid','propose_process_change',token=self.agent,**self.pin)
        self.prepare('45')
        self.deny('stale_basis','propose_process_change',token=self.agent,**self.pin)

    def test_executes_regression_human_attestation_and_tracks_distinct_units(self):
        self.start()
        state = self.develop()
        evaluation = self.regression(state)
        self.assertEqual(evaluation['verdict'],'pass')
        release = self.rollout(state,evaluation)
        self.deny('unauthorized','record_process_rollout',token=self.agent,**release)
        self.deny('stale_basis','record_process_rollout',**{**release,'state_id':self.base['id']})
        self.deny('invalid_input','record_process_rollout',**{**release,'applied_at':'2026-01-01T00:00:30Z'})
        result = self.call('record_process_rollout',**release)
        self.assertFalse(result['deployment_performed'])
        self.deny('conflict','record_process_rollout',**release)
        self.number = 50
        # Move the simulated ledger clock beyond this batch of station timestamps.
        later = self.service.clock() + 120_000
        self.service.clock = lambda:later
        self.prepare('46',bad=False,process_revision='p2')
        self.prepare('47',process_revision='p2')
        self.send('47','provisioning',{'detect':'CAM_FAIL'},process_revision='p2')
        self.send('48','assembly',process_revision='p2')
        self.prepare('49',bad=False,process_revision='p1')
        view = self.call('get_process_change',token=self.agent,process_change_id=self.proposal['id'])
        before, after = view['before'], view['after']
        self.assertEqual((before['observed_units'],before['recurring_units']), (3,3))
        self.assertEqual((after['observed_units'],after['recurring_units'],after['unknown_units']), (3,1,1))
        self.assertEqual(after['first_pass_units'],1)
        self.assertEqual(after['assessed_units'],2)
        self.assertEqual(view['rollout']['evaluation_id'], evaluation['id'])
        self.assertEqual(self.call('get_development_state',state_id=state['id'])['status']['adoption'],'unadopted')
        self.assertTrue(self.call('replay')['matched'])

    def test_failed_or_missing_regression_never_suffices(self):
        self.start()
        state = self.develop('1.3')
        evaluation = self.regression(state)
        self.assertEqual(evaluation['verdict'],'fail')
        release = self.rollout(state,evaluation)
        self.deny('evidence_invalid','record_process_rollout',**release)
        self.assertIsNone(self.call('get_process_change',process_change_id=self.proposal['id'])['rollout'])

    def test_evidence_withdrawal_leaves_rollout_history_but_flags_it_for_review(self):
        self.start()
        state = self.develop()
        evaluation = self.regression(state)
        self.call('record_process_rollout',**self.rollout(state,evaluation))
        key = dict(process_change_id=self.proposal['id'])
        self.assertTrue(self.call('get_process_change',**key)['evidence_current'])
        c = self.call('development_state',session_id=self.sid)['contracts'][0]
        self.call('invalidate_submission', contract_id=c['id'],version=c['version'],reason='Fixture drift')
        report = self.call('get_process_change',**key)
        self.assertEqual(report['rollout']['process_revision'],'p2')
        self.assertFalse(report['evidence_current'])
        self.assertIn('regression_unavailable',report['review_reasons'])

    def test_applying_before_verdict_recorded_is_rejected(self):
        self.start()
        state = self.develop()
        original_clock = self.service.clock
        runner_now = original_clock()
        self.service.clock = lambda:runner_now
        contract = self.call('request_process_regression',token=self.agent,process_change_id=self.proposal['id'],
                             state_id=state['id'],verdict_file='result.json')
        execution = run_contract(LocalClient(self.service,self.token),contract['id'],{'regression':self.recipe},
                                 self.directory.parent/'runs',.04)
        self.service.clock = lambda:runner_now+5000
        evaluation = self.call('record_state_evaluation',execution_id=execution['id'],state_id=state['id'],scope='Profiles')
        release = self.rollout(state,evaluation)
        self.deny('invalid_input','record_process_rollout',**release)

    def test_queued_regression_holds_on_changed_inspection_policy(self):
        self.start()
        state = self.develop()
        contract = self.call('request_process_regression',token=self.agent,process_change_id=self.proposal['id'],
                             state_id=state['id'],verdict_file='result.json')
        self.call('configure_production', **{**self.policy,'expected_version':1})
        result = self.call('start_execution',contract_id=contract['id'],version=contract['version'])
        self.assertFalse(result['allowed'])
        self.assertIn('production_basis_changed',result['reasons'])
