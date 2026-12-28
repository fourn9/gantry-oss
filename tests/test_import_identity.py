import unittest
from unittest.mock import patch

from gantry.integrations.bundle import make_bundle,write_bundle
from gantry.integrations.publication import publish
import test_external_integrations_core as external
import test_production_inputs as platform


class Imports(unittest.TestCase):
    def setUp(self):
        self.f = external.PublicationTests()
        self.f.setUp()
        self.addCleanup(self.f.tearDown)

    def test_preflight_does_not_leave_two_orphan_artifacts(self):
        state,c,path,_ = self.f.prepare()
        client = self.f.client
        call = client.call
        writes = []
        def limit(command,*args,**kwargs):
            if command=='capture_artifact':
                writes.append(command)
            out=call(command,*args,**kwargs)
            if command=='get_development_state':
                out['state']['context']['environment']['external_sources']={str(i):{} for i in range(100)}
            return out
        with patch.object(client,'call',side_effect=limit):
            self.f.fault('acquisition_limit',lambda:publish(client,state['id'],c['id'],c['version'],path,'preflight'))
        self.assertEqual(writes,[])

    def test_stable_identity_preserves_native_job_names_and_state_ids(self):
        state,_,_,ref = self.f.prepare()
        c = self.f.begin(state,['imports/'])
        for i,part in enumerate(('left','left','right')):
            b = make_bundle('python',f'export_{i}',{'same.json':b'{}'},[ref],source_revision=str(i))
            path = self.f.root/f'tool{i}'
            write_bundle(path,b)
            out = publish(self.f.client,state['id'],c['id'],c['version'],path,f'key-{i}',
                          object_id=part,job_id=f'job{i}')
            state,c = out['state'],out['change']
            sources = state['context']['environment']['external_sources']
            self.assertEqual(len(sources),1+(i==2))
            self.assertEqual(sources[part]['native_source_id'],f'export_{i}')
            self.assertEqual(sources[part]['job_id'],f'job{i}')
            self.assertEqual(sources[part]['source_revision'],str(i))
        trace=self.f.call('get_change_trace',{'change_id':c['id']})
        self.assertCountEqual([v['job_id'] for v in trace['imports']],['job0','job1','job2'])
        self.assertEqual(trace['imports'][-1]['state_id'],state['id'])
        self.assertTrue(self.f.call('replay')['matched'])


class AppJobs(unittest.TestCase):
    def test_import_receipts_are_immutable_and_never_move_the_head(self):
        f = platform.Inputs()
        f.setUp()
        self.addCleanup(f.doCleanups)
        first = f.submit('cad','2','1',job_id='one')
        second = f.submit('cad','2','1',job_id='two')
        self.assertEqual(first['id'],second['id'])
        self.assertEqual(first['snapshot'],second['snapshot'])
        self.assertNotEqual(first['import_job'],second['import_job'])
        f.deny('conflict','submit_tool_revision',token=f.app, project_id=f.pid, source='internal',
               object_id='cad',revision='3',expected_revision='2',category='cad',files={'a':'YQ=='},
               summary='Same job',job_id='one')
        result=f.call('get_tool_revision',token=f.app,project_id=f.pid,source='internal',object_id='cad',job_id='one')
        self.assertEqual({k:v for k,v in first.items() if k not in ('seq','event_id')},result)
        f.args['inputs'][0].update(revision_id=second['id'],job_id='two')
        bundle = f.call('compose_tool_inputs',token=f.app,**f.args)
        self.assertEqual(bundle['inputs'][0]['job_id'],'two')
        state=f.configure(bundle['snapshot'])
        info=f.call('get_engineering_context',state_id=state,token=f.agent)
        self.assertEqual(info['tool_inputs']['inputs'][0]['job_id'],'two')
        self.assertTrue(f.call('replay')['matched'])


def trials():
    return [dict(attempt_id='a'+str(i),procedure='solver-2',input_sha256=str(i)*64,proof_sha256='b'*64,
            target={'name':'volume','value':'50','unit':'mm3'},
            parameter={'name':'depth','value':str(i),'unit':'mm'},
            observation={'name':'volume','value':str(25*i),'unit':'mm3'},
            status='completed',target_result='inside' if i==2 else 'outside') for i in (1,2)]


class ToolAttempts(unittest.TestCase):
    def test_platform_records_attempts_apart_from_native_revision(self):
        f = platform.Inputs()
        f.setUp()
        self.addCleanup(f.doCleanups)
        one = f.submit('cad','2','1',job_id='one',attempts=trials())
        second = f.submit('cad','2','1',job_id='two',attempts=trials()[:1])
        self.assertEqual(one['id'],second['id'])
        self.assertEqual(len(one['import_job']['attempts']),2)
        f.deny('conflict','submit_tool_revision',token=f.app, project_id=f.pid,source='internal',
               object_id='cad',revision='2',expected_revision='1',category='cad',files={'input.txt':'Y2FkMg=='},
               summary='Native export',job_id='one',attempts=trials()[:1])
        f.args['inputs'][0].update(revision_id=one['id'],job_id='one')
        bundle = f.call('compose_tool_inputs',token=f.app,**f.args)
        state=f.configure(bundle['snapshot'])
        trace=f.call('get_change_trace',token=f.agent,state_id=state)
        self.assertEqual([r['target_result'] for r in trace['external_attempts']],['outside','inside'])
        self.assertFalse(any(r['verification'] for r in trace['external_attempts']))
        self.assertTrue(f.call('replay')['matched'])

    def test_cli_bundle_exposes_separate_trials_and_protects_non_adjacent_job_identity(self):
        f=external.PublicationTests()
        f.setUp()
        self.addCleanup(f.tearDown)
        state,_,_,ref = f.prepare()
        c = f.begin(state,['imports/'])
        def push(i,job,rev,attempts):
            b = make_bundle('python',f'run_{i}',{'measure.json':str(i).encode()},[ref],source_revision=rev)
            path = f.root/f'trial{i}'
            write_bundle(path,b)
            return publish(f.client,state['id'],c['id'],c['version'],path,'upload-'+str(i),
                           object_id='housing',job_id=job,attempts=attempts)
        for i in (1,2):
            out=push(i,'job'+str(i),str(i),trials())
            state,c=out['state'],out['change']
        trace=f.call('get_change_trace',{'change_id':c['id']})
        self.assertEqual([x['job_id'] for x in trace['external_attempts']],['job1','job1','job2','job2'])
        item=trace['external_attempts'][-1]
        self.assertEqual((item['state_id'],item['revision'],item['verification']),(state['id'],'2',False))
        f.fault('conflict',lambda:push(3,'job1','3',trials()))
        f.fault('conflict',lambda:push(4,'job4','1',trials()))
        f.fault('invalid_input',lambda:push(5,'job5','5',trials()+trials()))
        f.fault('invalid_input',lambda:push(6,'job6','6',[dict(trials()[0],status='failed')]))
        self.assertTrue(f.call('replay')['matched'])
