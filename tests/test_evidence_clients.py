"""New evidence arguments cross the HTTP/SDK and MCP allowlists without new privileges."""
import secrets
import threading
import unittest
from unittest.mock import patch

from gantry.api import EngineeringClient, PlatformClient
from gantry.mcp import tool_list
from gantry.model import Fault, digest
from gantry.server import Server
from gantry.service import token_hash
import test_calculation_options as calculation
import test_import_identity as imports
import test_production_inputs as platform


class EvidenceClients(unittest.TestCase):
    def serve(self, fixture):
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        server = Server(('127.0.0.1',0), fixture.service)
        thread = threading.Thread(target=server.serve_forever,args=(.02,),daemon=True)
        thread.start()
        self.addCleanup(thread.join,2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return 'http://%s:%d'%server.server_address

    def test_platform_import_identity_follows_a_specific_job(self):
        f = platform.Inputs()
        app = PlatformClient(self.serve(f), f.app)
        revision = app.submit_revision(f.pid,'internal','cad','2','1',{'input.txt':b'new'},
            category='cad',summary='Saved model',job_id='native-2',attempts=imports.trials())
        read = app.tool_revision(f.pid,'internal','cad',job_id='native-2')
        self.assertEqual(read['id'],revision['id'])
        self.assertEqual(read['import_job']['attempts'],imports.trials())
        args = dict(freshness='require_latest',summary='Inspect',key='build')
        bundle = app.compose(f.pid,{'housing':read['id']},jobs={'housing':'native-2'},**args)
        self.assertEqual(bundle['inputs'][0]['job_id'],'native-2')
        with self.assertRaises(Fault):
            app.compose(f.pid,{'housing':read['id']},jobs={'other':'native-2'},**args)
        with self.assertRaises(Fault):
            app.change_trace(state_id='not-an-engineering-session')

    def test_scoped_agent_uses_the_same_evidence_across_http_and_tool_schemas(self):
        f = calculation.CalculationOptions()
        url = self.serve(f)
        contract = f.setup_calculation()
        token = secrets.token_hex(32)
        req = dict(member_id='operator',token_hash=token_hash(token),role='agent-engineering',zones=['root'],
                   ledger_id=f.call('workspace_members')['ledger_id'], valid_until=f.service.clock()+60000)
        d = f.detail()['session']
        f.call('grant_workspace_member',dict(request=req,fingerprint=digest(req),reason='Study the assigned calculation',
               sessions=[dict(session_id=d['id'],version=d['version'])]))
        agent = EngineeringClient(url,token)
        state = f.state['id']
        change = f.call('begin_change',dict(state_id=state,title='Travel',purpose='Check permitted value',
               write_scope=['result.json'],dependencies=[],assignee='admin'))
        span = agent.work_phase(change['id'],state,'start',phase='inspect',key='open')
        e = f.execute(contract)
        agent.work_phase(change['id'],state,'finish',span_id=span['id'],key='closed')
        view = agent.calculation_options(**f.args)
        comparison = agent.record_calculation_comparison(view,key='result')
        self.assertEqual(comparison['execution_id'],e['id'])
        trace = agent.change_trace(state_id=state)
        self.assertEqual(trace['calculations'][0]['id'],comparison['id'])
        self.assertEqual(trace['spans'][0]['id'],span['id'])
        self.assertFalse(comparison['verification'])
        with self.assertRaises(Fault):
            agent.context(state,purpose='plan',page='wrong-cursor')
        with self.assertRaises(Fault):
            agent.record_calculation_comparison(dict(view,fingerprint='stale'),key='rejected')
        names = {'get_calculation_options','record_calculation_comparison','get_change_trace','record_work_phase'}
        self.assertTrue(names <= {row['name'] for row in tool_list('engineering')})
        self.assertFalse(names & {row['name'] for row in tool_list('platform')})

    def test_exact_check_and_page_are_forwarded(self):
        agent = EngineeringClient('http://127.0.0.1:1','unused')
        scope = dict(plan_path='pin.json',check_id='bore')
        with patch.object(agent,'call') as call:
            agent.request_check('state',recipe='probe',recipe_hash='d'*64,verdict_file='answer.json',
                title='Test',rationale='Check fit',acceptance='Meet the criterion',measurement=scope,key='one')
            self.assertEqual(call.call_args.args[1]['measurement'],scope)
            agent.context('state',purpose='verify',page='second')
            self.assertEqual(call.call_args.args[1]['page'],'second')
