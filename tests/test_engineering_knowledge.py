"""Original files are separate from shared, conditional organizational advice."""
import unittest

from gantry.model import Fault
from gantry.interfaces import ENGINEERING, APP
from gantry.service import Service
import test_crew_memory_integrity as fx


class KnowledgeTests(unittest.TestCase):
    setUp = fx.CrewMemoryIntegrityTests.setUp
    task = fx.CrewMemoryIntegrityTests.task
    teach = fx.CrewMemoryIntegrityTests.teach
    reflect = fx.CrewMemoryIntegrityTests.reflect
    finish = fx.CrewMemoryIntegrityTests.finish

    def find(self, query='clamp', task=None, role='mechanical', **extra):
        c = self.c
        args = {**dict(state_id=c.base['id'],query=query),**extra}
        if task: args['task_id'] = task['id']
        client = c.owner if role=='owner' else c.clients[role]
        return client.call('search_engineering_knowledge',args)

    def test_primary_only_and_combined_queries_preserve_provenance(self):
        self.assertIn('search_engineering_knowledge',ENGINEERING & Service.READS)
        self.assertNotIn('search_engineering_knowledge',APP)
        mid = self.teach()
        task = self.task('mechanical')
        plain = self.find('mechanical')
        self.assertEqual(plain['lessons'],[])
        self.assertEqual(plain['originals'][0]['path'],'mechanical.txt')
        self.assertEqual(plain['organization'],'not_requested')
        combined = self.find('mechanical',task)
        item = next(r for r in combined['lessons'] if r['id']==mid)
        self.assertEqual(combined['organization'],'team')
        self.assertEqual(item['kind'],'derived_advice')
        self.assertEqual(item['source']['snapshot'],self.c.base['snapshot'])
        self.assertEqual(item['source']['inputs']['mechanical.txt'],plain['originals'][0]['sha256'])
        self.assertTrue(item['source']['reflection_id'])
        self.assertEqual(len(item['revision']),64)
        self.assertEqual(item['when_not_to_use'],['New geometry'])
        self.assertEqual(self.find('SPACERS',task,role='owner')['lessons'][0]['id'],mid)
        self.assertFalse(combined['independent_verification'])
        self.assertTrue(self.c.owner.call('replay')['matched'])

    def test_text_matching_is_explicit_and_returns_handles_instead_of_bodies(self):
        self.assertEqual(self.find('1',role='owner')['originals'],[])
        hits = self.find('1',role='owner',text=True)['originals']
        self.assertEqual({h['path'] for h in hits},{'mechanical.txt','control.txt'})
        self.assertTrue(all(h['line']==1 and h['match']=='text' and 'content' not in h for h in hits))

    def test_lookup_cannot_impersonate_another_role_or_cross_the_target(self):
        self.teach()
        task = self.task('mechanical')
        with self.assertRaises(Fault) as e:
            self.find(task=task,role='control')
        self.assertEqual(e.exception.code,'unauthorized')
        with self.assertRaises(Fault):
            self.find('  ',task)
        other = self.c.owner.call('connect_development', {
            'title':'Other project','snapshot':self.c.base['snapshot'],'constraints':[], 'requirements':[],
            'capture':{'scope':'local','missing':[]},'unverified':[],**self.c.policy})
        state = self.c.owner.call('initialize_continuity',{'session_id':other['id'],'version':other['version'],
            'hierarchy':self.c.base['hierarchy'],'context':self.c.base['context'],'summary':'Other fixture'})
        with self.assertRaises(Fault) as e:
            self.find(task=task,state_id=state['id'])
        self.assertEqual(e.exception.code,'scope_denied')

    def test_contradiction_marks_prior_lesson_for_reassessment_even_if_query_excludes_it(self):
        mid = self.teach()
        self.teach(observation='The fixture changed',strategy='Inspect routing',contradicts=[mid])
        result = self.find('spacers',self.task('mechanical'))
        item, = result['lessons']
        self.assertEqual(item['id'],mid)
        self.assertIn('replacement_or_contradiction',item['invalidation'])
        self.assertEqual(item['use'],'recheck')

    def test_withheld_correction_never_turns_an_updated_lesson_into_a_clean_one(self):
        from unittest.mock import patch
        mid = self.teach()
        new = self.teach(observation='Withdrawn details',strategy='Check routing',contradicts=[mid])
        task = self.task('mechanical')
        lookup = self.c.service._learning_source
        def restricted(s,actor,selected,key):
            if key==new:
                raise Fault('unauthorized','Cannot inspect this source')
            return lookup(s,actor,selected,key)
        with patch.object(self.c.service,'_learning_source',side_effect=restricted):
            found = self.find('spacers',task)
        self.assertNotIn(new,str(found))
        self.assertNotIn('Withdrawn details',str(found))
        self.assertEqual(found['lessons'][0]['use'],'recheck')
