import copy
import hashlib
import json
import unittest

from gantry.crew_progress import evidence_guide


class ReceiptReuseTests(unittest.TestCase):
    def setUp(self):
        self.files = {'register': '{"a":"north","b":"north"}', 'part': 'north'}
        self.manifest = {p: {'hash': hashlib.sha256(v.encode()).hexdigest()} for p, v in self.files.items()}
        source = {'path': 'register', 'pointer': '/a'}
        self.config = {'source': source, 'candidate': 'part', 'check_tool': 'release', 'reuse_evidence': True,
                       'consultation_policy': {'sources': [source, {**source, 'pointer': '/b'}], 'peer': 'control',
                                               'allowed_values': ['north', 'south'], 'literal_source': source}}
        self.full = {'task': {'id': 't', 'attempt': 1, 'kind': 'develop', 'write_scope': ['part'],
                              'discussion_version': 3}, 'actions': [], 'messages': [], 'consultations': [],
                     'development': {'state': {'id': 's'}, 'manifest': self.manifest}}
        self.definition = 'installed'
        self.basis = self.guide()['reuse']['basis']
        self.full['actions'] = [self.receipt('tool', {'name': 'release'}, {
            'check_definition': self.definition, 'exit_code': 0, 'output_artifact': 'output'}),
            self.receipt('inspect_json', source, {'pointer': '/a', 'next_offset': None, 'value': 'north',
                'source': {'path': 'register', 'sha256': self.manifest['register']['hash']}})]

    def guide(self):
        return evidence_guide(self.full, self.files, self.config, self.definition)

    def receipt(self, kind, args, result):
        return {'kind': kind, 'id': kind, 'task_id': 't', 'input_state': 's', 'attempt': 1,
                'details': {'arguments': json.dumps(args), 'result': result, 'evidence_basis': self.basis}}

    def test_completed_operations_have_distinct_receipts(self):
        view = self.guide()
        self.assertEqual(view['reuse']['read'], 'inspect_json')
        self.assertEqual(view['reuse']['check'], 'tool')
        self.assertEqual(view['phase'], 'review_for_submission')

    def test_changed_context_restores_the_read_and_acceptance_check(self):
        original = copy.deepcopy(self.full)
        for change in ('revision', 'discussion', 'attempt', 'preference', 'definition', 'source', 'legacy'):
            with self.subTest(change=change):
                self.full = copy.deepcopy(original)
                self.definition = 'installed'
                if change == 'revision':
                    self.full['development']['state']['id'] = 's2'
                if change == 'discussion':
                    self.full['task']['discussion_version'] += 1
                if change == 'attempt':
                    self.full['task']['attempt'] += 1
                if change == 'preference':
                    self.full['personal_preferences'] = {'basis': 'updated'}
                if change == 'definition':
                    self.definition = 'other-tool'
                if change == 'source':
                    self.full['development']['manifest']['register']['hash'] = 'changed'
                if change == 'legacy':
                    for action in self.full['actions']:
                        del action['details']['evidence_basis']
                guide = self.guide()
                self.assertIsNone(guide['reuse']['check'])
                self.assertIsNone(guide['reuse']['read'])
                self.assertNotEqual(guide['check']['status'], 'passed')

    def test_later_failure_supersedes_a_pass(self):
        self.full['actions'].insert(0, self.receipt('tool', {'name': 'release'}, {
            'check_definition': self.definition, 'exit_code': 1}))
        self.assertIsNone(self.guide()['reuse']['check'])

    def test_fresh_measurement_can_be_requested_explicitly(self):
        from gantry.crew_progress import choose_with_receipts
        menus = []
        def choose(prompt, options):
            menus.append(options)
            return options[-1]
        kinds = {'submit':'finish', 'check':'tool', 'block':'other'}
        guide = {'focus_actions':['finish']}
        self.assertEqual(choose_with_receipts(choose, '', ['submit', 'check', 'block'], kinds, guide,
                                             {'check': 'passed receipt'}), 'check')
        self.assertIn('block', menus[1])
        self.assertNotIn('check', menus[1])
        self.assertEqual(menus[-1], ['check'])
        menus.clear()
        choose_with_receipts(choose, '', ['submit', 'check', 'block'], kinds, guide, {'check': None})
        self.assertIn('check', menus[-1])

    def test_new_answer_needs_new_receipts_even_when_the_scalar_is_equal(self):
        self.full['consultations'].append({'id': 'question', 'status': 'resolved', 'answer_id': 'updated'})
        view = self.guide()
        self.assertIsNone(view['reuse']['read'])
        self.assertIsNone(view['reuse']['check'])
        for act in self.full['actions']:
            act['details']['evidence_basis'] = view['reuse']['basis']
        self.assertEqual(self.guide()['reuse']['check'], 'tool')
        self.assertEqual(self.guide()['reuse']['read'], 'inspect_json')
