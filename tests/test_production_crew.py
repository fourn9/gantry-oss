"""Exercise the real Crew loop with scripted reasoning and two authentication boundaries."""
import json

from gantry.bot_worker import BotWorker, environment_manifest
from test_bots import profile
from test_development import LocalClient
import test_production as fixture


class CrewCase(fixture.CaseFixtures):
    def test_authorized_case_context_and_model_chosen_action(self):
        lesson = self.resolve('12')
        self.prepare('36',bad=False)
        event = self.prepare('37')
        report = self.call('get_signal',signal_id=event['signal_id'])
        self.assertEqual(report['production']['failures'][0]['matched_lessons'][0]['id'],lesson['id'])
        self.assertTrue(report['production']['failures'][0]['matched_lessons'][0]['available_at_failure'])
        bundle = self.call('create_product_session',project_id=self.pid,title='Find camera mismatch',
            goal='Identify matching profile',snapshot=self.upload(),signal_id=event['signal_id'],
            source_revision=report['revision_id'],incident_basis=report['incident']['basis_id'])
        session = bundle['session']
        sid = session['id']
        token,_ = self.member('tester','agent-bot')
        self.call('configure_development', session_id=sid,version=session['version'],mode='execute',
                  actors=['admin','tester'],write_scope=['config.py'],recipes={},max_executions=None,
                  timeout_seconds=60,max_parallel=2,reason='Isolated incident investigation')
        self.call('configure_organization',organization_id='team',version=0,name='Quality',profile=profile(),
                  enabled=True,share_reflections=True)
        self.call('configure_bot',bot_id='qa',organization_id='team',version=0,name='QA',parent_bot_id=None,
                  profile=profile(),enabled=True)
        self.call('configure_bot_project',session_id=sid,organization_id='team',version=0,goal='Investigate',
                  lead_bot_id='qa', acceptance=['Return evidence'],enabled=True)
        self.call('bind_development_bot',session_id=sid,bot_id='qa',principal_id='tester',version=0,
                  write_scope=['config.py'],can_assign=True,can_integrate=True,enabled=True)
        config = dict(bot_id='qa',name='QA',backend='external_agent',workflow='bot_development',agent_loop=True,
                      environment_definition='local scripted bridge',tools=['local files'])
        self.call('configure_bot_runtime',bot_id='qa',version=0,principal_id='tester',enabled=True,
                  environment=environment_manifest(config))
        task = self.call('assign_bot_task',session_id=sid,bot_id='qa',state_id=bundle['state']['id'],
                 kind='plan',title='Investigate',completion=['Report'],write_scope=['config.py'],dependencies=[],after_tasks=[])
        captured = []
        def choose(ctx, schema, directory):
            captured.append(ctx)
            evidence = ctx['production']
            fault = evidence['failures'][0]
            if len(captured)==1:
                self.assertIn('unit_action',ctx['action_schemas'])
                op, args = 'unit_action',dict(project_id=evidence['project_id'],unit=evidence['unit'],
                    failure_id=evidence['failure_id'],check_id=fault['check_id'],expected_head=evidence['head'],
                    hypothesis='Possible configuration mismatch',action='Compare profiles',
                    lesson_id=fault['matched_lessons'][0]['id'])
            else:
                op,args='finish',dict(summary='Proposed profile comparison',rationale='Prior repair',
                    status='completed',unverified=['Physical operation'],edits=[],assignments=[],integrate_changes=[])
            return dict(output=dict(action=op,arguments_json=json.dumps(args),rationale='Test inference'))
        with BotWorker(LocalClient(self.service,token),config,self.directory.parent/'workers',choose) as worker:
            completed = worker.tick()[0]
        self.assertEqual(completed['task']['status'],'completed')
        result = captured[-1]['last_result']
        self.assertEqual(result['bot_id'],'qa')
        self.assertEqual(result['task_id'],task['id'])
        self.assertEqual(result['lesson_id'],lesson['id'])
        self.assertEqual(self.read('37')['checks']['detect']['decision'],'rerun')
        self.assertTrue(self.call('replay')['matched'])
