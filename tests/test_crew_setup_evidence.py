"""Exercise the customer-host entry point, not just hand-installed Workers."""
import json
import sys
import unittest
from pathlib import Path
from gantry.crew_setup_host import CrewSetupHost, host_configuration
from gantry.crew_setup_host_workers import HostWorkers
from gantry.model import Fault
from gantry.project_sandbox import backend, runtime_roots
import test_crew_setup_host as fixtures
from test_development import LocalClient
from test_studio_workspace import b64


def template(value=0):
    script = """import hashlib,json
from pathlib import Path
item=json.loads(Path('test.py').read_text())['checks'][0]
report={k:item[k] for k in ('conditions','environment','evaluator')}
report.update(status='completed',inputs={p:hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in item['inputs']},
    limitations=['Simulated data'], measurements={'stress':{'value':VALUE, 'unit':'MPa'}})
if VALUE is not None: Path(item['report']).write_text(json.dumps(report))
""".replace('VALUE',repr(value))
    return {'name':'Assembly fixture', 'tools':['bench'], 'local_tools':{'bench':{
        'argv':[str(Path(sys.executable).resolve()),'-c',script], 'timeout_seconds':15}},
        'tool_runtime':runtime_roots(), 'sandbox':backend(),
        'tool_evidence':{'bench':{'plan_path':'test.py'}},
        'recovery_policy':{'max_attempts':1,'cooldown_seconds':10}}


class SetupTest(unittest.TestCase):
    def test_only_owner_mapped_tools_are_accepted(self):
        valid = host_configuration('codex-subscription',template())
        self.assertEqual(valid['runtime_template']['tool_evidence'], template()['tool_evidence'])
        for invalid in ({'tool_evidence':{'missing':{'plan_path':'test.py'}}},
                        {'tool_evidence':{'bench':{'plan_path':'../x'}}},
                        {'tool_evidence':{'bench':{'plan_path':'test.py','secret':'x'}}},
                        {'recovery_policy':{'max_attempts':True,'cooldown_seconds':10}},
                        {'local_tools':{'bench':{'argv':['relative'],'timeout_seconds':4}}}):
            with self.subTest(invalid=invalid), self.assertRaises(Fault):
                host_configuration('codex-subscription',{**template(),**invalid})

    def exercise(self, value):
        if backend() == 'unavailable': self.skipTest('OS sandbox unavailable')
        c = fixtures.HostIntegrationTests()
        c.setUp()
        self.addCleanup(c.tearDown)
        real_call = c.call
        def with_plan(name, data=None, *a, **kw):
            if name == 'studio_import_project':
                data['files']['test.py'] = b64(json.dumps({'version':1,'components':[
                    {'id':'arm','assembly':'frame','role':'load_support','paths':['mechanical/part.step']}],
                    'checks':[{'id':'stress','scope':'structural','components':['arm'],'required':True,
                        'inputs':['mechanical/part.step'],'report':'mechanical/result.json',
                        'conditions':{'load_N':100},'environment':{'mesh':'m1'},
                        'evaluator':{'name':'fixture','version':'1'},
                        'criteria':[{'metric':'stress','unit':'MPa','max':50}]}]}))
            return real_call(name,data,*a,**kw)
        c.call = with_plan
        d = c.setup()
        class ManualTick(HostWorkers):
            def run_setup(self, setup_id): pass
        def infer(ctx,*_):
            if ctx.get('operation') == 'reflect_on_experience':
                return {'output':{'lessons':[], 'feedback':[], 'unknowns':['No real hardware']}}
            if ctx['round']==0:
                return {'output':{'action':'tool','arguments_json':'{"name":"bench"}','rationale':'Run installed check'}}
            answer = {'summary':'Reported','rationale':'Check evidence','status':'completed',
                'unverified':['Real hardware'],'edits':[],'assignments':[],'integrate_changes':[]}
            return {'output':{'action':'finish','arguments_json':json.dumps(answer),'rationale':'Return evidence'}}
        workers = ManualTick(c.root/'workers', client_factory=lambda config:LocalClient(
            c.service,Path(config['token_file']).read_text().strip()),infer_fn=infer)
        c.client.url = 'http://127.0.0.1:8765'
        config = host_configuration('codex-subscription', template(value))
        with CrewSetupHost(c.client,'fixture','Fixture',c.root/'host',config,workers=workers,
                           infer_fn=lambda *_:{'output':c.proposal(d)}) as host:
            hashes = c.activate_for_workers(host,d)
            r = c.call('get_crew_setup_control',{'setup_id':d['id']})['prepared']
            self.assertNotIn('test.py',json.dumps(r))
            self.assertNotIn(str(sys.executable),json.dumps(r))
            roles = {item['role_id']:item['capabilities'] for item in r['roles']}
            self.assertTrue(roles['lead']['can_record_evidence'])
            self.assertFalse(roles['control']['can_record_evidence'])
            self.assertTrue(roles['lead']['recovery_enabled'])
            c.request(host,d['id'],'start',**hashes)
            self.assertEqual(host.tick()['status'],'succeeded')
            task, = c.call('list_bot_tasks',{'session_id':c.sid})['items']
            result = workers.workers[task['bot_id']]['worker'].tick()
            self.assertEqual(result[0]['task']['status'],'completed', result)
            view = c.call('get_bot_task',{'task_id':task['id']})
            self.assertEqual(len([a for a in view['actions'] if a['kind']=='tool_evidence']),1)
            self.assertTrue(c.call('replay')['matched'])
            return view['development']['engineering']['checks'][0]['effective_status']

    def test_measured_pass(self): self.assertEqual(self.exercise(40),'pass')
    def test_measured_failure(self): self.assertEqual(self.exercise(80),'fail')
    def test_missing_output(self): self.assertEqual(self.exercise(None),'unknown')
