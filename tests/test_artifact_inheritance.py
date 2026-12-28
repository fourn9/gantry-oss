"""An exact parent, not a best-effort filesystem diff, determines the output."""
import base64
import unittest

from gantry.model import digest, Fault
import test_continuity as fixtures


class InheritedCaptures(unittest.TestCase):
    def setUp(self):
        f = self.f = fixtures.ContinuityTests()
        f.setUp()
        self.addCleanup(f.tearDown)
        self.state = f.checkpoint(f.begin(f.initialize(),['input.txt','data/']),
                                  files={'input.txt':'keep','data/a':'before','data/b':'remove'})['state']
        self.change = f.begin(self.state,['data/'])
        self.before = f.call('get_development_state',dict(state_id=self.state['id']))['manifest']
        self.parent = dict(change_id=self.change['id'],version=self.change['version'],
            revision_id=self.state['snapshot'],manifest_sha256=digest(self.before),remove=[])

    def save(self, files=None, assembled=None, **changes):
        return self.f.call('capture_artifact',dict(files=files or {},assembled_files=assembled or {},
                                                  parent=dict(self.parent,**changes)))

    def test_content_and_provenance_reconstruct_the_exact_full_encoding(self):
        raw = self.f.artifact({'part':'before','new':'added'})
        refs = {'data/a':[dict(revision_id=raw,path='part')],'data/c':[dict(revision_id=raw,path='new')]}
        full = self.f.call('capture_artifact',dict(files={},assembled_files={
            **refs,'input.txt':[dict(revision_id=self.state['snapshot'],path='input.txt')]}))
        delta = self.save(assembled=refs,remove=['data/b'],link_plain=True)
        self.assertEqual(delta['data']['files'],full['data']['files'])
        def root(rev):
            with self.f.service.store.connect() as con:
                return con.execute('SELECT root FROM artifact_roots WHERE revision_id=?',(rev,)).fetchone()[0]
        self.assertEqual(root(delta['revision_id']),root(full['revision_id']))
        details = delta['data']['inheritance']
        self.assertEqual(details['content_edits'],1)
        self.assertEqual(details['reference_edits'],2)
        self.assertEqual(details['removed'],1)
        state = self.f.checkpoint(self.change,snapshot=delta['revision_id'])['state']
        self.assertEqual(state['parents'],[self.state['id']])
        self.assertEqual(self.f.call('get_development_state',dict(state_id=self.state['id']))['manifest'],self.before)
        self.assertTrue(self.f.call('replay')['matched'])

    def test_keep_by_default_remove_only_by_name_and_reject_stale_parent(self):
        saved = self.save(remove=['data/a'])
        self.assertEqual(saved['data']['files'],{k:v for k,v in self.before.items() if k!='data/a'})
        self.f.checkpoint(self.change,files={'input.txt':'keep','data/a':'other'})
        for op in (lambda:self.save(remove=['data/a']),
                   lambda:self.f.checkpoint(dict(self.change,version=2),snapshot=saved['revision_id'])):
            with self.assertRaises(Fault) as caught:
                op()
            self.assertEqual(caught.exception.code,'stale_basis')

    def test_remove_and_put_are_disjoint_and_ownership_is_checked(self):
        for args in (dict(remove=['input.txt']), dict(remove=['data/b','data/b']), dict(remove=['data/z']),
                     dict(remove=['data/b'],files={'data/b':'YQ=='}),dict(manifest_sha256='a'*64),
                     dict(files={'data/B':'YQ=='}),dict(files={'data/a/leaf':'YQ=='})):
            with self.subTest(args), self.assertRaises(Fault):
                self.save(**args)

    def test_corrupted_unchanged_content_blocked_at_both_boundaries(self):
        result = self.save(files={'data/a':base64.b64encode(b'after').decode()})
        blob = self.f.service.store.blobs/self.before['input.txt']['hash']
        blob.write_bytes(b'same')
        for op in (lambda:self.save(remove=['data/a']),
                   lambda:self.f.checkpoint(self.change,snapshot=result['revision_id'])):
            with self.assertRaises(Fault) as caught:
                op()
            self.assertEqual(caught.exception.code,'integrity_error')

    def test_verify_once_per_content_but_validate_every_origin_on_each_save(self):
        from unittest.mock import patch
        from gantry.artifact_parent import verify_files
        store = self.f.service.store
        plain = self.before['input.txt']
        ref = dict(plain, revision_id=self.state['snapshot'], path='input.txt')
        same = dict(plain, chunks=[ref])
        actor = {'id':'admin','permissions':['read'],'zones':['root']}
        with store.connect() as con:
            state = store.state(con)
            def check(link):
                verify_files(self.f.service,state,actor,'root',{'part':plain,'link':link})
            with patch.object(store,'read_blob',wraps=store.read_blob) as reader:
                check(same)
                self.assertEqual(reader.call_count,1)
                check(same)
                self.assertEqual(reader.call_count,2)
            invalid = [dict(same,chunks=[dict(ref,path='data/b')]),
                       dict(same,hash='b'*64),dict(same,size=plain['size']+1),
                       dict(same,chunks=[dict(ref,revision_id='missing')]),
                       dict(same,chunks=[ref,ref],size=plain['size']*2)]
            for damaged in invalid:
                with self.subTest(damaged=damaged), self.assertRaises(Fault):
                    check(damaged)
            (store.blobs/plain['hash']).write_bytes(b'same')
            with self.assertRaises(Fault):
                check(same)
