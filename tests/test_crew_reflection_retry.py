"""Only an explicitly opted-in, stopped monthly reflection can start again."""
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from gantry.model import Fault
from gantry.runner import persist
import test_crew_runtime as fixtures


class ReflectionRetryTests(unittest.TestCase):
    def setUp(self):
        self.c = fixtures.CrewRuntimeTests()
        self.c.setUp()
        self.addCleanup(self.c.tearDown)
        self.calls = []
        self.fail_twice = False

    def infer(self, ctx, schema, directory):
        operation = ctx.get('operation')
        self.calls.append(operation or 'action')
        if operation == 'reflect_on_experience':
            root = Path(directory)
            self.root = root
            if self.calls.count(operation) == 1 or self.fail_twice:
                root.mkdir(parents=True, exist_ok=True)
                persist(root/'inference.json', {'phase':'failed','pid':99999999,
                    'context':ctx,'schema':schema,'code':'provider_rate_limited',
                    'failures':self.calls.count(operation),'failed_at':100,'retry_at':160})
                (root/'events.jsonl').write_text('{"type":"turn.failed","error":{"status":429}}\n')
                raise Fault('provider_rate_limited', 'Temporary 429')
            self.assertEqual(json.loads((root/'inference.json').read_text())['phase'],'retry_ready')
            return {'output': {'lessons':[], 'feedback':[], 'unknowns':['Fixture only']}}
        self.assertIsNone(operation)
        return self.c.action('finish', self.c.answer())

    def start(self, enabled=True):
        extra = {'recovery_policy':{'max_attempts':1, 'cooldown_seconds':10}} if enabled else {}
        self.c.enable_loop('designer', backend='codex_subscription',experience_learning=True,
                           learning_mode='selective',**extra)
        self.task = self.c.task('designer')
        result = self.tick(100)
        self.assertEqual(result[0]['task']['status'], 'completed')
        self.assertEqual(result[1]['reason'],'provider_rate_limited')
        self.reflection = result[1]['reflection_id']

    def tick(self, when):
        with patch('time.time', return_value=when):
            with self.c.worker('designer',self.infer) as w:
                return w.tick()

    def test_idle_recovery_waits_for_backoff_and_retains_report_on_restart(self):
        self.start()
        self.tick(159)
        self.assertEqual(self.calls,['action','reflect_on_experience'])
        self.tick(160)
        self.tick(310)
        self.assertEqual(self.calls,['action','reflect_on_experience','reflect_on_experience'])
        cur = self.c.clients['designer'].call('get_bot_reflection', {'reflection_id':self.reflection})
        self.assertEqual(cur['status'],'completed')
        actual = self.c.owner.call('get_bot_task',{'task_id':self.task['id']})
        self.assertEqual(len(actual['task']['reports']),1)
        self.assertTrue(self.c.owner.call('replay')['matched'])

    def test_retry_cap_survives_reconnects(self):
        self.fail_twice = True
        self.start()
        for when in [160, 201, 400]:
            self.tick(when)
        self.assertEqual(self.calls,['action','reflect_on_experience','reflect_on_experience'])

    def test_no_recovery_without_opt_in(self):
        self.start(enabled=False)
        self.tick(300)
        self.assertEqual(self.calls,['action','reflect_on_experience'])

    def test_late_answer_must_not_be_retried(self):
        self.start()
        (self.root/'answer.json').write_text('response')
        self.tick(300)
        self.assertEqual(self.calls,['action','reflect_on_experience'])

    def test_live_process_and_foreign_directory_cannot_resume(self):
        import os
        self.start()
        state = json.loads((self.root/'inference.json').read_text())
        persist(self.root/'inference.json', {**state, 'pid':os.getpid()})
        self.tick(300)
        persist(self.root/'inference.json', state)
        (self.root/'recoveries').symlink_to(self.root.parent)
        self.tick(400)
        self.assertEqual(self.calls,['action','reflect_on_experience'])

    def test_environment_change_keeps_original_answer_free_reflection_held(self):
        from gantry.bot_worker import environment_manifest
        self.start()
        runtime = self.c.owner.call('get_persistent_bot', {'bot_id':'designer'})['runtime']
        config = self.c.configs['designer']
        config['environment_definition'] = 'changed integration'
        self.c.owner.call('configure_bot_runtime', {'bot_id':'designer', 'version':runtime['version'],
            'principal_id':'designer','enabled':True,'environment':environment_manifest(config)})
        self.tick(300)
        self.assertEqual(self.calls,['action','reflect_on_experience'])

    def test_subscription_limit_cannot_be_retried_as_429(self):
        self.start()
        (self.root/'events.jsonl').write_text(json.dumps({'type':'turn.failed',
            'error':{'message':"You've hit your usage limit."}})+'\n')
        self.tick(300)
        self.assertEqual(self.calls,['action','reflect_on_experience'])
