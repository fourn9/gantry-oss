"""Source-linked collaboration in the ordinary customer action loop."""
import json
import unittest

import test_crew_runtime as fixtures
from gantry.model import Fault


class ReferenceTransferTests(unittest.TestCase):
    def setUp(self):
        self.c = fixtures.CrewRuntimeTests()
        self.c.setUp()
        self.addCleanup(self.c.tearDown)
        c = self.c
        for name in ('designer','control'):
            c.enable_loop(name)
        self.before = '{"angle":0,"label":"keep"}'
        change = c.owner.call('begin_change', {'state_id':c.base['id'],'assignee':'admin','title':'Setup',
            'purpose':'Fixture','dependencies':[],'write_scope':['mechanical.txt','control.txt']})
        self.state = c.owner.call('checkpoint_change', {'change_id':change['id'],'version':change['version'],
            'snapshot':c.artifact({'mechanical.txt':self.before,'control.txt':'{"target":-13.125}'}),
            'rationale':'Frozen inputs','summary':'Sensor fixture','work_status':'working','unfinished':[],
            'capture':{'scope':'Fixture','missing':[]}})['state']['id']
        self.client = c.clients['designer']

    def action(self, name, args):
        return {'output':{'action':name,'rationale':'Fixture','arguments_json':json.dumps(args)}}

    def extract(self):
        return self.action('extract_evidence', {'subject_id':'assembly','profile':'axis',
            'path':'control.txt','fields':[{'name':'required','pointer':'/target','unit':'deg'}]})

    def request(self):
        c=self.c
        task = c.task('designer', state_id=self.state)
        def ask(ctx,*_):
            if not ctx['round']:
                return self.action('ask', {'to_bot_id':'control','question':'Which axis angle?',
                                           'evidence':[self.state]})
            return self.action('finish', c.answer(status='waiting'))
        with c.worker('designer',ask) as worker:
            self.assertEqual(worker.tick()[0]['task']['status'],'waiting')
        def reply(ctx,*_):
            if not ctx['round']:
                return self.extract()
            self.assertEqual(ctx['round'],1,ctx['last_result'])
            ref = {'action_id':ctx['actions'][0]['id'],'field':'required'}
            return self.action('finish',c.answer(summary='See the pinned reference',observation_refs=[ref]))
        with c.worker('control',reply) as worker:
            self.assertEqual(worker.tick()[0]['task']['status'],'completed')
        return task

    def test_peer_transfer_after_explicit_resolution_without_retyping_the_value(self):
        c = self.c
        task = self.request()
        calls=[]
        def resume(ctx,*_):
            question=ctx['consultations'][0]
            delivery=question['response_report']
            self.assertEqual(delivery['state_id'],self.state)
            self.assertEqual(delivery['evidence_id'],question['answer_id'])
            ref = delivery['observations'][0]
            args = {'action_id':ref['action_id'],'field':'required','unit':'deg','path':'mechanical.txt','pointer':'/angle'}
            calls.append(ctx['last_result'])
            if ctx['round']==0:
                return self.action('apply_observation',args)
            if ctx['round']==1:
                self.assertEqual(ctx['last_result']['error'],'evidence_required')
                return self.action('resolve',{'message_id':question['id'],'reason':'Reviewed observation',
                    'evidence':[question['answer_id']]})
            if ctx['round']==2:
                return self.action('apply_observation',{**args,'unit':'rad'})
            if ctx['round']==3:
                self.assertEqual(ctx['last_result']['error'],'evidence_required')
                return self.action('apply_observation',args)
            if ctx['round']==4:
                self.assertEqual(ctx['last_result']['source_state_id'], self.state)
                self.assertEqual(json.loads(ctx['files']['mechanical.txt']),{'angle':-13.125,'label':'keep'})
                return self.action('apply_observation',args)
            self.assertEqual(ctx['round'],5)
            self.assertEqual(ctx['last_result']['error'],'evidence_required')
            return self.action('finish', c.answer())
        with c.worker('designer',resume) as worker:
            res = worker.tick()
            self.assertEqual(res[0]['task']['status'],'completed',res)
        view = self.client.call('get_bot_task',{'task_id':task['id']})
        self.assertEqual(len(view['own_change']['checkpoints']),1)
        saved = self.client.call('list_persistent_memories', {'bot_id':'designer'})
        memory = next(m for m in saved['items'] if m.get('job_id') == task['id'] and m['capture_counts']['changed'])
        self.assertIn('control.txt',memory['paths'])
        self.assertTrue(c.owner.call('replay')['matched'])

    def test_batch_pins_only_observed_files_and_model_sees_no_executable(self):
        c = self.c
        task = c.task('designer', state_id=self.state)
        def read(ctx,*_):
            self.assertIn('fixture',ctx['available_tools'])
            self.assertNotIn('argv',ctx['available_tools']['fixture'])
            if not ctx['round']:
                return self.action('observe', {'requests':[
                    {'action':'read','arguments':{'path':'control.txt'}},
                    {'action':'read','arguments':{'path':'missing.txt'}}]})
            self.assertEqual(ctx['round'],1)
            return self.action('finish',c.answer())
        from gantry.bot_worker import environment_manifest
        c.configs['designer']['local_tools']={'fixture':{'argv':['/private/unused'], 'timeout_seconds':2}}
        rt = c.owner.call('get_persistent_bot',{'bot_id':'designer'})['runtime']
        c.owner.call('configure_bot_runtime', {'bot_id':'designer','principal_id':'designer','enabled':True,
            'version':rt['version'],'environment':environment_manifest(c.configs['designer'])})
        with c.worker('designer',read) as w:
            self.assertEqual(w.tick()[0]['task']['status'],'completed')
        saved = self.client.call('list_persistent_memories',{'bot_id':'designer'})
        item = next(m for m in saved['items'] if m.get('job_id')==task['id'])
        self.assertEqual(item['paths'],['control.txt'])

    def test_cannot_relabel_a_read_or_fabricate_an_observation(self):
        c = self.c
        task = c.task('designer', state_id=self.state)
        with c.worker('designer') as worker:
            claim = c.claim(worker, task, 'designer')
            ref = {'task_id':task['id'],'fence':claim['task']['fence']}
            action = self.client.call('record_bot_action', {**ref,'kind':'extract_evidence',
                'details':{'result':{'id':'view_invented','fields':[{'name':'required','value':99}]}}})
            report = c.answer(observation_refs=[{'action_id':action['id'],'field':'required'}])
            report.pop('edits')
            with self.assertRaises(Fault) as caught:
                self.client.call('finish_bot_task',{**ref,'report':report})
            self.assertIn(caught.exception.code,('evidence_required','not_found'))
