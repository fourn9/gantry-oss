"""Scoped publication never grants a worker permanent access to the parent tree."""
import base64
import secrets
import unittest
from unittest.mock import patch

from gantry.model import Fault,digest
from gantry.service import token_hash
from test_development import LocalClient
import test_observation_checkpoint as checkpoint


class NarrowRunner(unittest.TestCase):
    for method in ('setUp','tearDown','call','artifact','policy','connect','detail','contract',
                   'initialize','propose_measurement','execute','bind','interrupt'):
        locals()[method] = getattr(checkpoint.ObservationCheckpoint,method)

    def test_only_approved_inputs_cross_and_other_files_are_preserved(self):
        contract = self.bind()
        client = self.client
        downloads,uploads = [],[]
        class Monitor:
            def call(self,name,args=None,key=None):
                if name=='read_artifact_batch':
                    downloads.extend(p['path'] for p in args['parts'])
                if name=='read_artifact_chunk':
                    downloads.append(args['path'])
                if name=='capture_artifact':
                    uploads.extend(args['files'])
                return client.call(name,args,key)
        result = self.execute(contract,Monitor())
        self.assertCountEqual(downloads,['plan.json','input.txt','probe.py'])
        self.assertFalse(set(uploads)&{'input.txt','probe.py','undeclared.txt','result.json'})
        self.assertFalse((self.folder/'workspace/undeclared.txt').exists())
        self.assertEqual(result['changed_paths'],['result.json'])
        snapshot = result['output_snapshot']
        view = self.call('restore_artifact',{'revision_id':snapshot,'metadata_only':True})['manifest']
        self.assertEqual(view['source']['parent_snapshot'],self.snapshot)
        self.assertEqual(view['source']['observation_step'],result['observation_step'])
        self.assertIn('undeclared.txt',view['files'])
        self.assertEqual(len(view['files']),5)
        self.assertTrue(self.call('replay')['matched'])

    def test_changed_locally_during_recovery_cannot_be_silently_inherited(self):
        contract,j,step = self.interrupt()
        (self.folder/'workspace/input.txt').rename(self.folder/'workspace/renamed.txt')
        with self.assertRaises(Fault) as caught:
            self.execute(contract)
        self.assertEqual(caught.exception.code,'stale_basis')
        self.assertNotEqual(self.detail()['contracts'][0]['status'],'done')

    def test_same_size_damage_to_inherited_blob_fails_closed(self):
        contract,j,step = self.interrupt()
        manifest = self.call('restore_artifact',dict(revision_id=self.snapshot,metadata_only=True))['manifest']
        info = manifest['files']['undeclared.txt']
        blob = self.service.store.blobs/info['hash']
        raw = blob.read_bytes()
        try:
            blob.write_bytes(b'0'*len(raw))
            with self.assertRaises(Fault) as caught:
                self.execute(contract)
            self.assertEqual(caught.exception.code,'integrity_error')
        finally:
            blob.write_bytes(raw)
        with patch('gantry.runner.subprocess.Popen',side_effect=AssertionError('repeated')):
            self.assertEqual(self.execute(contract)['status'],'completed')

    def test_changing_authority_between_publish_and_delivery_cannot_create_child(self):
        contract = self.bind()
        client = self.client
        owner = self
        class Revoke:
            def call(self,name,args=None,key=None):
                if name=='finish_execution':
                    d = owner.detail()['session']
                    owner.call('configure_development',dict(session_id=d['id'],version=d['version'],
                        reason='Pause',**owner.policy('record')))
                return client.call(name,args,key)
        with self.assertRaises(Fault):
            self.execute(contract,Revoke())
        self.assertNotEqual(self.detail()['contracts'][0]['status'],'done')

    def test_failed_process_cannot_publish_older_file_as_measurement(self):
        result = self.execute(self.bind('raise SystemExit(1)'))
        self.assertEqual(result['status'],'failed')
        self.assertEqual(result['output_snapshot'],self.snapshot)
        self.assertFalse(result.get('observation_step'))
        self.assertNotEqual(result['engineering_verdict'],'pass')
        self.assertTrue(self.call('replay')['matched'])

    def worker(self):
        token = secrets.token_hex(32)
        req = dict(member_id='limited',token_hash=token_hash(token),role='service-runner',zones=['root'],
            ledger_id=self.call('workspace_members')['ledger_id'],valid_until=self.service.clock()+100000)
        session = self.detail()['session']
        self.call('grant_workspace_member',dict(request=req,fingerprint=digest(req),
            sessions=[dict(session_id=session['id'],version=session['version'])],reason='Run this check'))
        return LocalClient(self.service,token)

    def test_changed_base_loses_input_reads_while_actor_is_still_a_member(self):
        c = self.bind()
        worker = self.worker()
        started = worker.call('start_execution',{'contract_id':c['id'],'version':c['version']},'start')
        self.assertTrue(started['allowed'])
        args = {'revision_id':self.snapshot,'metadata_only':True}
        worker.call('restore_artifact',args)
        d = self.detail()['session']
        self.call('advance_development',dict(session_id=d['id'],version=d['version'],
            snapshot=self.artifact({'input.txt':'not delegated'}),reason='Replace the input',
            capture={'scope':'new target','missing':[]},unverified=['physical test']))
        self.assertIn('limited',self.detail()['session']['actors'])
        with self.assertRaises(Fault) as caught:
            worker.call('restore_artifact',args)
        self.assertEqual(caught.exception.code,'scope_denied')

    def test_narrow_worker_retains_no_read_authority_on_the_child(self):
        c = self.bind()
        worker = self.worker()
        result=self.execute(c,worker)
        self.assertEqual(result['status'],'completed')
        for revision in (self.snapshot,result['output_snapshot']):
            with self.assertRaises(Fault) as caught:
                worker.call('restore_artifact',{'revision_id':revision,'metadata_only':True})
            self.assertEqual(caught.exception.code,'scope_denied')

    def test_multipart_origin_is_preserved_and_withdrawal_stops_publication(self):
        original=self.artifact
        def make(files):
            if 'undeclared.txt' not in files:
                return original(files)
            part=original({'piece':'other design data'})
            self.part=part
            bits={p:base64.b64encode(v.encode()).decode() for p,v in files.items() if p!='undeclared.txt'}
            return self.call('capture_artifact',dict(files=bits,
                assembled_files={'undeclared.txt':[{'revision_id':part,'path':'piece'}]}))['revision_id']
        self.artifact=make
        first=self.execute(self.bind())
        dest = self.call('restore_artifact',dict(revision_id=first['output_snapshot'],metadata_only=True))
        origin, = dest['manifest']['files']['undeclared.txt']['chunks']
        self.assertEqual(origin['revision_id'],self.part)
        c,_,_=self.interrupt()
        original_artifact=self.service._dev_artifact
        def revoked(s,ref):
            if ref==self.part:
                raise Fault('evidence_invalid','No access to the original part')
            return original_artifact(s,ref)
        with patch.object(self.service,'_dev_artifact',side_effect=revoked):
            with self.assertRaises(Fault) as caught:
                self.execute(c)
            self.assertEqual(caught.exception.code,'evidence_invalid')

    def test_prelaunch_cancellation_preserves_parent_not_partial_tree(self):
        c = self.bind()
        owner = self
        client = self.client
        class Cancel:
            def call(self, name, args=None, key=None):
                if name=='development_state' and owner.detail()['executions']:
                    e = owner.detail()['executions'][0]
                    if e['status']=='running':
                        owner.call('cancel_execution',dict(execution_id=e['id'],reason='Stop before launch'))
                return client.call(name,args,key)
        with patch('gantry.runner.subprocess.Popen',side_effect=AssertionError('launched after cancel')):
            result = self.execute(c,Cancel())
        self.assertEqual(result['status'],'cancelled')
        self.assertEqual(result['output_snapshot'],self.snapshot)
        self.assertNotEqual(result['engineering_verdict'],'pass')
