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
        self.assertEqual(info['work_basis'], self.work()['work_basis'])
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

    def enable(self):
        d = self.configure()
        token, _ = self.member('verifier', 'service-runner', [dict(session_id=self.sid, version=d['version'])])
        self.policy['version'] += 1
        self.runner = LocalClient(self.service, token)

    def request(self, work, **args):
        return dict(state_id=work['state_id'], work_basis=work['work_basis'], rationale='Check clearance and tracking',
                    **args)

    def prepare(self, work, key='prepare', axis='3', trim='2'):
        return self.call('prepare_engineering_candidate', token=self.agent, key=key, **self.request(work,
            edits=[dict(path='axis.txt', content=axis), dict(path='trim.txt', content=trim)]))

    def run_check(self, result):
        return run_contract(self.runner, result['contract_id'], {'bench':self.recipe},
                            self.directory.parent/'jobs', interval=0.02)

    def result(self, result):
        return self.call('get_engineering_check_result', token=self.agent, contract_id=result['contract_id'])

    def test_atomic_candidate_offline_check_and_receipt(self):
        self.enable()
        start = self.work()
        result = self.prepare(start)
        self.assertEqual(self.prepare(start), result)
        self.assertNotEqual(result['state_id'], self.base)
        self.assertEqual(result['status'], 'proposed')
        self.assertFalse(result['formal_adoption'])
        self.assertEqual(self.result(result)['status'], 'proposed')
        contract = self.call('development_state', session_id=self.sid)['contracts'][0]
        self.assertTrue(contract['draft_applicable'])
        self.assertFalse(contract['applicable'])
        self.assertFalse(self.call('check_execution', token=self.agent, contract_id=result['contract_id'])['allowed'])
        self.assertFalse(self.call('check_execution', contract_id=result['contract_id'])['allowed'])
        self.assertTrue(self.runner.call('check_execution', {'contract_id':result['contract_id']})['allowed'])
        self.run_check(result)
        info = self.result(result)
        self.assertEqual(info['status'], 'passed', info)
        self.assertTrue(info['report']['value'])
        self.assertEqual(info['state_id'], result['state_id'])
        self.assertEqual(self.call('development_state', session_id=self.sid)['session']['active_state'], self.base)
        self.assertFalse(info['formal_adoption'])
        self.assertTrue(self.call('replay')['matched'])

    def test_no_partial_checkpoint_or_changed_idempotent_request(self):
        self.enable()
        start = self.work()
        for edits in [[{'path':'jig.txt','content':'other'}], [{'path':'axis.txt','content':'3'}]*2,
                      [{'path':'axis.txt','content':'3'}, {'path':'trim.txt','content':'\x00'}]]:
            with self.assertRaises(Fault):
                self.call('prepare_engineering_candidate', token=self.agent, **self.request(start, edits=edits))
        self.assertEqual(self.work(), start)
        self.assertFalse(self.call('development_state', session_id=self.sid)['contracts'])
        self.prepare(start)
        with self.assertRaisesRegex(Fault, 'Key reused'):
            self.prepare(start, trim='1')

    def test_failure_is_returned_and_corrected_on_a_different_revision(self):
        self.enable()
        bad = self.prepare(self.work(), trim='1')
        self.run_check(bad)
        info = self.result(bad)
        self.assertEqual(info['status'], 'failed', info)
        self.assertFalse(info['report']['value'])
        revised = self.prepare(self.work(bad['state_id']), key='rework')
        self.assertEqual(revised['change_id'], bad['change_id'])
        self.assertEqual(self.result(bad)['status'], 'stale')
        self.run_check(revised)
        self.assertEqual(self.result(revised)['status'], 'passed')
        self.assertTrue(self.call('replay')['matched'])

    def manual(self, **updates):
        change = self.call('begin_change', token=self.agent, state_id=self.base, title='Adjust',
            purpose='Assess', write_scope=list(updates), dependencies=list(self.files), assignee='worker')
        artifact = self.call('capture_artifact', token=self.agent, files={
            k:base64.b64encode(v.encode()).decode() for k,v in {**self.files, **updates}.items()})
        return self.call('checkpoint_change', token=self.agent, change_id=change['id'], version=change['version'],
            snapshot=artifact['revision_id'], summary='Assess saved proposal', rationale='Test',
            unfinished=['Verify'], work_status='working', capture={'scope':'saved','missing':[]})['state']['id']

    def test_saved_only_draft_is_not_an_approval(self):
        from test_engineering_progress import scenario
        self.files.update({'forecast.json': json.dumps(scenario()), 'control.txt':'1'})
        self.setup_work()
        self.rule['progress_path'] = 'forecast.json'
        self.enable()
        self.assertEqual(self.work()['actions'], [])
        state = self.manual(**{'axis.txt':'3', 'trim.txt':'2'})
        w = self.work(state)
        self.assertEqual(w['work_progress']['status'], 'prefix_only')
        self.assertEqual(w['actions'], ['request_saved_engineering_check'])
        with self.assertRaises(Fault):
            self.prepare(w, trim='4')
        request = self.request(w)
        receipt = self.call('request_saved_engineering_check', token=self.agent, **request)
        self.assertEqual(receipt['state_id'], state)
        self.assertEqual(self.work(state)['actions'], [])
        self.deny('scope_denied', 'request_saved_engineering_check', token=self.agent, **self.request(self.work(state)))
        self.run_check(receipt)
        self.assertEqual(self.result(receipt)['status'], 'passed')
        self.assertEqual(self.work(state)['work_progress']['status'], 'prefix_only')
        with self.assertRaises(Fault):
            self.work(self.manual(**{'axis.txt':'3', 'jig.txt':'changed'}))

    def test_revoke_before_claim_and_during_execution(self):
        self.enable()
        work = self.work()
        receipt = self.prepare(work)
        accepted = self.runner.call('start_execution', dict(contract_id=receipt['contract_id'], version=1))
        self.assertTrue(accepted['allowed'])
        self.configure(candidate_check=None, actors=['admin','worker','verifier'])
        d = self.runner.call('development_state', dict(session_id=self.sid))
        self.assertFalse(d['executions'][0]['continuation_allowed'])
        self.assertEqual(self.result(receipt)['status'], 'stale')

    def test_requester_revocation_stops_pending(self):
        self.enable()
        receipt = self.prepare(self.work())
        self.call('revoke_workspace_member', member_id='worker', expected_revision=self.grant, reason='Rotation')
        check = self.runner.call('check_execution', {'contract_id':receipt['contract_id']})
        self.assertIn('stale_candidate', check['reasons'])
        self.assertFalse(check['allowed'])

    def test_frozen_forecast_cannot_depend_on_an_edited_input(self):
        from test_engineering_progress import scenario
        item = scenario()
        item['sources'][0]['path'] = 'axis.txt'
        self.files['forecast.json'] = json.dumps(item)
        self.setup_work()
        self.rule['progress_path'] = 'forecast.json'
        with self.assertRaises(Fault):
            self.configure()

    def test_sdk_http_and_scoped_mcp_share_contracts(self):
        import io
        import threading
        from unittest.mock import patch
        from gantry.api import EngineeringClient
        from gantry.mcp import run, tool_list
        from gantry.server import Server
        self.enable()
        with Server(('127.0.0.1', 0), self.service) as server:
            th = threading.Thread(target=server.serve_forever, args=(.02,), daemon=True)
            th.start()
            try:
                client = EngineeringClient('http://%s:%d' % server.server_address, self.agent)
                work = client.work(self.base)
                tools = {x['name'] for x in tool_list('engineering')}
                self.assertIn('get_engineering_work', tools)
                self.assertIn('request_saved_engineering_check', tools)
                self.assertNotIn('start_execution', tools)
                self.assertNotIn('prepare_engineering_candidate', {x['name'] for x in tool_list('read-only')})
                args = dict(arguments=self.request(work, edits=[dict(path='axis.txt',content='3'),
                    dict(path='trim.txt',content='2')]), idempotency_key='sdk')
                rpc = [{'method':'initialize','id':1}, {'method':'notifications/initialized'},
                       {'id':2, 'method':'tools/call','params':{'name':'prepare_engineering_candidate',
                                                               'arguments':args}}]
                payload = '\n'.join(json.dumps(dict(x,jsonrpc='2.0')) for x in rpc)
                with patch('sys.stdin', io.StringIO(payload)), patch('sys.stdout', new_callable=io.StringIO) as output:
                    run(client, 'engineering')
                receipt = json.loads(json.loads(output.getvalue().splitlines()[-1])['result']['content'][0]['text'])
                self.assertEqual(receipt, client.prepare_candidate(work, edits=args['arguments']['edits'],
                    rationale=args['arguments']['rationale'], key='sdk'))
                self.run_check(receipt)
                self.assertEqual(client.check_result(receipt['contract_id'])['status'], 'passed')
            finally:
                server.shutdown()
                th.join(2)

    def test_stale_request_stays_rejected_after_policy_replacement(self):
        self.enable()
        work = self.work()
        self.configure(actors=['admin','worker','verifier'])
        with self.assertRaisesRegex(Fault, 'Refresh the work view'):
            self.prepare(work)
        self.assertEqual(self.call('development_state',session_id=self.sid)['contracts'], [])

    def test_no_model_needed_for_unchanged_work_and_runner_poll(self):
        from gantry.runner import tick
        self.enable()
        w = self.work()
        brief = self.call('get_engineering_work', token=self.agent, state_id=self.base,
                          if_work_basis=w['work_basis'])
        self.assertEqual(brief, dict(state_id=self.base, work_basis=w['work_basis'],
                                    unchanged=True, formal_adoption=False))
        p = self.prepare(w)
        self.assertEqual(p['continuation'], 'await_runner')
        self.assertEqual(self.result(p)['continuation'], 'await_runner')
        tick(self.runner, self.sid, None, {'bench':self.recipe}, self.directory.parent/'automatic')
        info = self.result(p)
        self.assertEqual(info['status'], 'passed')
        self.assertEqual(info['continuation'], 'review_evidence')
        self.assertEqual(self.call('get_engineering_check_result', token=self.agent, contract_id=p['contract_id'],
                         if_result_basis=info['result_basis'])['unchanged'], True)
        next_work = self.call('get_engineering_work', token=self.agent, state_id=p['state_id'],
                              if_work_basis=w['work_basis'])
        self.assertNotIn('unchanged', next_work)
        self.assertEqual(next_work['contract_id'], p['contract_id'])
        self.assertNotIn('request_saved_engineering_check', next_work['actions'])
        self.configure(candidate_check=None)
        stale = self.call('get_engineering_check_result', token=self.agent,
                          contract_id=p['contract_id'], if_result_basis=info['result_basis'])
        self.assertEqual(stale['status'], 'stale')
        self.assertEqual(stale['continuation'], 'refresh')
        self.assertNotIn('report', stale)
