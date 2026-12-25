"""The same saved work envelope is usable by a customer client and by Crew."""
import hashlib
import json
import unittest

from gantry.bot_worker import environment_manifest
from gantry.model import Fault
import test_bot_development as fx


def scenario():
    return {'version': 1, 'complete': True, 'requirement_refs': [],
            'sources': [{'path': 'control.txt', 'sha256': hashlib.sha256(b'1').hexdigest()}],
            'scenarios': [{'id': 'left', 'signals': ['L']}, {'id': 'right', 'signals': ['R']}],
            'designs': [{'id': 'a', 'steps': ['prepare', 'cut_a'],
                         'responses': {'left': ['t1'], 'right': []}},
                        {'id': 'b', 'steps': ['prepare', 'cut_b'],
                         'responses': {'left': [], 'right': ['t2']}}]}


class ConditionalPlanningTests(unittest.TestCase):
    def solve(self, plan):
        from gantry.engineering_progress import analyze
        return analyze(plan)

    def test_do_only_the_common_prefix_if_commitment_must_wait(self):
        a = self.solve(scenario())
        self.assertEqual(a['status'], 'prefix_only')
        self.assertEqual(a['frontier'], [['prepare']])
        self.assertFalse(a['commitments'])
        self.assertFalse(a['formal_adoption'])
        self.assertFalse(a['verified'])

    def test_recoursing_on_observed_information_only(self):
        p = scenario()
        p['designs'][0]['responses']['right'] = ['t3']
        a = self.solve(p)
        self.assertEqual(a['status'], 'conditional')
        self.assertEqual(a['commitments'], [{'design': 'a', 'by_signal': {'L': ['t1'], 'R': ['t3']},
                                             'without_observation': []}])
        p['scenarios'][0]['signals'].append('R')
        b = self.solve(p)
        self.assertEqual(b['status'], 'observation_insufficient')
        self.assertEqual(b['blocked_signals'], ['R'])
        self.assertEqual(b['frontier'], [])
        p['designs'][0]['responses']['right'].append('t1')
        self.assertEqual(self.solve(p)['commitments'][0]['without_observation'], ['t1'])

    def test_unknown_is_not_an_empty_feasible_set(self):
        plan = scenario()
        del plan['designs'][0]['responses']['right']
        self.assertEqual(self.solve(plan)['status'], 'incomplete')
        plan = scenario()
        plan['designs'][1]['responses']['right'] = []
        self.assertEqual(self.solve(plan)['status'], 'infeasible')
        plan['complete'] = False
        self.assertEqual(self.solve(plan)['status'], 'incomplete')

    def test_ambiguous_identifiers_or_unbounded_search_rejected(self):
        for field in ('scenarios', 'designs'):
            p = scenario()
            p[field].append(p[field][0])
            with self.assertRaises(Fault):
                self.solve(p)
        p = scenario()
        p['scenarios'][0]['signals'] = []
        with self.assertRaises(Fault):
            self.solve(p)
        p = scenario()
        p['designs'] = [dict(p['designs'][0], id='s'+str(i)) for i in range(25)]
        with self.assertRaises(Fault):
            self.solve(p)


class ProgressRoundTripTests(unittest.TestCase):
    def setUp(self):
        self.c = c = fx.BotDevelopmentTests()
        self.plan = scenario()
        base = c.artifact
        c.artifact = lambda files: base({**files, 'progress.json': json.dumps(self.plan)})
        c.setUp()
        self.addCleanup(c.tearDown)

    def plan_for(self, state, **kwargs):
        return self.c.clients['lead'].call('get_engineering_context',
            {'state_id': state, 'purpose': 'plan', 'progress_path': 'progress.json', **kwargs})

    def test_crew_and_customer_see_the_same_result_on_the_same_revision(self):
        c = self.c
        public = self.plan_for(c.base['id'])
        result = public['work_progress']
        self.assertEqual(result['status'], 'prefix_only')
        self.assertEqual(result['source']['snapshot'], c.base['snapshot'])
        self.assertNotIn('work_progress', c.owner.call('get_engineering_context', {'state_id': c.base['id']}))
        self.assertNotIn('work_progress', c.owner.call('get_engineering_context',
            {'state_id': c.base['id'], 'purpose': 'plan'}))
        cfg = c.configs['lead']
        cfg.update(agent_loop=True, work_assist={'planning_path': 'progress.json'})
        c.owner.call('configure_bot_runtime', {'bot_id': 'lead', 'version': 1, 'principal_id': 'lead',
            'enabled': True, 'environment': environment_manifest(cfg)})
        task = c.task()
        seen = []
        def infer(ctx, *_):
            seen.append(ctx.get('work_progress'))
            return {'output': {'action': 'finish', 'arguments_json': json.dumps(c.answer()),
                               'rationale': 'Planning only'}}
        with c.worker('lead', infer) as worker:
            self.assertEqual(worker.tick()[0]['task']['id'], task['id'])
        self.assertEqual(seen, [result])
        self.assertTrue(c.owner.call('replay')['matched'])

    def test_unavailable_plan_and_changed_inputs_do_not_yield_old_conclusions(self):
        c = self.c
        info = self.plan_for(c.base['id'], progress_path='missing.json')
        self.assertEqual(info['work_progress']['status'], 'source_unavailable')
        work = c.owner.call('begin_change', {'state_id': c.base['id'], 'write_scope': ['control.txt'],
            'dependencies': [], 'assignee': 'admin', 'title': 'input revision', 'purpose': 'new fixture'})
        new = c.owner.call('checkpoint_change', {'change_id': work['id'], 'version': work['version'],
            'snapshot': c.artifact({'mechanical.txt': '1', 'control.txt': '2'}), 'summary': 'Revised',
            'rationale': 'Invalidate old calculation', 'unfinished': ['measurement'], 'work_status': 'paused',
            'capture': {'scope': 'fixture', 'missing': []}})['state']
        result = self.plan_for(new['id'])['work_progress']
        self.assertEqual(result['status'], 'stale_inputs')
        self.assertNotIn('frontier', result)
        with self.assertRaises(Fault):
            self.plan_for(new['id'], with_cursor=True)

    def test_progress_request_cannot_expand_artifact_read_privileges(self):
        from unittest.mock import patch
        from gantry.engineering_progress import project
        c = self.c
        detail = c.owner.call('get_development_state', {'state_id': c.base['id']})
        with patch('gantry.engineering_progress._artifact_access', return_value=True):
            with self.assertRaises(Fault) as err:
                project(c.service, {}, {'allowed_commands': ['get_engineering_context']},
                        detail, None, 'progress.json')
        self.assertEqual(err.exception.code, 'unauthorized')
        with patch('gantry.engineering_progress._artifact_access', return_value=False):
            with self.assertRaises(Fault) as err:
                self.plan_for(c.base['id'])
        self.assertEqual(err.exception.code, 'unauthorized')

    def test_exact_requirements_and_no_duplicate_json_fields(self):
        from unittest.mock import patch
        from gantry.engineering_progress import project
        c = self.c
        detail = c.owner.call('get_development_state', {'state_id': c.base['id']})
        detail['state']['context']['requirement_refs'] = [{'requirement_id': 'r', 'revision_id': 'v1'}]
        with patch('gantry.engineering_progress._artifact_access', return_value=True):
            result = project(c.service, {}, {}, detail, None, 'progress.json')
            self.assertEqual(result['status'], 'stale_requirements')
            body = json.dumps(self.plan).replace('"version": 1', '"version": 2, "version": 1')
            with patch.object(c.service.store, 'verified_parts', return_value=[body.encode()]):
                self.assertEqual(project(c.service, {}, {}, detail, None, 'progress.json')['status'], 'invalid_plan')

    def test_http_sdk_declares_the_optional_plan_file(self):
        from unittest.mock import patch
        from gantry.api import EngineeringClient
        with patch.object(EngineeringClient, 'call', autospec=True) as op:
            client = EngineeringClient('http://127.0.0.1:8081', 'test')
            client.context('rev1', purpose='plan', progress_path='p.json')
            self.assertEqual(op.call_args.args[2], {'state_id': 'rev1', 'purpose': 'plan', 'progress_path': 'p.json'})

def consultation():
    p = scenario()
    p['consultation'] = {
        'weights': {'left': 1, 'right': 1},
        'rework_ms': {'a': {'left': 0, 'right': 10000}, 'b': {'left': 10000, 'right': 0}},
        'questions': [{'id': 'orientation', 'to': 'mechanical', 'mandatory': False,
                       'wait_ms': 3500, 'overlap_ms': 2000,
                       'responses': {'left': {'L': 800, 'R': 200}, 'right': {'L': 200, 'R': 800}}}]}
    return p


class ConsultationTests(unittest.TestCase):
    def price(self, p):
        from gantry.engineering_progress import analyze
        result = analyze(p)
        self.assertTrue(result['consultation']['advisory'])
        return result['consultation']['questions'][0]

    def test_noisy_information_is_valued_by_rework_avoided(self):
        p = consultation()
        row = self.price(p)
        self.assertEqual(row['before_ms'], 5000)
        self.assertEqual(row['after_ms'], 2000)
        self.assertEqual(row['serial_delay_ms'], 1500)
        self.assertEqual(row['net_ms'], 1500)
        self.assertEqual(row['recommendation'], 'ask')
        p['consultation']['questions'][0]['overlap_ms'] = 500
        self.assertEqual(self.price(p)['recommendation'], 'tie')
        p['consultation']['questions'][0]['overlap_ms'] = 0
        self.assertEqual(self.price(p)['recommendation'], 'defer')
        p['consultation']['questions'][0]['mandatory'] = True
        self.assertEqual(self.price(p)['recommendation'], 'required')

    def test_a_distinct_answer_can_have_no_decision_value(self):
        p = consultation()
        p['consultation']['weights']['left'] = 100
        row = self.price(p)
        self.assertEqual(row['before_ms'], row['after_ms'])
        self.assertEqual(row['net_ms'], -1500)
        p['consultation']['questions'][0]['responses']['left']['R'] = 300
        with self.assertRaises(Fault):
            self.price(p)

    def test_missing_risk_is_unknown_no_decision_or_waiver(self):
        p = consultation()
        del p['consultation']['rework_ms']['a']['left']
        self.assertEqual(self.price(p)['recommendation'], 'unknown')
        p['consultation']['questions'][0]['mandatory'] = True
        self.assertEqual(self.price(p)['recommendation'], 'required')
        p['consultation']['weights']['left'] = 0
        with self.assertRaises(Fault):
            self.price(p)

    def test_expected_loss_matches_explicit_reply_policies(self):
        from itertools import product
        p = consultation()
        c = p['consultation']
        for weight, precision in product((1, 2, 9), (0, 100, 500, 700, 999, 1000)):
            c['weights']['left'] = weight
            q = c['questions'][0]
            q['responses']['left'] = {'L': precision, 'R': 1000 - precision}
            loss = min(sum(c['weights'][s] * q['responses'][s][a] * c['rework_ms'][choice][s]
                           for s in ('left', 'right') for a, choice in zip(('L', 'R'), decisions))
                       for decisions in product(('a', 'b'), repeat=2)) / (1000 * (weight + 1))
            self.assertAlmostEqual(self.price(p)['after_ms'], loss, places=5)
