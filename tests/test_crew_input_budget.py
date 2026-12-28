import unittest
import json
from gantry.model import canonical, digest, Fault
import test_bot_bounded_context as fixtures


class ActionInputBudgetTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.BotBoundedContextTests(); self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def test_final_prompt_includes_overhead_and_retains_contract(self):
        from gantry.crew_runtime import action_input
        f = self.fixture
        f.full['task']['completion'] = ['Required: ' + 'x' * 370000]
        last = {str(i): 'e' * 7000 for i in range(13)}
        result = action_input(f.full, f.workspace, {}, last, 2)
        self.assertLessEqual(len(canonical(result).encode()), 480000)
        self.assertEqual(result['task']['completion'], f.full['task']['completion'])
        self.assertEqual(result['last_result']['sha256'], digest(last))
        self.assertTrue(result['last_result']['truncated'])
        self.assertIn('get_bot_records', str(result['last_result']))

    def test_essential_config_is_not_silently_discarded(self):
        from gantry.crew_runtime import action_input
        f = self.fixture
        with self.assertRaises(Fault) as caught:
            action_input(f.full, f.workspace, {'local_tools': {'oversize': 'x'*490000}}, None, 0)
        self.assertEqual(caught.exception.code, 'context_limit')

    def test_public_tool_descriptions_validate_shape_and_omit_private_paths(self):
        from gantry.crew_runtime import action_input
        f = self.fixture
        with self.assertRaises(Fault) as caught:
            action_input(f.full, f.workspace, {'local_tools':{'invalid': 'not-a-command'}}, None, 0)
        self.assertEqual(caught.exception.code, 'invalid_input')
        tool = {'argv':['/private/local/runner','--private-argument'], 'timeout_seconds':10}
        result = action_input(f.full, f.workspace, {'local_tools':{'bench':tool}}, None, 0)
        self.assertEqual(result['available_tools'], {'bench': {'timeout_seconds':10}})
        self.assertNotIn('/private/local/runner', canonical(result))
        self.assertNotIn('--private-argument', canonical(result))

    def test_real_worker_budgets_large_previous_receipt_before_inference(self):
        import test_bot_development as worker_fixtures
        from gantry.bot_worker import environment_manifest
        c=worker_fixtures.BotDevelopmentTests(); original=c.artifact
        payload={str(i):'e'*7000 for i in range(13)}
        c.artifact=lambda files:original({**files,'observations.json':json.dumps(payload)})
        c.setUp(); self.addCleanup(c.tearDown)
        c.configs['designer']['agent_loop']=True
        c.owner.call('configure_bot_runtime',{'bot_id':'designer','version':1,'principal_id':'designer',
            'enabled':True,'environment':environment_manifest(c.configs['designer'])})
        c.task('designer',kind='report',write_scope=[],completion=['Required: '+'x'*370000])
        contexts=[]
        def infer(context,schema,directory):
            contexts.append(context)
            self.assertLessEqual(len(canonical(context).encode()),480000)
            if len(contexts)==1: action,args='inspect_json',{'path':'observations.json'}
            else:
                self.assertTrue(context['last_result']['truncated'])
                self.assertEqual(context['task']['completion'],['Required: '+'x'*370000])
                action,args='finish',c.answer(summary='Fixture budget checked')
            return {'output':{'action':action,'arguments_json':json.dumps(args),'rationale':'Fixture budget check'}}
        with c.worker('designer',infer) as worker: result=worker.tick()[0]
        self.assertEqual(result['task']['status'],'completed')
        self.assertEqual(len(contexts),2)

class ScopedInputTests(unittest.TestCase):
    def test_actor_sees_same_brief_once_and_can_follow_the_full_evidence_pointer(self):
        from gantry.crew_runtime import action_input
        fixture = fixtures.BotBoundedContextTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        source = fixture.full
        row = dict(check_id='height', source_state_id='older', decision='hold', decision_reasons=['scope_not_recorded'],
                   changes=[], status='unknown',inputs={'part.txt':'x'*64},limitations=['detailed-body'*5000])
        source['development']['measurement_plan'] = dict(target_state_id=source['development']['state']['id'],
                                                        items=[row],partial=False)
        output = action_input(source,fixture.workspace,{},None,0)
        self.assertFalse('detailed-body' in canonical(output))
        info = output['handoff']['measurements']
        self.assertEqual(info['items'][0]['decision'],'hold')
        self.assertEqual(info['sha256'],digest([row]))
        self.assertEqual(info['pointer'],'/development/measurement_plan/items')
        self.assertIn('detailed-body',canonical(source))
