"""Exercise a real supervised subprocess, ledger persistence and report retries."""
import json
import unittest
from unittest.mock import patch

from gantry.model import Fault
from gantry.service import Service
import test_runner_measurement as fixtures


class ObservationCheckpoint(unittest.TestCase):
    for method in ('setUp','tearDown','call','artifact','policy','connect','detail','contract',
                   'initialize','propose_measurement','execute','bind'):
        locals()[method] = getattr(fixtures.MeasurementRunnerTests,method)

    def interrupt(self):
        contract = self.bind()
        with patch('gantry.runner_measurement.write_evidence_file', side_effect=OSError('report destination offline')):
            with self.assertRaises(OSError):
                self.execute(contract)
        j = json.loads((self.folder/'journal.json').read_bytes())
        self.assertEqual(j['phase'],'publishing')
        step, = [s for s in self.detail()['steps'] if s['kind']=='measurement']
        self.assertEqual(step['observation']['status'],'fail')
        self.assertFalse(step['observation']['verification'])
        self.assertEqual(step['execution_id'],j['execution']['id'])
        self.assertTrue(self.call('replay')['matched'])
        return contract,j,step

    def test_recover_from_ledger_without_process_or_scratch_after_restart(self):
        contract,j,step = self.interrupt()
        (self.folder/j['measurement_workspace']/'result.json').unlink()
        (self.folder/'observation.bin').unlink()
        self.client.service = Service(self.root/'ledger')
        with patch('gantry.runner.subprocess.Popen',side_effect=AssertionError('do not repeat')):
            result = self.execute(contract)
        self.assertEqual(result['status'],'completed')
        self.assertEqual(result['observation_step'], step['id'])
        trace = self.call('get_change_trace',dict(state_id=self.state['id']))
        self.assertEqual(trace['attempts'][0]['observation_step'],step['id'])
        self.assertGreater(trace['attempts'][0]['timing_ms']['inspect'],0)
        self.assertEqual(self.detail()['session']['used_executions'],1)
        row, = self.call('get_development_state',dict(state_id=self.state['id']))['measurement_plan']['items']
        self.assertEqual(row['report_sha256'],step['observation']['report_sha256'])
        self.assertEqual(row['status'],'fail')
        self.assertTrue(self.call('replay')['matched'])

    def test_capture_ack_loss_does_not_duplicate_or_restart(self):
        contract = self.bind()
        client = self.client
        class LoseAck:
            def call(self,name,args=None,key=None):
                response = client.call(name,args,key)
                if name=='record_execution_step' and args.get('kind')=='measurement':
                    raise OSError('response lost')
                return response
        with self.assertRaises(OSError):
            self.execute(contract,LoseAck())
        with patch('gantry.runner.subprocess.Popen',side_effect=AssertionError('duplicate launch')):
            self.assertEqual(self.execute(contract)['status'],'completed')
        self.assertEqual(len([s for s in self.detail()['steps'] if s['kind']=='measurement']),1)

    def test_intervening_delegation_change_cannot_publish_pass(self):
        contract,j,step = self.interrupt()
        d = self.detail()['session']
        self.call('configure_development',dict(session_id=d['id'],version=d['version'],reason='Pause',**self.policy('record')))
        with self.assertRaises(Fault):
            self.execute(contract)
        self.assertNotEqual(self.detail()['contracts'][0]['status'],'done')

    def test_unsuccessful_command_does_not_checkpoint_report(self):
        c = self.bind(fixtures.PROBE+'\nraise SystemExit(1)')
        self.assertEqual(self.execute(c)['status'],'failed')
        self.assertFalse(any(step['kind']=='measurement' for step in self.detail()['steps']))
