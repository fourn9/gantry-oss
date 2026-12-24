"""Only a prior memory can be the subject of a learned correction."""
import copy
import unittest

import test_bot_learning as fixtures
from gantry.bot_learning_contracts import REFLECTION
from gantry.contracts import validate
from gantry.inference import strict_schema
from gantry.model import Fault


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
        from gantry.bot_learning_runtime import _reflection_schema
        self.assertEqual(_reflection_schema({}), REFLECTION)
        schema = _reflection_schema({'correction_rules':{'supersedes':['own'], 'contradicts':['own','shared']}})
        fields = schema['properties']['lessons']['items']['properties']
        validate(['shared'], fields['contradicts'])
        with self.assertRaises(Fault):
            validate(['shared'], fields['supersedes'])
        validate(['own'], fields['supersedes'])
