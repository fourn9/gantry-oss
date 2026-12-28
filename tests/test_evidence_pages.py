"""A transfer limit is never a decision horizon."""
import json
import unittest
from unittest.mock import patch
from gantry import measurement_evidence
from gantry.model import Fault,canonical
import test_measurement_scope as scoped
import test_engineering_evidence as native


class EvidencePages(unittest.TestCase):
    def setUp(self):
        self.f = scoped.ScopedFixture()
        self.f.setUp()
        self.addCleanup(self.f.tearDown)

    def brief(self,state,**args):
        return self.f.call('get_engineering_context',dict(state_id=state['id'],purpose='verify',**args))

    def test_34_revisions_and_explicit_read_budget(self):
        self.f.scoped()
        e = self.f.capture(width=12)
        cur = self.f.base
        for i in range(33):
            cur = self.f.checkpoint(self.f.begin(cur,['notes.txt']),{**self.f.files,'notes.txt':str(i)})['state']
        b = self.brief(cur)
        self.assertEqual((b['measurement_outcome'],b['measurements'][0]['execution_id']),('completed',e['id']))
        with patch.object(measurement_evidence,'MAX_STATES',16):
            partial = self.brief(cur)
        self.assertTrue(partial['partial'])
        self.assertIsNone(partial['engineering_basis'])
        self.assertEqual(partial['measurement_outcome'],'hold')

    def test_merged_branches_need_reconciliation(self):
        from test_continuity import ContinuityTests
        self.f.scoped()
        root = self.f.base
        group=[]
        for name,value in [('a.txt',12),('b.txt',18)]:
            saved = self.f.checkpoint(self.f.begin(root,[name]),{**self.f.files,name:'memo'})
            self.f.select(saved['state'])
            self.f.files[name] = 'memo'
            self.f.capture(width=value)
            self.f.files.pop(name)
            group.append(ContinuityTests.share(self.f,saved))
        self.f.select(root)
        merged = ContinuityTests.integrate(self.f,root,group)['state']
        row, = self.f.view(merged)['items']
        self.assertIn('conflicting_ancestor_measurements',row['reasons'])
        self.assertEqual(row['decision'],'hold')

    def test_all_waiters_are_reachable_and_a_cursor_tracks_unseen_rows(self):
        self.f.scoped()
        plan = json.loads(self.f.files['plan.json'])
        template, = plan['checks']
        plan['checks'].extend({**template,'id':f'guide-{i}','report':f'g{i}.json'} for i in range(83))
        self.f.files['plan.json'] = canonical(plan)
        from gantry.model import digest
        from gantry.physical_evidence import scoped_measurement_plan
        self.f.config['plan_sha256'] = digest(plan)
        self.f.plan_hash = digest(scoped_measurement_plan(plan, template))
        self.f.snapshot = self.f.artifact(self.f.files)
        self.f.session = self.f.connect()
        self.f.base = self.f.initialize()
        self.f.capture(width=12)
        page = self.brief(self.f.base)
        self.assertFalse(page['partial'])
        self.assertEqual(page['counts']['measurements'],84)
        basis = page['engineering_basis']
        self.assertIsNotNone(basis)
        self.assertTrue(page['wait_for'])
        self.assertEqual(self.brief(self.f.base,with_cursor=True)['refresh']['reason'],'paged')
        cursor = page['next_page']
        seen,waiters = [],[]
        for _ in range(10):
            self.assertLess(len(canonical(page).encode()),98304)
            self.assertEqual(page['engineering_basis'],basis)
            self.assertEqual(page['measurement_outcome'],'hold')
            seen.extend(x['check_id'] for x in page['measurements'])
            waiters.extend(x['check_id'] for x in page['wait_for'] if 'check_id' in x)
            if not page['next_page']: break
            page = self.brief(self.f.base,page=page['next_page'])
        self.assertFalse(page['next_page'])
        self.assertCountEqual(seen,[c['id'] for c in plan['checks']])
        self.assertCountEqual(waiters,[c['id'] for c in plan['checks'][1:]])
        with self.assertRaises(Fault):
            self.brief(self.f.base,page=cursor+'1')
        self.f.capture(width=19)
        with self.assertRaises(Fault):
            self.brief(self.f.base,page=cursor)
        self.assertEqual(self.brief(self.f.base)['measurement_outcome'],'failed_check')
        self.assertTrue(self.f.call('replay')['matched'])


class NativePages(unittest.TestCase):
    def test_31st_view_participates_in_decision_and_identity(self):
        f = native.EngineeringEvidenceTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.record(f.before,7)
        for i in range(31):
            f.record(f.after,7)
        state = f.after
        def get():
            return f.f.call('get_engineering_context',dict(state_id=state['id'],purpose='verify'))
        view = get()
        self.assertFalse(view['partial'])
        self.assertIsNotNone(view['engineering_basis'])
        self.assertEqual(f.assess()['engineering_evidence']['coverage']['after']['views_scanned'],31)
        f.record(f.after,8)
        updated = get()
        self.assertIn('engineering_evidence:conflicting_observations',updated['gaps'])
        self.assertNotEqual(view['engineering_basis'],updated['engineering_basis'])


class ProjectionEquivalence(unittest.TestCase):
    def test_lineage_matches_all_pairs_reference_on_random_merges(self):
        import random
        from gantry.measurement_lineage import History
        rng = random.Random(237)
        for _ in range(100):
            states, ancestors = {}, {}
            for i in range(40):
                parents = rng.sample(range(i), k=min(i,rng.randint(1,3)))
                states[i] = {'parents':parents, 'session_id':'s'}
                ancestors[i] = set(parents).union(*(ancestors[p] for p in parents))
            graph = History(39)
            graph.read(states,'s',lambda st: None,40)
            self.assertEqual(set(graph.parents),ancestors[39] | {39})
            measured = [k for k in graph.parents if rng.random() < 0.4]
            expected = [k for k in measured if not any(k in ancestors[o] for o in measured)]
            self.assertEqual(graph.frontier(measured),expected)
            for k in measured:
                self.assertEqual(set(graph.intermediates(k)),{i for i in ancestors[39] if k in ancestors[i]})
            self.assertFalse(graph.partial)

    def test_untrusted_cycles_or_missing_witnesses_are_partial(self):
        from gantry.measurement_lineage import History
        for invalid in (0, 1):
            graph = History(0)
            graph.read({0:{'parents':[invalid], 'session_id':'s'}}, 's',lambda st: None,40)
            self.assertTrue(graph.partial)
