"""Apps compose native revisions. Developers share a basis across tools."""
import base64
import secrets
import sys

from gantry.model import digest
from gantry.service import token_hash
import test_production as fixture


class Inputs(fixture.Line):
    def setUp(self):
        super().setUp()
        self.app = secrets.token_hex(32)
        req = dict(member_id='app', ledger_id=self.call('workspace_members')['ledger_id'],
                   token_hash=token_hash(self.app),role='service-platform',zones=['root'],
                   project_ids=[self.pid],valid_until=self.service.clock()+60000)
        self.call('grant_workspace_member',request=req,fingerprint=digest(req),sessions=[],reason='Custom app')
        self.agent,_ = self.member('worker','agent-engineering')
        self.imports = {name:self.submit(name,'1',None) for name in ['cad','electrical','code']}
        self.args = dict(project_id=self.pid,summary='Bench combination',freshness='require_latest',
                         inputs=[dict(mount=k,revision_id=row['id']) for k,row in self.imports.items()])
        self.open = dict(project_id=self.pid,title='Compare three tools',goal='Check motion')
        self.recipe = digest({'argv':['trusted-local-check']})

    def submit(self, name, rev, before, **options):
        fields = dict(project_id=self.pid,source='internal',object_id=name,
            revision=rev,expected_revision=before,category=name,summary='Native export',
            files={'input.txt':base64.b64encode((name+rev).encode()).decode('ascii')}, token=self.app)
        return self.call('submit_tool_revision',**{**fields,**options})

    def configure(self, snapshot):
        result = self.call('create_product_session',snapshot=snapshot,**self.open)
        d = result['session']
        self.call('configure_development',session_id=d['id'],version=d['version'],mode='execute',
            actors=['admin','worker'],write_scope=['code/','out.json'],recipes={'check':self.recipe},
            max_executions=None,timeout_seconds=10,max_parallel=1,reason='Customer routine')
        return result['state']['id']

    def check(self,state):
        return dict(state_id=state,recipe='check',recipe_hash=self.recipe,verdict_file='out.json',
                    title='Regression',acceptance='Motion range',rationale='Inspect input revisions')

    def test_scoped_bundle_blocks_drift_and_retains_pinned_history(self):
        bundle = self.call('compose_tool_inputs',token=self.app,**self.args)
        snap = bundle['snapshot']
        files = self.call('restore_artifact',revision_id=snap)['files']
        self.assertEqual({k:base64.b64decode(v).decode() for k,v in files.items()},
                         {'cad/input.txt':'cad1','electrical/input.txt':'electrical1','code/input.txt':'code1'})
        self.assertEqual(bundle['file_count'],3)
        base = self.configure(snap)
        info = self.call('get_engineering_context',state_id=base,token=self.agent)
        self.assertEqual(info['tool_inputs']['snapshot'],snap)
        self.assertTrue(info['tool_inputs']['current'])
        self.assertFalse(info['tool_inputs']['blocked'])
        request = self.call('request_engineering_check',token=self.agent,**self.check(base))
        self.assertTrue(self.call('check_execution',contract_id=request['id'])['allowed'])
        run = self.call('start_execution',contract_id=request['id'],version=request['version'])['execution']
        new = self.submit('cad','2','1')
        live = self.call('development_state',session_id=run['session_id'])['executions'][0]
        self.assertFalse(live['continuation_allowed'])
        self.assertIn('tool_inputs_changed',live['continuation_reasons'])
        detail = self.call('get_tool_inputs',token=self.app,project_id=self.pid,snapshot=snap)
        self.assertTrue(detail['blocked'])
        self.assertIn(new['id'], [item['latest_id'] for item in detail['inputs']])
        self.assertIn('tool_inputs_changed',self.call('check_execution',contract_id=request['id'])['reasons'])
        self.deny('stale_basis','request_engineering_check',token=self.agent,**self.check(base))
        self.deny('stale_basis','compose_tool_inputs',token=self.app,**self.args)
        self.deny('stale_basis','create_product_session',snapshot=snap,**self.open)
        output = self.call('capture_artifact',files={**files,'out.json':base64.b64encode(b'{"verdict":"pass"}').decode()})
        done = self.call('finish_execution',execution_id=run['id'],output_snapshot=output['revision_id'],
                         exit_code=0,summary='Late pass',capture=dict(scope='complete',missing=[]),unverified=[],
                         execution_status='completed',hypothesis='Correct mapping',rationale='Older inputs')
        self.assertFalse(done['valid'])
        self.assertIn('tool_inputs_changed',done['reasons'])
        old = self.call('compose_tool_inputs',token=self.app,**{**self.args,'freshness':'pinned'})
        historic = self.configure(old['snapshot'])
        pins = self.call('get_engineering_context',state_id=historic,token=self.agent)['tool_inputs']
        self.assertFalse(pins['current'])
        self.assertFalse(pins['blocked'])
        check = self.call('request_engineering_check',token=self.agent,**self.check(historic))
        self.assertTrue(self.call('check_execution',contract_id=check['id'])['allowed'])
        self.assertTrue(self.call('replay')['matched'])

    def test_runner_checks_source_again_after_restore_before_launch(self):
        from unittest.mock import patch
        from test_development import LocalClient
        from gantry import runner
        snap = self.call('compose_tool_inputs',token=self.app,**self.args)['snapshot']
        recipe = {'argv':[sys.executable,'-I','-c','print("should never run")'],'timeout_seconds':10}
        self.recipe = digest(recipe)
        base = self.configure(snap)
        check = self.call('request_engineering_check',token=self.agent,**self.check(base))
        client = LocalClient(self.service,self.token)
        restore = runner.restore_files
        def change_during_restore(*args,**kwargs):
            result = restore(*args,**kwargs)
            self.submit('cad','2','1')
            return result
        with patch.object(runner,'restore_files',change_during_restore),patch.object(runner.subprocess,'Popen',
                side_effect=AssertionError('attempted to run obsolete inputs')):
            record = runner.run_contract(client,check['id'],{'check':recipe},self.directory.parent/'runs',.02)
        self.assertFalse(record['valid'])
        self.assertEqual(record['status'],'cancelled')
        self.assertIn('tool_inputs_changed',record['reasons'])
        self.assertEqual(record,runner.run_contract(client,check['id'],{'check':recipe},self.directory.parent/'runs',.02))

    def test_runner_can_read_only_its_inputs_and_own_captures(self):
        snap = self.call('compose_tool_inputs',token=self.app,**self.args)['snapshot']
        base = self.configure(snap)
        d = self.call('get_engineering_context',state_id=base)
        runner,_ = self.member('runner','service-runner',[dict(session_id=d['session_id'],version=d['delegation']['version'])])
        check = self.call('request_engineering_check',token=self.agent,**self.check(base))
        self.deny('scope_denied','restore_artifact',token=runner,revision_id=snap)
        self.call('start_execution',token=runner,contract_id=check['id'],version=check['version'])
        self.assertEqual(self.call('restore_artifact',token=runner,revision_id=snap)['revision_id'],snap)
        other = self.upload()
        self.deny('scope_denied','restore_artifact',token=runner,revision_id=other)
        self.deny('scope_denied','list_artifact_files',token=runner,revision_id=other)
        self.deny('scope_denied','capture_artifact',token=runner,files={},
                  assembled_files={'x':[{'revision_id':other,'path':'config.py'}]})
        mine = self.call('capture_artifact',files={'result':'YQ=='},token=runner)['revision_id']
        self.assertEqual(self.call('restore_artifact',token=runner,revision_id=mine)['files'],{'result':'YQ=='})

    def test_foreign_and_ambiguous_sources_are_never_composed(self):
        other = self.call('save_project',name='Other',description='Unrelated')['id']
        foreign = self.submit('code','1',None,project_id=other,token=self.token)
        inputs = self.args['inputs']
        for mount in ['cad','CAD','../outside','x/y','.git','CON']:
            rows = [inputs[0],dict(mount=mount,revision_id=inputs[1]['revision_id'])]
            self.deny('invalid_input','compose_tool_inputs',token=self.app,**{**self.args,'inputs':rows})
        self.deny('scope_denied','compose_tool_inputs',token=self.app,**{**self.args,
                  'inputs':[dict(mount='code',revision_id=foreign['id'])]})
        self.deny('scope_denied','compose_tool_inputs',token=self.app,**{**self.args,'project_id':other})
        bundle = self.call('compose_tool_inputs',token=self.app,**self.args)
        self.deny('scope_denied','get_tool_inputs',project_id=other,snapshot=bundle['snapshot'])
        self.deny('scope_denied','create_product_session',snapshot=bundle['snapshot'],**{**self.open,'project_id':other})
        self.deny('unauthorized','compose_tool_inputs',token=self.agent,**self.args)
        self.assertTrue(self.call('replay')['matched'])

    def test_external_baseline_survives_candidate_and_restart(self):
        from gantry.service import Service
        snap = self.call('compose_tool_inputs',token=self.app,**self.args)['snapshot']
        base = self.configure(snap)
        work = self.call('begin_change',token=self.agent,state_id=base,title='Fix',
            purpose='Adjust input',assignee='worker',write_scope=['code/input.txt'],
            dependencies=['cad/input.txt','electrical/input.txt'])
        files = self.call('restore_artifact',revision_id=snap)['files']
        files['code/input.txt'] = 'MTIz'
        model = self.call('capture_artifact',files=files)['revision_id']
        change = self.call('checkpoint_change',token=self.agent,change_id=work['id'],version=work['version'],
            snapshot=model,summary='Update',rationale='Align',unfinished=['Integration'],
            work_status='working',capture=dict(scope='Saved files',missing=[]))['state']
        self.submit('electrical','2','1')
        self.service = Service(self.directory)
        details = self.call('get_engineering_context',state_id=change['id'],token=self.agent)
        self.assertTrue(details['tool_inputs']['blocked'])
        self.assertEqual(details['tool_inputs']['snapshot'],snap)
        self.assertNotEqual(details['snapshot'],snap)
        self.assertEqual(details['assessment']['change_count'],1)
        self.deny('stale_basis','create_product_session',state_id=change['id'],**self.open)
        self.deny('stale_basis','propose_state_adoption',state_id=change['id'],reason='Use this one')
        self.deny('stale_basis','select_development_state',state_id=change['id'],
                  version=details['delegation']['version'],reason='Investigate')

    def test_partial_brief_is_bounded_and_does_not_turn_omissions_into_empty_lists(self):
        from gantry.engineering_api import bounded_context
        from gantry.model import canonical
        brief = bounded_context({'state_id':'a','snapshot':'b','detail':{'state_id':'a'},
             'constraints':['Large' * 18000], 'requirements':['画' * 40000], 'summary':'Small',
             'tool_inputs':{'blocked':True,'inputs':[]}, 'status':{'verification':'unknown'}})
        self.assertLessEqual(len(canonical(brief).encode()),96*1024)
        self.assertTrue(brief['partial'])
        self.assertIn('requirements',brief['omitted'])
        self.assertNotIn('requirements',brief)
        self.assertTrue(brief['tool_inputs']['blocked'])
        self.assertEqual(brief['detail']['state_id'],'a')
