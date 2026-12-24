"""Scope learned corrections and observation citations to their original packet."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

import test_bot_learning as fixtures
from gantry.bot_learning_contracts import REFLECTION
from gantry.bot_learning_runtime import _reflection_schema, reflect
from gantry.contracts import validate
from gantry.inference import strict_schema
from gantry.model import Fault, digest
from gantry.runner import persist


class CorrectionScopeTests(unittest.TestCase):
    def test_plan_is_evidence_but_not_a_memory_even_for_a_compact_plan(self):
        c = fixtures.BotLearningTests()
        c.setUp()
        self.addCleanup(c.tearDown)
        c.enable_learning()
        normal = c.learning_infer([])
        original = copy.deepcopy(REFLECTION)
        scopes = []

        def model(ctx, schema, directory):
            receipt = normal(ctx, schema, directory)
            if ctx.get('operation') != 'reflect_on_experience':
                return receipt
            packet = ctx['packet']
            allowed = packet['correction_rules']
            scopes.append(allowed)
            self.assertIn(packet['plan_id'], packet['evidence_rules']['visible_evidence_ids'])
            lesson = strict_schema(schema)['properties']['lessons']['items']['properties']
            for key in ('supersedes','contradicts'):
                with self.assertRaises(Fault):
                    validate([packet['plan_id']], lesson[key])
                for memory in allowed[key]:
                    validate([memory], lesson[key])
            return receipt

        for _ in range(2):
            c.task('designer', title='Check clamp clearance', dependencies=['mechanical.txt'])
            with c.worker('designer', model) as worker:
                worker.tick()
        self.assertEqual(len(scopes), 2)
        self.assertEqual(scopes[0]['supersedes'], [])
        self.assertTrue(scopes[1]['supersedes'])
        self.assertEqual(REFLECTION, original)
        self.assertTrue(c.owner.call('replay')['matched'])

    def test_cannot_supersede_another_author_or_mutate_an_old_envelope(self):
        self.assertEqual(_reflection_schema({}), REFLECTION)
        schema = _reflection_schema({'correction_rules':{'supersedes':['own'], 'contradicts':['own','shared']}})
        fields = schema['properties']['lessons']['items']['properties']
        validate(['shared'], fields['contradicts'])
        with self.assertRaises(Fault):
            validate(['shared'], fields['supersedes'])
        validate(['own'], fields['supersedes'])


class EvidenceChoiceTests(unittest.TestCase):
    def test_only_identifiers_from_the_visible_attempt_can_be_generated(self):
        actual = 'baction_' + '0123456789abcdef' * 2
        truncated = actual[:17] + actual[20:]
        packet = {'correction_rules': {'supersedes': ['memory'], 'contradicts': ['memory']},
                  'evidence_rules': {'visible_evidence_ids': ['btask_current', actual]}}
        original = copy.deepcopy(REFLECTION)
        for schema in (_reflection_schema(packet), strict_schema(_reflection_schema(packet))):
            for name in ('lessons', 'feedback'):
                fields = schema['properties'][name]['items']['properties']
                validate([actual, 'btask_current'], fields['evidence'])
                for bad in ([], [truncated], ['memory'], ['btask_other'], ['btask_current', truncated]):
                    with self.assertRaises(Fault):
                        validate(bad, fields['evidence'])
            validate([truncated], schema['properties']['unknowns'])
            validate(['memory'], schema['properties']['lessons']['items']['properties']['supersedes'])
        self.assertEqual(REFLECTION, original)

    def test_no_visible_objects_means_no_citing_lessons_or_feedback(self):
        schema = _reflection_schema({'evidence_rules': {'visible_evidence_ids': []}})
        for key in ('lessons', 'feedback'):
            self.assertEqual(schema['properties'][key]['maxItems'], 0)
        validate({'lessons': [], 'feedback': [], 'unknowns': ['No evidence']}, schema)

    def test_worker_proposes_the_exact_allowed_evidence_for_each_attempt(self):
        c = fixtures.BotLearningTests()
        c.setUp()
        self.addCleanup(c.tearDown)
        c.enable_learning()
        normal = c.learning_infer([])
        seen = []

        def model(ctx, schema, directory):
            if ctx.get('operation') == 'reflect_on_experience':
                current = ctx['packet']['evidence_rules']['visible_evidence_ids']
                for category in ('lessons', 'feedback'):
                    evidence = schema['properties'][category]['items']['properties']['evidence']
                    self.assertEqual(evidence['items'].get('enum'), current)
                seen.append(ctx['packet']['task_id'])
                if len(seen) > 1:
                    with self.assertRaises(Fault):
                        validate([seen[0]], evidence)
            return normal(ctx, schema, directory)

        for _ in range(2):
            c.task('designer')
            with c.worker('designer', model) as worker:
                self.assertEqual(worker.tick()[-1]['status'], 'completed')
        self.assertEqual(len(set(seen)), 2)
        self.assertTrue(c.owner.call('replay')['matched'])

    def test_legacy_inflight_receipt_does_not_require_a_second_model_call(self):
        rules = {'supersedes': [], 'contradicts': ['old']}
        old_context = {'operation': 'reflect_on_experience', 'packet': {
            'version': 1, 'correction_rules': rules, 'evidence_rules': {'visible_evidence_ids': ['task']}}}
        old_schema = _reflection_schema({'correction_rules': rules})
        answer = {'lessons': [], 'feedback': [], 'unknowns': []}
        log = []
        check = self.assertEqual

        class Client:
            def call(self, command, params, *args):
                log.append(command)
                if command == 'get_bot_reflection':
                    return {'status': 'pending'}
                check(params['output'], answer)
                return {'status': 'completed'}

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/'item'
            (p/'inference').mkdir(parents=True)
            persist(p/'reflection.json', {'input': old_context})
            receipt = {'input_hash': digest([old_context, old_schema]), 'receipt': {'output': answer}}
            persist(p/'inference'/'receipt.json', receipt)
            result = reflect(Client(), {'id': 'item'}, lambda *args: self.fail('model called'), tmp)
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(log, ['get_bot_reflection', 'complete_bot_reflection'])

    def test_explicit_replacement_of_rejected_legacy_work_uses_saved_evidence_only(self):
        from gantry.bot_reflection_recovery import recover_reflection
        item = {'id': 'r', 'bot_id': 'designer', 'status': 'pending', 'version': 1}
        context = {'operation': 'reflect_on_experience', 'packet': {
            'version': 1, 'evidence_rules': {'visible_evidence_ids': ['action_original']}}}
        invalid = {'lessons': [{'evidence': ['action_oginal']}]}
        completed = {'lessons': [], 'feedback': [], 'unknowns': ['No supported conclusion']}
        captured = []
        check = self.assertEqual

        class Client:
            def call(self, command, params, *args):
                if command == 'get_bot_reflection':
                    return {**item, 'evidence_rules': {'visible_evidence_ids': ['other']}}
                check(command, 'complete_bot_reflection')
                check(params['output'], completed)
                return {'status': 'completed'}

        def infer(ctx, schema, directory):
            self.assertEqual(ctx['previous_submission'], invalid)
            evidence = schema['properties']['lessons']['items']['properties']['evidence']
            self.assertEqual(evidence['items'].get('enum'), ['action_original'])
            captured.append(ctx['validation_feedback']['code'])
            return {'output': completed}

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/'r'
            p.mkdir()
            rejected = {'input': context, 'receipt': {'output': invalid},
                        'validation_error': {'code': 'invalid_input', 'message': 'Invalid citation'}}
            persist(p/'reflection.json', rejected)
            persist(p/'held.json', {'status': 'held'})
            result = recover_reflection(Client(), 'designer', 'r', infer, tmp, 'Rejected answer', retry_inference=True)
            backup, = p.glob('recoveries/*/reflection.json')
            self.assertEqual(json.loads(backup.read_text()), rejected)
            self.assertEqual(captured, ['invalid_input'])
            self.assertEqual(result['status'], 'completed')
            self.assertFalse((p/'held.json').exists())
