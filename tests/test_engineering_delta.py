"""Cursor resets never confer prior access or manufacture missing rows."""
import unittest
import copy
from unittest.mock import patch

import test_engineering_brief as fixture
from gantry.model import Fault, canonical


class Delta(fixture.BriefFixture):
    def _same(self, old, delta, fresh):
        from gantry.api import apply_engineering_delta
        self.assertEqual(delta['refresh']['mode'],'delta')
        restored = apply_engineering_delta(old,delta)
        self.assertEqual({k:v for k,v in restored.items() if k!='refresh'},fresh)

    def test_only_late_evidence_is_resent_and_dependencies_remain_visible(self):
        self.scoped()
        self.capture()
        old = self.read(with_cursor=True)
        delta = self.read(since=old['refresh']['cursor'])
        self.assertEqual(delta['measurements'],[])
        self.assertEqual(delta['gaps'],old['gaps'])
        self._same(old,delta,self.read())
        e = self.capture()
        latest = self.read(since=old['refresh']['cursor'])
        self.assertEqual(latest['measurements'][0]['execution_id'],e['id'])
        self._same(old,latest,self.read())
        with self.assertRaises(Fault):
            from gantry.api import apply_engineering_delta
            apply_engineering_delta(latest,delta)

    def test_missing_invalid_wrong_purpose_session_and_expired_reset(self):
        self.scoped()
        self.capture()
        old = self.read(with_cursor=True)
        token = old['refresh']['cursor']
        self.assertNotIn('pose.txt', token)
        for cursor in (token[:-4]+'!bad',token[:35], 'garbage','zzzz', ''):
            self.assertEqual(self.read(since=cursor)['refresh']['mode'],'full')
        self.assertEqual(self.read(purpose='plan',since=token)['refresh']['mode'],'full')
        with patch.object(self.service,'clock',return_value=self.service.clock()+2*86400000):
            self.assertEqual(self.read(since=token)['refresh']['mode'],'full')
        self.session = self.connect()
        other = self.initialize()
        reply = self.read(other,since=token)
        self.assertEqual(reply['refresh']['mode'],'full')
        self.assertNotIn(self.base['id'],canonical(reply))
        self.assertEqual(reply['measurements'],[])

    def test_same_state_requirement_change_and_invalidation(self):
        ref = self.requirement()
        self.prepare(ref=ref)
        e = self.record()
        old = self.read(with_cursor=True)
        self.requirement(ref['revision_id'])
        delta = self.read(since=old['refresh']['cursor'])
        self.assertEqual(delta['requirements'][0]['status'],'needs_review')
        self._same(old, delta, self.read())
        current = self.read(with_cursor=True)
        c = next(c for c in self.detail()['contracts'] if c['id']==e['contract_id'])
        self.call('invalidate_submission', {'contract_id':c['id'],'version':c['version'],'reason':'withdraw'})
        delta = self.read(since=current['refresh']['cursor'])
        self.assertIn('submission_invalidated',delta['measurements'][0]['reasons'])
        self._same(current,delta,self.read())

    def test_deletion_and_changed_target_are_reconstructable_with_no_ghost_rows(self):
        self.scoped()
        self.capture()
        before = self.change(**{'notes.txt':'update'})
        prior = self.read(before,with_cursor=True)
        files = {k:v for k,v in self.files.items() if k!='pose.txt'}
        target = self.checkpoint(self.begin(self.base,list(self.files)), files=files)['state']
        delta = self.read(target,since=prior['refresh']['cursor'])
        self.assertTrue(delta['refresh']['removed']['changes'])
        self.assertEqual(delta['measurements'][0]['decision'],'hold')
        self.assertIn('scope_dependency_missing',delta['measurements'][0]['reasons'])
        self._same(prior,delta,self.read(target))

    def test_old_cursor_cannot_restore_a_redacted_receipt_or_an_incomplete_page(self):
        from gantry import measurement_evidence
        self.scoped()
        e = self.capture()
        old = self.read(with_cursor=True)
        original = measurement_evidence._artifact_access
        def restrict(svc,actor,con,revision):
            if revision==e['logs_snapshot']:
                raise Fault('unauthorized','restricted')
            return original(svc,actor,con,revision)
        with patch.object(measurement_evidence,'_artifact_access',side_effect=restrict):
            reply = self.read(since=old['refresh']['cursor'])
        self.assertEqual(reply['refresh']['mode'],'full')
        self.assertTrue(reply['partial'])
        self.assertIsNone(reply['refresh']['cursor'])
        self.assertNotIn(e['id'],canonical(reply))

    def test_corrupt_local_basis_cannot_be_silently_patched(self):
        from gantry.api import apply_engineering_delta
        self.scoped()
        self.capture()
        full = self.read(with_cursor=True)
        update = self.read(since=full['refresh']['cursor'])
        tampered = copy.deepcopy(full)
        tampered['measurements'][0]['status'] = 'pass'
        with self.assertRaises(Fault):
            apply_engineering_delta(tampered,update)
        self.assertLess(len(canonical(update).encode()),98304)

    def test_credential_scope_change_forces_reset(self):
        self.scoped()
        self.capture()
        token = self.read(with_cursor=True)['refresh']['cursor']
        authenticate = self.service._authenticate
        def narrowed(*args):
            return {**authenticate(*args),'allowed_commands':['get_engineering_context']}
        with patch.object(self.service,'_authenticate',side_effect=narrowed):
            reply = self.read(since=token)
        self.assertEqual(reply['refresh']['mode'],'full')
        self.assertNotIn('removed',reply['refresh'])
