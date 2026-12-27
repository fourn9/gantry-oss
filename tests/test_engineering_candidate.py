"""Scoped developer and independent offline verifier over the real ledger."""
import base64
import json
import sys

from gantry.model import digest, Fault
from gantry.project_connect import LocalClient
from gantry.runner import run_contract
import test_production as fixture


class Candidate(fixture.Line):
    def setUp(self):
        super().setUp()
        self.agent, self.grant = self.member('worker', 'agent-engineering')
        self.files = {'axis.txt': '1', 'trim.txt': '0', 'jig.txt': 'fixed'}
        self.setup_work()

    def setup_work(self):
        upload = self.call('capture_artifact', files={
            k: base64.b64encode(v.encode()).decode() for k, v in self.files.items()})
        bundle = self.call('create_product_session', project_id=self.pid, title='Model',
                           goal='Check digital fit', snapshot=upload['revision_id'])
        self.base = bundle['state']['id']
        self.sid = bundle['session']['id']
        script = ("import json,pathlib; p=pathlib.Path; "
                  "ok=p('axis.txt').read_text()=='3' and p('trim.txt').read_text()=='2'; "
                  "p('result.json').write_text(json.dumps(dict(verdict='pass' if ok else 'fail',value=ok)))")
        self.recipe = {'argv': [sys.executable, '-I', '-c', script], 'timeout_seconds': 10}
        self.rule = dict(recipe='bench', inputs=['axis.txt', 'trim.txt'], verdict_file='result.json')
        self.policy = dict(session_id=self.sid, version=bundle['session']['version'], mode='execute',
                           actors=['admin', 'worker'], write_scope=['axis.txt', 'trim.txt', 'result.json'],
                           recipes={'bench': digest(self.recipe)}, max_executions=None,
                           timeout_seconds=30, max_parallel=1, reason='Offline verifier only')

    def configure(self, **extra):
        d = self.call('configure_development', **{**self.policy, 'candidate_check': self.rule, **extra})
        self.policy['version'] = d['version']
        return d

    def work(self, state=None):
        return self.call('get_engineering_work', token=self.agent, state_id=state or self.base)

    def test_owner_opt_in_and_bounded_work(self):
        self.deny('mode_disabled', 'get_engineering_work', state_id=self.base)
        self.configure()
        info = self.work()
        self.assertEqual(info['inputs'], {'axis.txt': '1', 'trim.txt': '0'})
        self.assertEqual(info['actions'], ['prepare_engineering_candidate'])
        self.assertEqual(info['check']['recipe'], 'bench')
        self.assertEqual(info['basis'], self.work()['basis'])
        stranger, _ = self.member('visitor', 'agent-engineering')
        self.deny('unauthorized', 'get_engineering_work', state_id=self.base, token=stranger)
        self.configure(candidate_check=None)
        self.deny('mode_disabled', 'get_engineering_work', token=self.agent, state_id=self.base)

    def test_invalid_delegations(self):
        for override in [dict(recipe='unknown'), dict(inputs=['axis.txt', 'axis.txt']),
                         dict(inputs=['jig.txt']), dict(verdict_file='axis.txt'),
                         dict(verdict_file='../outside'), dict(progress_path='axis.txt')]:
            with self.subTest(override=override), self.assertRaises(Fault):
                self.configure(candidate_check={**self.rule, **override})
        with self.assertRaises(Fault):
            self.configure(mode='record')
