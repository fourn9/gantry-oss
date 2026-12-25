"""Exercise owner policies through the normal runtime, task leases and ledger."""
import hashlib
import json
import unittest

from gantry.bot_worker import environment_manifest
from gantry.crew_capabilities import validate_runtime
from gantry.model import Fault
import test_crew_tool_evidence as cases

PLAN = 'physical-plan.json'
CHECKS = {'plan_path': PLAN, 'check_ids': ['load'], 'independent': True}


class Progress(unittest.TestCase):
    def setUp(self):
        self.c = c = cases.CrewToolEvidenceTests()
        c.setUp()
        self.addCleanup(c.tearDown)
        c.configure_tool()
        command = c.configs['designer']['local_tools']['stress']['argv']
        command[2] = command[2].replace('counter.write_text(str(runs))', 'pass')
        self.plan_hash = hashlib.sha256(json.dumps(c.plan).encode()).hexdigest()
        self.policy = {'auto_check': {'tool': 'stress', 'plan_sha256': self.plan_hash}}
        c.owner.call('bind_development_bot', {'session_id': c.sid, 'bot_id': 'mechanical',
            'principal_id': 'mechanical', 'version': 1, 'write_scope': c.tool_scope,
            'can_assign': True, 'can_integrate': False, 'enabled': True})

    def configure(self, role, policy):
        c = self.c
        cfg = c.configs[role]
        cfg.update(agent_loop=True)
        if policy is not None:
            cfg['work_assist'] = policy
        runtime = c.owner.call('get_persistent_bot', {'bot_id': role})['runtime']
        c.owner.call('configure_bot_runtime', {'bot_id': role, 'version': runtime['version'],
            'principal_id': role, 'enabled': True, 'environment': environment_manifest(cfg)})

    def start(self):
        return self.c.task('mechanical', write_scope=self.c.tool_scope, submission_checks=CHECKS)

    def tick(self, role, infer):
        with self.c.worker(role, infer) as worker:
            result = worker.tick()[0]
        self.assertIn('task', result, result)
        return result['task']

    def delegate(self, request=True):
        c = self.c
        self.configure('mechanical', None)
        task = self.start()
        args = c.assignment('designer', kind='verify', write_scope=['stress.json'],
                            dependencies=[PLAN, 'mechanical.txt'])
        if request:
            args['request_measurement'] = True
        def send(context, *_):
            if context['round']:
                return c.action('finish', c.answer(status='blocked'))
            return c.action('finish', c.answer(status='waiting', assignments=[args]))
        parent = self.tick('mechanical', send)
        self.assertEqual(parent['id'], task['id'])
        self.assertEqual(parent['status'], 'waiting', parent.get('reports'))
        return parent['children'][0]

    def test_owner_pin_and_manager_request_run_one_tool_then_require_judgment(self):
        c = self.c
        self.configure('designer', self.policy)
        child_id = self.delegate()
        seen = []
        def inspect(ctx, *_):
            seen.append(ctx['last_result'])
            return c.action('finish', c.answer())
        child = self.tick('designer', inspect)
        self.assertEqual(child['id'], child_id)
        self.assertEqual(len(seen), 1)
        publication = seen[0]['evidence_publication']
        self.assertEqual(publication['state_id'], child['output_state'])
        self.assertEqual(publication['checks'][0]['status'], 'pass')
        view = c.owner.call('get_bot_task', {'task_id': child_id})
        tool, = [a for a in view['actions'] if a['kind'] == 'tool']
        self.assertEqual(tool['details']['provider']['kind'], 'guarded_progress')
        self.assertEqual(tool['details']['provider']['reason'], 'delegated_measurement')
        self.assertNotIn('verified_submission', child)
        self.assertTrue(c.owner.call('replay')['matched'])

    def test_manual_unless_opted_in_on_both_sides_and_exact_pin_matches(self):
        for policy, requested in ((None, True), (self.policy, False),
                                  ({'auto_check': {'tool': 'stress', 'plan_sha256': 'f'*64}}, True)):
            with self.subTest(policy=policy, requested=requested):
                self.configure('designer', policy)
                child = self.delegate(requested)
                calls = []
                def manual(ctx, *_):
                    calls.append(ctx['last_result'])
                    return self.c.action('finish', self.c.answer(status='blocked'))
                self.assertEqual(self.tick('designer', manual)['id'], child)
                self.assertEqual(calls, [None])
                self.tick('mechanical', lambda *_: self.c.action('finish', self.c.answer(status='blocked')))

    def test_owner_policy_is_private_bound_and_validated(self):
        cfg = self.c.configs['designer']
        self.assertNotEqual(environment_manifest(cfg), environment_manifest({**cfg, 'work_assist': self.policy}))
        for policy in (False, {'auto_check': {}}, {'unknown': True},
                       {'auto_check': {'tool': 'stress', 'plan_sha256': 'Z'*64}},
                       {'auto_check': {'tool': 'missing', 'plan_sha256': self.plan_hash}}):
            with self.assertRaises(Fault):
                validate_runtime({**cfg, 'work_assist': policy})

    def test_request_measurement_is_not_an_arbitrary_job_trigger(self):
        with self.assertRaises(Fault):
            self.c.task('designer', kind='verify', request_measurement=True)

    def test_invalidated_delegation_requires_a_fresh_judgment_before_measurement(self):
        c = self.c
        self.configure('designer', self.policy)
        child = self.delegate()
        c.clients['control'].call('send_bot_message', {'task_id': child, 'from_bot_id': 'control', 'kind': 'objection',
            'body': 'Pause to review a boundary.', 'blocking': True, 'evidence': [child]})
        seen = []
        def inspect(ctx, *_):
            seen.append(ctx['last_result'])
            return c.action('finish', c.answer(status='blocked'))
        self.tick('designer', inspect)
        self.assertEqual(seen, [None])
        view = c.owner.call('get_bot_task', {'task_id': child})
        self.assertFalse(any(a['kind'] == 'tool' for a in view['actions']))

    def test_a_failed_automatic_tool_turns_control_back_to_the_verifier(self):
        c = self.c
        c.configure_tool(report_mode='failed')
        command = c.configs['designer']['local_tools']['stress']['argv']
        command[2] = command[2].replace('counter.write_text(str(runs))', 'pass')
        self.configure('designer', self.policy)
        child = self.delegate()
        seen = []
        def inspect(ctx, *_):
            seen.append(ctx['last_result'])
            return c.action('finish', c.answer(status='failed'))
        self.tick('designer', inspect)
        self.assertEqual(len(seen), 1)
        self.assertNotEqual(seen[0]['exit_code'], 0)
        view = c.owner.call('get_bot_task', {'task_id': child})
        self.assertEqual([a['kind'] for a in view['actions']].count('tool'), 1)
        self.assertNotIn('verified_submission', view['task'])

    @staticmethod
    def proposal():
        return {'edits': [{'path': 'mechanical.txt', 'content': '2'}],
                'verify_with': 'designer', 'question': 'Confirm stress on this candidate.'}

    def test_one_explicit_plan_saves_pinned_bytes_requests_and_awaits_independent_review(self):
        c = self.c
        self.configure('mechanical', {})
        self.configure('designer', self.policy)
        task = self.start()
        decisions = []
        def choose(ctx, schema, _):
            decisions.append(ctx)
            if len(decisions) == 1:
                return c.action('prepare_candidate', self.proposal())
            return c.action('finish', c.answer(status='blocked'))
        parent = self.tick('mechanical', choose)
        self.assertEqual(len(decisions), 1)
        self.assertEqual(parent['status'], 'waiting')
        self.assertIn('prepare_candidate', decisions[0]['action_schemas'])
        child_id, = parent['children']
        child = c.owner.call('get_bot_task', {'task_id': child_id})['task']
        self.assertEqual(child['state_id'], parent['output_state'])
        self.assertEqual(child['write_scope'], ['stress.json'])
        self.assertEqual(child['measurement_request']['plan']['sha256'], self.plan_hash)
        self.assertNotIn('verified_submission', parent)
        self.assertEqual(parent['reports'][-1]['report']['status'], 'waiting')
        def inspect(ctx, *_):
            self.assertEqual(ctx['files']['mechanical.txt'], '2')
            self.assertEqual(ctx['last_result']['evidence_publication']['checks'][0]['status'], 'pass')
            return c.action('finish', c.answer())
        self.tick('designer', inspect)
        def decide(ctx, *_):
            self.assertTrue(ctx['submission_review']['returns'][0]['evidence_matches'])
            return c.action('finish', c.answer(verification_task_id=child_id))
        delivered = self.tick('mechanical', decide)
        self.assertFalse(delivered['verified_submission']['formal_adoption'])
        self.assertEqual(delivered['id'], task['id'])
        view = c.owner.call('get_bot_task', {'task_id': task['id']})
        self.assertEqual([a['kind'] for a in view['actions']].count('edit'), 1)
        self.assertTrue(c.owner.call('replay')['matched'])

    def test_invalid_batch_never_applies_a_valid_prefix_or_dispatches(self):
        c = self.c
        self.configure('mechanical', {})
        self.start()
        proposal = self.proposal()
        proposal['edits'].append({'path': PLAN, 'content': '{}'})
        replies = []
        def choose(ctx, *_):
            replies.append(ctx)
            if len(replies) == 1:
                return c.action('prepare_candidate', proposal)
            return c.action('finish', c.answer(status='blocked'))
        parent = self.tick('mechanical', choose)
        self.assertFalse(parent['children'])
        self.assertNotIn('output_state', parent)
        self.assertEqual(replies[1]['files']['mechanical.txt'], '1')
        self.assertIn(replies[1]['last_result']['error'], ('scope_denied', 'invalid_input'))

    def test_stop_the_rest_of_a_plan_when_discussion_changes_between_checkpoints(self):
        c = self.c
        self.configure('mechanical', {})
        self.start()
        call = c.clients['mechanical'].call
        def intercept(op, args=None, key=None):
            result = call(op, args, key)
            if op == 'checkpoint_bot_task':
                c.clients['control'].call('send_bot_message', {'task_id': args['task_id'],
                    'from_bot_id': 'control', 'kind': 'objection', 'blocking': True,
                    'body': 'Reassess after a new observation', 'evidence': [c.base['id']]})
            return result
        c.clients['mechanical'].call = intercept
        turns = []
        def choose(ctx, *_):
            turns.append(ctx)
            if len(turns) == 1:
                return c.action('prepare_candidate', self.proposal())
            return c.action('finish', c.answer(status='blocked'))
        parent = self.tick('mechanical', choose)
        self.assertEqual(parent['status'], 'blocked')
        self.assertEqual(turns[-1]['last_result']['error'], 'stale_basis')
        self.assertEqual(turns[-1]['files']['mechanical.txt'], '2')
        self.assertFalse(parent['children'])

    def test_automatic_dispatch_is_recorded_without_creating_a_lesson(self):
        c = self.c
        c.configs['mechanical'].update(personal_continuity=True, experience_learning=True, learning_mode='selective')
        self.configure('mechanical', {})
        self.configure('designer', self.policy)
        task = self.start()
        turns = []
        def choose(ctx, *_):
            turns.append(ctx.get('operation', 'act'))
            return c.action('prepare_candidate', self.proposal())
        parent = self.tick('mechanical', choose)
        self.assertEqual(parent['status'], 'waiting')
        self.assertEqual(turns, ['act'])
        self.assertTrue(parent['reports'][-1]['dispatch_only'])
        pending = c.owner.call('list_bot_reflections', {'bot_id': 'mechanical'})
        self.assertEqual(pending['items'], [])
        report = c.owner.call('get_bot_task', {'task_id': task['id']})
        self.assertEqual(report['task']['reports'][-1]['report']['status'], 'waiting')
        self.assertTrue(c.owner.call('replay')['matched'])

    def test_check_returns_as_current_evidence_before_any_new_hypothesis(self):
        c = self.c
        self.configure('mechanical', {})
        c.configs['designer'].update(personal_continuity=True, experience_learning=True, learning_mode='selective')
        self.configure('designer', {**self.policy, 'reflection_delay_seconds': 120})
        self.start()
        parent = self.tick('mechanical', lambda *_: c.action('prepare_candidate', self.proposal()))
        self.assertEqual(parent['status'], 'waiting')
        turns = []
        def review(ctx, *_):
            turns.append(ctx.get('operation', 'act'))
            return c.action('finish', c.answer())
        child = self.tick('designer', review)
        self.assertEqual(turns, ['act'])
        self.assertEqual(child['status'], 'completed')
        def pending():
            return c.owner.call('list_bot_reflections', {'bot_id': 'designer'})['items'][0]
        self.assertIn('review_wait_ms', pending())
        def decide(ctx, *_):
            info = ctx['children'][0]['reports_detail_reference']
            self.assertTrue(info['current_report_complete'])
            self.assertFalse(info['omitted_details'])
            self.assertEqual(ctx['children'][0]['reports'][0]['report'], child['reports'][-1]['report'])
            return c.action('finish', c.answer(verification_task_id=child['id']))
        self.assertEqual(self.tick('mechanical', decide)['status'], 'completed')
        self.assertNotIn('review_wait_ms', pending())
        self.assertTrue(c.owner.call('replay')['matched'])

    def test_reflection_delay_is_optional_bounded_and_never_loses_the_queue(self):
        from unittest.mock import patch
        from gantry.bot_learning_runtime import drain_reflections
        class Queue:
            def call(self, *_):
                return {'next_cursor': None, 'items': [{'task_id': k, **v} for k, v in (
                    ('young', {'review_wait_ms': 1}), ('old', {'review_wait_ms': 2000}), ('ordinary', {}))]}
        with patch('gantry.bot_reflection_recovery.attempt_reflection', side_effect=lambda c, row, *_: row['task_id']):
            self.assertEqual(drain_reflections(Queue(), 'bot', None, None, delay_seconds=2), ['old', 'ordinary'])
            self.assertEqual(drain_reflections(Queue(), 'bot', None, None), ['young', 'old', 'ordinary'])
        for v in (True, 0, -1, 301, 1.5):
            with self.assertRaises(Fault):
                validate_runtime({**self.c.configs['designer'], 'agent_loop': True,
                                  'work_assist': {**self.policy, 'reflection_delay_seconds': v}})

    def test_current_handback_never_completes_other_or_oversize_reports(self):
        from gantry.crew_progress import _include_return
        review = {'candidate_state_id': 'v2', 'returns': [{'input_state': 'v1', 'verification_task_id': 'v'}]}
        latest = {'report': {'summary': 'result'}}
        child = {'id': 'v', 'reports': [latest]}
        shown = {'id': 'v', 'reports': [{'report': {}}], 'reports_detail_reference': {'omitted_details': True}}
        view = {'children': [shown]}
        raw = {'submission_review': review, 'children': [child]}
        _include_return(view, raw)
        self.assertEqual(shown['reports'][0]['report'], {})
        review['returns'][0]['input_state'] = 'v2'
        child['reports'].append({'report': {'summary': 'x' * 8001}})
        _include_return(view, raw)
        self.assertEqual(shown['reports'][0]['report'], {})
        child['reports'].append(latest)
        _include_return(view, raw)
        self.assertEqual(shown['reports'][0]['report'], latest['report'])
        self.assertTrue(shown['reports_detail_reference']['omitted_details'])

    def test_dispatch_flag_cannot_hide_a_finding_or_regular_report(self):
        from gantry.crew_progress import check_dispatch, dispatch_report
        job = {'request_measurement': True, 'completion': ['Check this position']}
        report = dispatch_report(job)
        check_dispatch(report)
        for extra in ({'status': 'completed'}, {'summary': 'Observation'}, {'assignments': []},
                      {'assignments': [job, job]}, {'unverified': ['Pending', 'New issue']}, {'followups': []}):
            with self.assertRaises(Fault):
                check_dispatch({**report, **extra})

    def test_disabling_parent_delegation_invalidates_automatic_check(self):
        c = self.c
        self.configure('designer', self.policy)
        child_id = self.delegate()
        c.owner.call('bind_development_bot', {'session_id': c.sid, 'bot_id': 'mechanical',
            'principal_id': 'mechanical', 'version': 2, 'write_scope': c.tool_scope,
            'can_assign': False, 'can_integrate': False, 'enabled': True})
        replies = []
        def inspect(ctx, *_):
            replies.append(ctx.get('last_result'))
            return c.action('finish', c.answer(status='blocked'))
        with c.worker('designer', inspect) as worker:
            worker.tick()
        view = c.owner.call('get_bot_task', {'task_id': child_id})
        self.assertFalse([a for a in view['actions'] if a['kind']=='tool'])
        self.assertNotIn('verified_submission', view['task'])
        self.assertFalse(any(r and r.get('evidence_publication') for r in replies))

    def test_reject_non_subordinate_before_writing_any_candidate_bytes(self):
        c = self.c
        self.configure('mechanical', {})
        self.start()
        original = c.clients['mechanical'].call
        def adapter(operation, args=None, key=None):
            result = original(operation, args, key)
            if operation == 'refresh_bot_task':
                # Simulate a reviewer moved to a different reporting line.
                for peer in result['team']:
                    if peer['binding']['bot_id'] == 'designer':
                        peer['bot']['parent_bot_id'] = 'lead'
            return result
        c.clients['mechanical'].call = adapter
        seen = []
        def choose(ctx, *_):
            seen.append(ctx)
            if len(seen) == 1:
                return c.action('prepare_candidate', self.proposal())
            return c.action('finish', c.answer(status='blocked'))
        parent = self.tick('mechanical', choose)
        self.assertEqual(parent['status'], 'blocked')
        self.assertEqual(seen[-1]['last_result']['error'], 'scope_denied')
        self.assertEqual(seen[-1]['files']['mechanical.txt'], seen[0]['files']['mechanical.txt'])
        self.assertFalse(parent['children'])
