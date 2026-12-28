"""A digital proposal can be checked without committing to a future configuration."""
import copy
import hashlib
import json
import unittest
from unittest.mock import patch

from gantry import crew_progress
from gantry.model import Fault
import test_crew_progress as worker
import test_engineering_progress as engineering


PATH = 'progress.json'
ACTION = 'request_saved_check'
QUESTION = {'verify_with': 'designer', 'question': 'Check this saved proposal. Keep the build open.'}


class SavedCheckTests(unittest.TestCase):
    def setUp(self):
        p = self.p = worker.Progress()
        self.addCleanup(p.doCleanups)
        fixture = worker.cases.CrewToolEvidenceTests
        original = fixture.artifact

        def artifact(obj, files):
            obj.check['inputs'].append(PATH)
            obj.plan['components'][0]['paths'].append(PATH)
            return original(obj, {**files, PATH: json.dumps(engineering.scenario())})
        with patch.object(fixture, 'artifact', artifact):
            p.setUp()
        self.c = p.c
        p.configure('mechanical', {'planning_path': PATH})
        p.configure('designer', p.policy)
        self.task = self.c.task('mechanical', write_scope=self.c.tool_scope, submission_checks=worker.CHECKS,
                                dependencies=['mechanical.txt', 'control.txt', PATH, worker.PLAN])
        self.views = []

    def edit_and_ask(self, ctx, schema, _):
        self.views.append(ctx)
        self.assertEqual(ctx['work_progress']['status'], 'prefix_only')
        self.assertNotIn('prepare_candidate', ctx['action_schemas'])
        if len(self.views) == 1:
            self.assertNotIn(ACTION, ctx['action_schemas'])
            return self.c.action('edit', {'path': 'mechanical.txt', 'content': '2',
                                           'expected_hash': hashlib.sha256(b'1').hexdigest()})
        if len(self.views) == 2:
            self.assertIn(ACTION, ctx['action_schemas'])
            self.assertIn(ACTION, schema['properties']['action']['enum'])
            return self.c.action(ACTION, QUESTION)
        return self.c.action('finish', self.c.answer(status='blocked'))

    def test_check_saved_bytes_and_submit_separately(self):
        parent = self.p.tick('mechanical', self.edit_and_ask)
        self.assertEqual(parent['status'], 'waiting')
        self.assertEqual(len(self.views), 2)
        child_id, = parent['children']
        self.assertNotIn('verified_submission', parent)
        child = self.c.owner.call('get_bot_task', {'task_id': child_id})['task']
        self.assertEqual(child['state_id'], self.views[1]['task']['output_state'])
        self.assertEqual(child['state_id'], parent['output_state'])
        self.assertEqual(child['write_scope'], ['stress.json'])
        self.assertEqual(child['measurement_request']['plan']['sha256'], self.p.plan_hash)
        self.assertEqual(child['completion'], [QUESTION['question']])
        log = self.c.owner.call('get_bot_task', {'task_id': parent['id']})['actions']
        self.assertEqual([a['kind'] for a in log].count('edit'), 1)
        intent, = [a['details'] for a in log if a['kind'] == ACTION]
        self.assertEqual(intent['workspace_after'], intent['workspace_before'])
        self.assertEqual(intent['result']['steps'], 0)

        def review(ctx, *_):
            self.assertEqual(ctx['files']['mechanical.txt'], '2')
            self.assertEqual(ctx['last_result']['evidence_publication']['checks'][0]['status'], 'pass')
            return self.c.action('finish', self.c.answer())
        self.p.tick('designer', review)

        def submit(ctx, *_):
            self.assertNotIn(ACTION, ctx['action_schemas'])
            self.assertTrue(ctx['submission_review']['returns'][0]['evidence_matches'])
            return self.c.action('finish', self.c.answer(verification_task_id=child_id))
        received = self.p.tick('mechanical', submit)
        self.assertFalse(received['verified_submission']['formal_adoption'])
        self.assertEqual(received['id'], parent['id'])
        self.assertTrue(self.c.owner.call('replay')['matched'])

    def test_objection_cancels_pending_dispatch(self):
        call = self.c.clients['mechanical'].call

        def intercept(op, args=None, key=None):
            result = call(op, args, key)
            if op == 'record_bot_action' and args['kind'] == ACTION:
                self.c.clients['control'].call('send_bot_message', {'task_id': args['task_id'],
                    'from_bot_id': 'control', 'kind': 'objection', 'blocking': True,
                    'body': 'Wait for a new observation', 'evidence': [self.c.base['id']]})
            return result
        self.c.clients['mechanical'].call = intercept
        parent = self.p.tick('mechanical', self.edit_and_ask)
        self.assertEqual(parent['status'], 'blocked')
        self.assertFalse(parent['children'])
        self.assertNotIn(ACTION, self.views[-1]['action_schemas'])
        self.assertEqual(self.views[-1]['last_result']['error'], 'stale_basis')

    def test_invalid_request_never_changes_the_saved_candidate_or_verifier(self):
        def choose(ctx, schema, target):
            wanted = self.edit_and_ask(ctx, schema, target)
            if len(self.views) in (2, 3, 4):
                extra = ({'edits': [{'path': 'mechanical.txt', 'content': '3'}]},
                         {'verify_with': 'mechanical'}, {'state_id': self.c.base['id']})[len(self.views)-2]
                return self.c.action(ACTION, {**QUESTION, **extra})
            return wanted
        parent = self.p.tick('mechanical', choose)
        self.assertEqual(parent['status'], 'blocked')
        self.assertFalse(parent['children'])
        self.assertEqual(self.views[-1]['files']['mechanical.txt'], '2')
        self.assertEqual([c['last_result']['error'] for c in self.views[2:]],
                         ['invalid_input', 'scope_denied', 'invalid_input'])

    def test_lost_dispatch_ack_replays_once_without_model_or_new_child(self):
        client, parent_id = self.c.clients['mechanical'], self.task['id']
        lost = []

        class DropReply:
            def call(self, name, args=None, key=None):
                result = client.call(name, args, key)
                if name == 'finish_bot_task' and not lost:
                    lost.append(args['dispatch_only'])
                    raise OSError('Lost dispatch acknowledgement')
                return result

        proxy = DropReply()
        with self.c.worker('mechanical', self.edit_and_ask, proxy) as w:
            self.assertEqual(w.tick()[0]['status'], 'held')
        with self.c.worker('mechanical', self.edit_and_ask, proxy) as w:
            parent = w.recover(parent_id, 'Previous worker closed, reconcile saved receipts')['task']
        self.assertEqual(lost, [True])
        self.assertEqual(len(self.views), 2)
        self.assertEqual(len(parent['children']), 1)
        self.assertEqual(parent['status'], 'waiting')
        self.assertTrue(self.c.owner.call('replay')['matched'])

    def test_guard_pins_progress_files_dependencies_lease_and_recipient(self):
        prepare = crew_progress.prepare
        checked = []

        def challenge(full, shown, workspace, args, **opts):
            plan = prepare(full, shown, workspace, args, **opts)
            self.assertTrue(plan['check_only'])
            self.assertFalse(plan['edits'])
            self.assertIsNotNone(crew_progress.resume(plan, full))
            self.assertIsNone(crew_progress.resume({**plan, 'edits': [{'edit': {}}]}, full))
            for field in ('output_state', 'id', 'attempt', 'discussion_version', 'dependency_hashes'):
                altered = copy.deepcopy(shown)
                altered['task'].pop(field)
                with self.subTest(missing=field), self.assertRaises(Fault):
                    prepare(full, altered, workspace, args, **opts)
            no_preview = {**shown, 'files': {}}
            with self.assertRaises(Fault):
                prepare(full, no_preview, workspace, args, **opts)
            for path in ['mechanical.txt', 'control.txt', PATH, worker.PLAN]:
                bad = copy.deepcopy(full)
                del bad['task']['dependency_hashes'][path]
                view = {**shown, 'task': bad['task'], 'action_schemas': {}}
                crew_progress.offer(view, bad, workspace)
                self.assertNotIn(ACTION, view['action_schemas'])
                self.assertIsNone(crew_progress.resume(plan, bad))
                with self.assertRaises(Fault):
                    prepare(bad, {**shown, 'task': bad['task']}, workspace, args, **opts)
            version = full['task']['output_state']
            for fields in ({'children': [{'state_id': version, 'status': 'completed'}]},
                           {'production': {'run': 'active'}}, {'consultations': [{'status': 'open'}]},
                           {'replan_required': {'stale': True}}, {'team': []}):
                self.assertIsNone(crew_progress.resume(plan, {**full, **fields}))
            for field, val in (('attempt', 90), ('discussion_version', 12), ('write_scope', []),
                               ('submission_checks', {'independent': True, 'check_ids': ['other']})):
                bad = {**full, 'task': {**full['task'], field: val}}
                self.assertIsNone(crew_progress.resume(plan, bad))
            for row in full['team']:
                if row['binding']['bot_id'] != 'designer':
                    continue
                enabled = row['binding']['enabled']
                row['binding']['enabled'] = False
                self.assertIsNone(crew_progress.resume(plan, full))
                row['binding']['enabled'] = enabled
            for update in ({'status': 'stale_inputs'}, {'status': 'stale_requirements'},
                           {'status': 'common'}, {'status': 'incomplete'}, {'source': {}},
                           {'frontier': []}, {'consultation': {'required': ['q']}},
                           {'consultation': {'questions': [{'recommendation': 'unknown'}]}},
                           {'timing': {'status': 'incomplete'}}, {'portfolio': {'status': 'uncovered'}},
                           {'sizing': {'status': 'incomplete'}}, {'blocked_signals': ['L']}):
                changed = {**full, 'work_progress': {**full['work_progress'], **update}}
                with self.subTest(update=update):
                    view = {**shown, 'action_schemas': {}}
                    crew_progress.offer(view, changed, workspace)
                    self.assertNotIn(ACTION, view['action_schemas'])
                    self.assertIsNone(crew_progress.resume(plan, changed))
            checked.append(True)
            return plan
        with patch.object(crew_progress, 'prepare', challenge):
            self.assertEqual(self.p.tick('mechanical', self.edit_and_ask)['status'], 'waiting')
        self.assertEqual(checked, [True])
