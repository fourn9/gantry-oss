"""Compare incremental effects to an independent forward walk on the freshest inputs."""
import random
import unittest

import test_engineering_brief as fx
from gantry.engineering_index import Fact, ImpactCache, project, facts_for


def walk(facts, root):
    seen = {root}
    while True:
        more = {key for key,value in facts.items() if value.needs & seen} - seen
        if not more: return frozenset(seen-{root})
        seen |= more


class IndexTests(unittest.TestCase):
    def test_changed_deleted_and_cyclic_dependencies_match_clean_rebuild(self):
        rng = random.Random(4572)
        cache = ImpactCache(4)
        facts, parent = {}, None
        roots = [('file',str(i)) for i in range(7)]
        nodes = [(k,str(i)) for k in ('component','requirement','measurement','check') for i in range(7)]
        for step in range(85):
            key = rng.choice(nodes)
            if step%6==3:
                facts.pop(key,None)
            else:
                facts[key] = Fact(str(step),frozenset(rng.sample(roots+nodes,3)))
            result = cache.update('scope',str(step),[str(step-1)],facts,roots)
            cold = project(None,facts,roots)
            self.assertEqual(cold.effects,result.effects)
            self.assertEqual(cold.reverse,result.reverse)
            for root in roots:
                self.assertEqual(walk(facts,root),result.effects[root])
            if parent:
                self.assertLessEqual(len(result.changed),1)
            parent = result
        self.assertLessEqual(len(cache),4)

    def test_same_state_late_record_changes_version_without_invalidating_another_path(self):
        cache = ImpactCache()
        a,b = ('file','a'),('file','b')
        x,y = ('check','x'),('check','y')
        rows = {x:Fact('v1',frozenset({a})),y:Fact('v2',frozenset({b}))}
        old = cache.update('one','s',[],rows,[a,b])
        rows[x] = Fact('v3',frozenset({a}))
        new = cache.update('one','s',[],rows,[a,b])
        self.assertEqual(new.changed,{x})
        self.assertIs(new.effects[b],old.effects[b])
        self.assertIsNot(new.effects[a],old.effects[a])
        self.assertEqual(cache.update('two','s',[],{},[a,b]).effects[a],frozenset())
        with self.assertRaises(TypeError):
            new.reverse[a] = frozenset()
        with self.assertRaises(AttributeError):
            new.effects[a].add(b)
        cache.clear()
        self.assertEqual(cache.update('one','s',[],rows,[a,b]).effects,new.effects)

    def test_declared_transitive_path_and_requirement_link(self):
        env = {'dependencies':[dict(prerequisite='camera', dependent='motion',inputs={'other':'o'})]}
        projection = dict(
            state={'components':{}, 'context':{'environment':{'engineering':env}}},
            engineering=dict(components=[dict(id='camera',inputs={'mount':'a'}),dict(id='motion',inputs={'control':'b'})],
                             checks=[dict(id='align',inputs={},components=['motion'])]),
            measurement_plan={'items':[]},
            requirement_coverage={'items':[dict(requirement_id='vision',checks=[dict(check_id='align')])]})
        root = ('file','mount')
        graph = project(None,facts_for(projection),[root])
        self.assertEqual(graph.effects[root],{('component','camera'),('component','motion'),
            ('check','align'),('requirement','vision')})


class IndexedReadTests(fx.BriefFixture):
    def test_indirect_change_and_missing_branch_are_visible_after_refresh(self):
        self.scoped()
        self.trace['branches'].pop('load')
        self.capture()
        old = self.read(with_cursor=True)
        target = self.change(**{'pose.txt':'west'})
        view = self.read(target)
        row = next(i for i in view['impacts'] if i['path']=='pose.txt')
        self.assertIn({'plan_path':'plan.json','check_id':'width'},row['measurements'])
        self.assertEqual(view['missing_dependencies'][0]['missing_branches'],['load'])
        self.service._impact_index.clear()
        self.assertEqual(self.read(target),view)
        delta = self.read(target,since=old['refresh']['cursor'])
        self.assertEqual(delta['missing_dependencies'],view['missing_dependencies'])
        self.assertTrue(self.call('replay')['matched'])


class ComponentTests(unittest.TestCase):
    def test_parent_revert_insertion_deletion_and_corrupt_hint_equal_full_rebuild(self):
        from gantry.engineering_index import ComponentIndex
        from gantry.development import in_scope
        from gantry.model import digest
        tree = [dict(id='all',paths=['cad/'],editable=True),
                dict(id='root',paths=[],editable=False),
                dict(id='mount',paths=['cad/i/a','cad/i/'],editable=True),
                dict(id='ref',paths=['other'],editable=False,external_uri='ref'),
                dict(id='missing',paths=['no-file'],editable=False)]
        base = {'cad/i/a':{'hash':'1'},'cad/body':{'hash':'2'},'ignore':{'hash':'1'}}
        first = {**base,'cad/i/a':{'hash':'3'},'cad/new':{'hash':'6'}}
        second = {**base,'cad/i/x':{'hash':'7'}}
        del second['cad/body']
        parent = None
        service = ComponentIndex()
        for step, files in enumerate((base,first,second,base,first)):
            if step == 3:
                parent['components']['mount']['version'] = 'corrupted'
            actual = service.build('factory',str(step),tree,files,parent)
            for part in tree:
                paths = sorted(p for p in files if in_scope(p,part['paths']))
                item = actual[part['id']]
                self.assertEqual(item['files'],paths)
                self.assertEqual(item['version'],digest({p:files[p]['hash'] for p in paths}))
            self.assertEqual(actual, ComponentIndex().build('factory',str(step),tree,files))
            parent = dict(id=str(step),hierarchy=tree,components=actual)
        self.assertEqual(actual['root']['storage'],'structure_only')
        self.assertEqual(actual['missing']['storage'],'not_acquired')
        self.assertEqual(actual['ref']['storage'],'external_reference_only')
