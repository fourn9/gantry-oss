"""The local adapter uses only the saved project capability, including on retry."""
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from gantry.model import Fault
from gantry.project_connect import Project, connect, discover, disconnect
from gantry.project_mcp import dispatch, run
from gantry.project_sandbox import backend
from test_engineering_progress import scenario


class LocalCandidate(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        plan = scenario()
        plan['designs'][0]['responses']['right'] = ['t3']
        for name, content in {'a.txt': 'old', 'b.txt': 'old', 'control.txt': '1',
                              'plan.json': json.dumps(plan)}.items():
            (self.root/name).write_text(content)
        self.paths = ['a.txt', 'b.txt']
        script = ("from pathlib import Path; print('checked'); "
                  "raise SystemExit(int(Path('a.txt').read_text()!='new'))")
        self.cmd = {'bench': {'argv': [str(Path(sys.executable).resolve()), '-I', '-c', script],
                              'timeout_seconds': 10}}

    def open(self, forecast=False, record=False):
        args = {'mode': 'record-only'} if record else {'write_paths': self.paths, 'commands': self.cmd}
        if forecast:
            args['delegation'] = {**discover(self.root, **args)[0]['delegation'], 'progress_path': 'plan.json'}
        connect(self.root, confirm=lambda value: True, **args)
        self.project = Project(self.root)

    def work(self):
        return dispatch(self.project, 'project_work', {'paths': self.paths})

    def intent(self, key='job', saved=False):
        a = dict(paths=self.paths, work_basis=self.work()['work_basis'],
                 rationale='Test the selected draft', command='bench', request_id=key)
        if not saved:
            a['edits'] = [{'path': p, 'content': 'new'} for p in self.paths]
        return a

    def prepare(self, args):
        return dispatch(self.project, 'project_prepare_candidate', args)

    def test_real_stdio_context_and_authority(self):
        self.open(forecast=True)
        stream = [{'id': 1, 'method': 'initialize'}, {'method': 'notifications/initialized'},
                  {'id': 2, 'method': 'tools/list'}, {'id': 3, 'method': 'tools/call', 'params': {
                      'name': 'project_work', 'arguments': {'paths': self.paths}}}]
        buf = io.StringIO(''.join(json.dumps({'jsonrpc': '2.0', **v})+'\n' for v in stream))
        with patch('sys.stdin', buf), patch('sys.stdout', new_callable=io.StringIO) as out:
            run(self.root)
        _, listing, result = map(json.loads, out.getvalue().splitlines())
        tools = {t['name']: t for t in listing['result']['tools']}
        self.assertTrue(tools['project_work']['annotations']['readOnlyHint'])
        self.assertFalse(tools['project_prepare_candidate']['annotations']['readOnlyHint'])
        work = json.loads(result['result']['content'][0]['text'])
        self.assertEqual(work['inputs'], dict.fromkeys(self.paths, 'old'))
        self.assertEqual(work['progress']['status'], 'conditional')
        self.assertEqual(work['commands'], ['bench'])
        self.assertNotIn('argv', json.dumps(work))
        self.assertEqual(work['work_basis'], self.work()['work_basis'])

    def test_no_partial_writes_on_invalid_input(self):
        self.open()
        good = self.intent()
        for change in [dict(command='shell'), dict(work_basis='0'*64),
                       dict(edits=[*good['edits'], dict(path='control.txt', content='X')]),
                       dict(paths=['a.txt', 'control.txt']), dict(paths=['a.txt', 'a.txt']),
                       dict(edits=good['edits']*2), dict(branch='ignored')]:
            with self.subTest(fields=list(change)), self.assertRaises(Fault):
                self.prepare({**good, **change})
        self.assertEqual((self.root/'a.txt').read_text(), 'old')
        self.assertEqual(self.project.context()['connection']['tests_used'], 0)

    def test_no_authority_for_record_only(self):
        self.open(record=True)
        with self.assertRaises(Fault):
            self.work()

    def test_dirty_or_unsatisfied_plan_no_execution(self):
        (self.root/'plan.json').write_text(json.dumps({**scenario(), 'complete': False}))
        self.open(forecast=True)
        self.assertEqual(self.work()['actions'], [])
        with self.assertRaises(Fault):
            self.prepare(self.intent())
        (self.root/'control.txt').write_text('changed')
        with self.assertRaises(Fault):
            self.work()

    @unittest.skipUnless(backend() != 'unavailable', 'sandbox missing')
    def test_checkpoint_and_local_observation_exactly_once(self):
        self.open(forecast=True)
        old = self.work()
        intent = self.intent()
        result = self.prepare(intent)
        self.assertEqual(result, self.prepare(intent))
        self.assertEqual(result['check']['status'], 'completed')
        self.assertFalse(result['formal_adoption'])
        self.assertFalse(result['verified'])
        self.assertEqual(result['state_id'], self.work()['state_id'])
        self.assertNotEqual(old['state_id'], result['state_id'])
        self.assertIn('checked', result['check']['output'])
        self.assertEqual(result['check']['scope'], 'command_exit_only')
        self.assertEqual(self.project.context()['connection']['tests_used'], 1)
        self.assertEqual((self.root/'b.txt').read_text(), 'new')
        with self.assertRaises(Fault):
            self.prepare(dict(intent, rationale='changed'))
        with self.assertRaises(Fault):
            self.prepare(dict(intent, request_id='late'))
        (self.root/'a.txt').write_text('later')
        with self.assertRaises(Fault):
            self.prepare(intent)
        disconnect(self.root)
        with self.assertRaises(Fault):
            self.prepare(intent)

    @unittest.skipIf(backend() == 'unavailable', 'sandbox missing')
    def test_check_saved_keeps_failed_evidence(self):
        self.open()
        old = self.work()
        args = self.intent(saved=True)
        result = dispatch(self.project, 'project_check_saved', args)
        self.assertEqual(result['check']['status'], 'failed')
        self.assertFalse(result['verified'])
        self.assertEqual(result['state_id'], old['state_id'])
        self.assertEqual(self.project.context()['connection']['tests_used'], 1)

    def test_interruption_replay_does_not_execute_again(self):
        self.open()
        args = self.intent()
        with patch('gantry.project_connect.execute', side_effect=OSError('interrupted')) as call:
            with self.assertRaises(OSError):
                self.prepare(args)
            with self.assertRaises(Fault) as err:
                self.prepare(args)
            self.assertEqual(err.exception.code, 'operation_uncertain')
            self.assertEqual(call.call_count, 1)
        self.assertEqual(self.work()['inputs']['a.txt'], 'new')

    def test_scope_enforced_before_and_after_planning(self):
        self.paths.append('plan.json')
        with self.assertRaises(Fault):
            self.open(forecast=True)
        self.paths.pop()
        self.paths.append('control.txt')
        self.open(forecast=True)
        self.assertEqual(self.work()['progress']['status'], 'mutable_premises')
        self.assertEqual(self.work()['actions'], [])

    def test_prefix_allows_only_saved_check_and_never_implies_approval(self):
        (self.root/'plan.json').write_text(json.dumps(scenario()))
        self.open(forecast=True)
        work = self.work()
        self.assertEqual(work['actions'], ['project_check_saved'])
        self.assertEqual(work['progress']['status'], 'prefix_only')
        with self.assertRaises(Fault):
            self.prepare(self.intent())

    def test_second_edit_conflict_preserves_user_edits(self):
        self.open()
        real = self.project._operate_locked
        def race(action, a, key, **kwargs):
            if action == 'edit' and a['path'] == 'b.txt':
                (self.root/'b.txt').write_text('owner')
            return real(action, a, key, **kwargs)
        with patch.object(self.project, '_operate_locked', race), self.assertRaises(Fault):
            self.prepare(self.intent())
        self.assertEqual((self.root/'a.txt').read_text(), 'old')
        self.assertEqual((self.root/'b.txt').read_text(), 'owner')
        self.assertEqual(self.project.context()['connection']['tests_used'], 0)

    def test_refuse_move_between_save_and_test(self):
        self.open()
        real = self.project._operate_locked
        def race(action, a, key, **kwargs):
            if action == 'test':
                (self.root/'b.txt').write_text('owner')
            return real(action, a, key, **kwargs)
        with patch.object(self.project, '_operate_locked', race), self.assertRaises(Fault):
            self.prepare(self.intent())
        self.assertEqual((self.root/'b.txt').read_text(), 'owner')
        self.assertEqual(self.project.context()['connection']['tests_used'], 0)

    def test_timeout_is_not_a_pass_even_for_zero_exit(self):
        self.open()
        observed = dict(exit_code=0, reason='timeout', seconds=20, sandbox='test', output='0'*9000)
        with patch('gantry.project_connect.execute', return_value=observed):
            row = self.prepare(self.intent())
        self.assertEqual(row['check']['status'], 'incomplete')
        self.assertTrue(row['check']['truncated'])
        self.assertLess(len(row['check']['output']), len(observed['output']))

    def test_unchanged_recheck_avoids_repeating_content_and_detects_dirty_input(self):
        self.open(forecast=True)
        original = self.work()
        args = dict(paths=self.paths, if_work_basis=original['work_basis'])
        same = dispatch(self.project, 'project_work', args)
        self.assertEqual(same, dict(state_id=original['state_id'], work_basis=original['work_basis'],
                                    unchanged=True, formal_adoption=False))
        (self.root/'a.txt').write_text('different')
        with self.assertRaises(Fault):
            dispatch(self.project, 'project_work', args)
