"""Independent combinatorial and discrete-grid oracles for optional work planning."""
from itertools import combinations, product
import random
import unittest

from gantry.engineering_progress import analyze
from gantry.model import Fault
from test_engineering_progress import scenario


def family():
    p = scenario()
    p['designs'].append({'id': 'c', 'steps': ['tool'], 'responses': {'left': ['x'], 'right': ['y']}})
    p['portfolio'] = {
        'existing': ['a', 'b'],
        'unit_ms': {'variants': 10, 'changes': 8, 'checks': 5, 'handoffs': 3},
        'burden': {
            'a': {'changes': ['aa'], 'checks': ['sweep'], 'handoffs': ['me'], 'setup_ms': 0},
            'b': {'changes': ['bb'], 'checks': ['sweep'], 'handoffs': ['ee'], 'setup_ms': 0},
            'c': {'changes': ['cc'], 'checks': ['sweep'], 'handoffs': ['ee'], 'setup_ms': 7}}}
    return p


def axis():
    return {'unit': 'um', 'origin': -1, 'pitch': 2, 'margin': 1,
            'ranges': {'left': [-5, 3], 'right': [1, 7]}}


class FutureWorkTests(unittest.TestCase):
    def test_price_distinct_work_and_return_coverage(self):
        p = family()
        a = analyze(p)['portfolio']
        self.assertEqual(a['existing']['counts'], {'variants': 2, 'changes': 2, 'checks': 1, 'handoffs': 2})
        self.assertEqual(a['existing']['total_ms'], 47)
        self.assertEqual(a['best']['designs'], ['c'])
        self.assertEqual(a['best']['total_ms'], 33)
        self.assertEqual(a['saved_ms'], 14)
        self.assertEqual(a['best']['by_signal']['L'], {'design': 'c', 'response': 'x'})
        self.assertEqual(a['best']['by_signal']['R'], {'design': 'c', 'response': 'y'})
        self.assertFalse(analyze(p)['verified'])
        p['portfolio']['burden']['c']['setup_ms'] += 14
        self.assertEqual(analyze(p)['portfolio']['tie_count'], 2)
        p['portfolio']['burden']['c']['setup_ms'] += 1
        self.assertEqual(analyze(p)['portfolio']['best']['designs'], ['a', 'b'])

    def test_hidden_state_cannot_select_variants(self):
        p = family()
        p['scenarios'][1]['signals'] = ['L']
        self.assertEqual(analyze(p)['portfolio']['status'], 'uncovered')
        p['designs'][2]['responses']['left'] = ['y']
        a = analyze(p)['portfolio']
        self.assertFalse(a['existing']['feasible'])
        self.assertIsNone(a['saved_ms'])
        self.assertEqual(a['best']['designs'], ['c'])

    def test_unknown_cost_and_incomplete_declaration(self):
        p = family()
        del p['portfolio']['burden']['a']
        self.assertEqual(analyze(p)['portfolio']['status'], 'incomplete')
        p['portfolio']['existing'].append('unrelated')
        with self.assertRaises(Fault):
            analyze(p)
        p = family()
        p['sizing'] = axis()
        p['complete'] = False
        for key in ('portfolio', 'sizing'):
            self.assertEqual(analyze(p)[key]['status'], 'incomplete')

    def test_minimum_matches_independent_sets(self):
        rng = random.Random(81)
        for _ in range(36):
            p = family()
            for d in p['designs']:
                for s in d['responses']:
                    d['responses'][s] = ['x'] if rng.randrange(2) else []
                p['portfolio']['burden'][d['id']]['setup_ms'] = rng.randrange(25)
            options = []
            for mask in product((0, 1), repeat=3):
                selected = [d for d, keep in zip(p['designs'], mask) if keep]
                if all(any(d['responses'][s['id']] for d in selected) for s in p['scenarios']):
                    rows = [p['portfolio']['burden'][d['id']] for d in selected]
                    options.append(sum(10 + x['setup_ms'] for x in rows)
                                   + sum(rate * len({v for x in rows for v in x[k]})
                                         for k, rate in (('changes', 8), ('checks', 5), ('handoffs', 3))))
            verdict = analyze(p)['portfolio']
            self.assertEqual(verdict['best']['total_ms'] if options else verdict['status'],
                             min(options) if options else 'uncovered')

    def test_inverse_sizing_with_pitch_clearance_and_aliasing(self):
        p = scenario()
        p['sizing'] = axis()
        out = analyze(p)['sizing']
        self.assertEqual(out['settings'], [1, 5])
        self.assertEqual(out['by_signal'], {'L': 1, 'R': 5})
        p['sizing']['ranges']['right'][0] = 0
        self.assertEqual(analyze(p)['sizing']['settings'], [1])
        p['scenarios'][1]['signals'] = ['L']
        p['sizing']['ranges']['right'][0] = 1
        out = analyze(p)['sizing']
        self.assertEqual(out['status'], 'uncovered')
        self.assertEqual(out['blocked_signals'], ['L'])
        del p['sizing']['ranges']['left']
        self.assertEqual(analyze(p)['sizing']['status'], 'incomplete')

    def test_minimum_settings_against_grid_search(self):
        rng = random.Random(920)
        p = scenario()
        p['scenarios'] = [{'id': str(i), 'signals': [str(i)]} for i in range(4)]
        for d in p['designs']:
            d['responses'] = {str(i): ['accept'] for i in range(4)}
        for _ in range(90):
            ranges = {str(i): sorted(rng.sample(range(-5, 7), 2)) for i in range(4)}
            p['sizing'] = {**axis(), 'ranges': ranges, 'margin': rng.randrange(2)}
            grid = list(range(-5, 7, 2))
            m = p['sizing']['margin']
            minimum = next((n for n in range(1, 5) for subset in combinations(grid, n)
                            if all(any(l+m <= v <= r-m for v in subset) for l, r in ranges.values())), None)
            a = analyze(p)['sizing']
            if minimum is None:
                self.assertEqual(a['status'], 'uncovered')
            else:
                self.assertEqual(len(a['settings']), minimum)
                for s, value in a['by_signal'].items():
                    l, r = ranges[s]
                    self.assertTrue(l+m <= value <= r-m and value in grid)
