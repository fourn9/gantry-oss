"""Scoped, real API contracts. Local HTTP exercise in test_production_http."""
import base64
import secrets
import sys

from gantry.model import digest
from gantry.service import Service, token_hash
import test_production as fixture


class Engineering(fixture.Line):
    def setUp(self):
        super().setUp()
        self.call('configure_production', **self.policy)
        failure = self.prepare('37')
        self.agent, _ = self.member('worker','agent-engineering')
        self.bundle = self.call('create_product_session', project_id=self.pid, title='Check configuration',
            goal='Port B profile', snapshot=self.upload(), signal_id=failure['signal_id'])
        self.base = self.bundle['state']['id']
        session = self.bundle['session']
        self.recipe = dict(argv=[sys.executable,'-I','-c','print(1)'], timeout_seconds=10)
        self.config = dict(session_id=session['id'],version=session['version'],mode='execute',
            actors=['admin','worker'], write_scope=['config.py','verdict.json'],recipes={'check':digest(self.recipe)},
            max_executions=None,timeout_seconds=10,max_parallel=1,reason='Customer check')
        self.session = self.call('configure_development', **self.config)

    def test_scope_checks_and_impact(self):
        info = self.call('get_engineering_context', state_id=self.base, token=self.agent)
        self.assertEqual(info['state_id'],self.base)
        self.assertTrue(info['selected'])
        self.assertEqual(info['production']['unit'],'37')
        self.assertEqual(info['status']['verification'],'unverified')
        self.assertEqual(info['delegation']['recipes'],self.config['recipes'])
        self.assertNotIn('manifest',info)
        self.assertNotIn('diffs',info)
        self.assertIsNone(info['assessment'])
        self.assertEqual(info['project_id'],self.pid)
        self.assertIn('items',info['measurement_plan'])
        other, _ = self.member('other','agent-engineering')
        self.deny('unauthorized','get_engineering_context',token=other,state_id=self.base)
        self.deny('unauthorized','record_production_event',token=self.agent,**self.event('bad','assembly'))
        args = dict(state_id=self.base,recipe='check',recipe_hash=digest(self.recipe),
                    verdict_file='verdict.json',title='Camera regression',acceptance='Correct selection',
                    rationale='Prior failure',token=self.agent)
        self.deny('stale_basis','request_engineering_check',**{**args,'recipe_hash':'1'*64})
        self.deny('scope_denied','request_engineering_check',**{**args,'verdict_file':'config.py'})
        req = self.call('request_engineering_check', **args)
        self.assertEqual(req['status'],'proposed')
        self.assertEqual(req['input_state'],self.base)
        self.assertTrue(self.call('check_execution',contract_id=req['id'])['allowed'])
        self.deny('unauthorized','start_execution',token=self.agent,contract_id=req['id'],version=1)
        change = self.call('begin_change',token=self.agent,state_id=self.base,title='Update',
            purpose='Selection',assignee='worker', write_scope=['config.py'],dependencies=['config.py'])
        snapshot = self.call('capture_artifact',token=self.agent,files={
            'config.py':base64.b64encode(b'version = 2').decode()})['revision_id']
        updated = self.call('checkpoint_change',token=self.agent,change_id=change['id'],version=change['version'],
            snapshot=snapshot,summary='Update',rationale='Compare',unfinished=['Physical checks'],
            work_status='working',capture=dict(scope='saved files',missing=[]))['state']
        info = self.call('get_engineering_context',state_id=updated['id'],token=self.agent)
        self.assertFalse(info['selected'])
        self.assertEqual(info['assessment']['baseline_state_id'],self.base)
        self.assertEqual(info['assessment']['change_count'],1)
        self.assertIn('requirements_unlinked',info['assessment']['gaps'])
        self.deny('stale_basis','request_engineering_check',**{**args,'state_id':updated['id']})
        self.assertTrue(self.call('replay')['matched'])


class Platform(fixture.Line):
    def delegate(self, projects, name='bridge'):
        token = secrets.token_hex(32)
        req = dict(member_id=name, ledger_id=self.call('workspace_members')['ledger_id'], token_hash=token_hash(token),
                   role='service-platform', zones=['root'], project_ids=projects, valid_until=self.service.clock()+60000)
        receipt = self.call('grant_workspace_member',request=req,fingerprint=digest(req),sessions=[],reason='Cell only')
        return token, receipt['revision_id']

    def test_cursor_delivery_and_project_isolation(self):
        other = self.call('save_project', name='Another',description='Other customer application')['id']
        app, revision = self.delegate([self.pid])
        first = self.call('project_events',project_id=self.pid,token=app,limit=1)
        self.assertEqual(first['items'][0]['command'],'save_project')
        self.call('configure_production',**self.policy)
        event = self.prepare('37')
        actual = self.call('get_production_observation',project_id=self.pid,observation_id=event['observation_id'],token=app)
        self.assertEqual(actual['unit'],'37')
        self.service = Service(self.directory)
        batch = self.call('project_events',token=app,project_id=self.pid,after=first['cursor'])
        self.assertEqual([x['command'] for x in batch['items']],['configure_integration','configure_production']+
                         ['record_production_event']*3)
        self.assertEqual(batch['items'][-1]['production']['reference'],event['observation_id'])
        self.assertEqual(self.call('project_events',token=app,project_id=self.pid,after=batch['cursor'])['items'],[])
        self.deny('scope_denied','project_events',token=app,project_id=other)
        self.deny('scope_denied','get_production_observation',project_id=other,observation_id=event['observation_id'])
        self.deny('scope_denied','get_production_unit',project_id=other,unit='37',token=app)
        self.deny('unauthorized','workspace_members',token=app)
        self.deny('unauthorized','record_production_event',token=app,**self.event('bad','assembly'))
        self.call('revoke_workspace_member',member_id='bridge',expected_revision=revision,reason='Finished')
        self.deny('unauthorized','project_events',token=app,project_id=self.pid)
        self.assertTrue(self.call('replay')['matched'])

    def test_original_tool_revision_and_conflicting_updates(self):
        token,_ = self.delegate([self.pid])
        args = dict(project_id=self.pid,source='fixture-db',object_id='profile-B',
                    revision='r1',expected_revision=None,category='code',summary='Native export',
                    files={'selector.cfg':base64.b64encode(b'camera=B').decode()},token=token)
        row = self.call('submit_tool_revision',**args)
        self.assertEqual(row['revision'],'r1')
        self.assertEqual(row['snapshot'],self.call('submit_tool_revision',**args)['snapshot'])
        for patch in (dict(summary='Changed'),dict(files={'selector.cfg':'YQ=='})):
            self.deny('conflict','submit_tool_revision',**{**args,**patch})
        args['revision']='r2'
        self.deny('stale_basis','submit_tool_revision',**args)
        next_rev = self.call('submit_tool_revision',**{**args,'expected_revision':'r1'})
        self.assertEqual(self.call('get_tool_revision',project_id=self.pid,source='fixture-db',
                         object_id='profile-B',token=token)['id'],next_rev['id'])
        self.assertEqual(self.call('get_tool_revision',project_id=self.pid,source='fixture-db',
                         object_id='profile-B',revision='r1',token=token)['id'],row['id'])
        self.assertEqual(self.call('submit_tool_revision',**{**args,'revision':'r1'})['id'],row['id'])
        self.deny('credential_detected','submit_tool_revision',**{**args,'revision':'r3','expected_revision':'r2',
                    'files':{'.env':'YQ=='}})
        self.deny('unauthorized','restore_artifact',token=token,revision_id=row['snapshot'])
        rows = self.call('project_events',project_id=self.pid,token=token)['items']
        self.assertEqual(sum(r['command']=='submit_tool_revision' for r in rows),2)
        self.assertTrue(self.call('replay')['matched'])

class ProductionNavigation(fixture.CaseFixtures):
    def test_project_source_investigation_and_followup(self):
        self.assertEqual(self.call('studio_overview')['projects'][0]['production_version'],1)
        self.prepare('36',bad=False)
        self.resolve('12')
        first = self.prepare('37')
        action = self.action('37')
        self.assertEqual(self.case('37')['actions'][0]['id'], action['id'])
        source = self.call('get_signal',signal_id=first['signal_id'])
        self.assertEqual(source['production']['failures'][0]['signal_id'],first['signal_id'])
        self.assertEqual(source['production']['target_differences']['configuration']['after'],'1.4')
        self.assertEqual(source['production']['stations'][0]['id'],'bench')
        item = self.call('create_product_session',project_id=self.pid,signal_id=first['signal_id'],snapshot=self.upload(),
            title='Incident',goal='Find cause')
        self.call('confirm_unit_resolution',**self.repair('37',action['id']))
        current = self.call('session_details',session_id=item['session']['id'])['production']
        self.assertTrue(current['historical'])
        self.assertEqual(current['failure_id'],first['observation_id'])
        self.assertEqual(current['head'],self.heads['37'])
        self.assertTrue(current['failures'][0]['cause_confirmed'])
        self.assertEqual(self.read('37')['latest_failures'][0]['signal_id'],first['signal_id'])
        self.assertFalse(self.read('37')['latest_failures'][0]['outstanding'])
        self.assertTrue(self.case('37')['historical'])
        timeline = self.call('production_timeline',project_id=self.pid,unit='37',limit=1)
        self.assertEqual(timeline['head'], self.heads['37'])
        self.assertEqual(timeline['current_policy_id'], self.read('37')['current_policy_id'])
        summary = self.call('find_production_units',project_id=self.pid,match={})
        self.assertEqual(next(u for u in summary['items'] if u['unit']=='37')['outstanding_checks'],1)
