"""Core measurement provenance, read-time validity and exact-state visibility."""
import copy
import hashlib
import json
import unittest
from unittest.mock import patch
from gantry import measurement_evidence
from gantry.model import Fault, canonical
import test_continuity as fixtures
import test_requirement_traceability as req_tests


def sha(data):
    return hashlib.sha256(data.encode()).hexdigest()


class RunnerMeasurementTests(unittest.TestCase):
    setUp = fixtures.ContinuityTests.setUp
    tearDown = fixtures.ContinuityTests.tearDown
    call = fixtures.ContinuityTests.call
    artifact = fixtures.ContinuityTests.artifact
    policy = fixtures.ContinuityTests.policy
    connect = fixtures.ContinuityTests.connect
    detail = fixtures.ContinuityTests.detail
    contract = fixtures.ContinuityTests.contract
    initialize = fixtures.ContinuityTests.initialize
    start = fixtures.ContinuityTests.start
    finish = fixtures.ContinuityTests.finish
    begin = fixtures.ContinuityTests.begin
    checkpoint = fixtures.ContinuityTests.checkpoint

    requirement = req_tests.TraceabilityIntegrationTests.requirement

    def prepare(self, coverage='declared_complete', ref=None, environment=None, scoped=False):
        self.check = {'id':'width','scope':'placement','components':['part'],'required':True,
            'inputs':['input.txt','probe.py'],'report':'result.json','conditions':{'frame':'bench'},
            'evaluator':{'name':'gauge','version':'1'},'environment':{'model':'fixed'},
            'criteria':[{'metric':'width','unit':'mm','max':15}]}
        if environment is not None: self.check['environment'] = environment
        if ref: self.check['requirement_refs'] = [ref]
        self.files = {'input.txt':'19','probe.py':'probe code','notes.txt':'memo',
            'plan.json':canonical({'version':1,'components':[{'id':'part','role':'guide','assembly':'bench',
                'paths':['input.txt']}],'checks':[self.check]})}
        if scoped:
            plan = json.loads(self.files['plan.json'])
            plan.update(runner_plan_scope='check')
            plan['checks'].append({**self.check, 'id':'neighbor', 'required':False})
            self.files['plan.json'] = canonical(plan)
        self.config = {'plan_path':'plan.json','plan_sha256':sha(self.files['plan.json']),
            'check_id':'width','runtime_files':{'/opt/gauge':'a'*64},'input_coverage':coverage}
        self.recipe = {'argv':['/opt/gauge','probe.py'],'measurement':self.config}
        self.snapshot = self.artifact(self.files)
        self.session = self.connect()
        self.base = self.initialize()
        if ref:
            ctx = {**self.base['context'],'requirement_refs':[ref]}
            cp = self.checkpoint(self.begin(self.base), files=self.files, context=ctx)['state']
            self.select(cp)

    def select(self, st):
        self.call('select_development_state',{'state_id':st['id'],'version':self.detail()['session']['version'],
                                              'reason':'Measure this saved checkpoint'})
        self.base, self.snapshot = st, st['snapshot']

    def record(self, change_receipt=None, omit_capture=False, scope_observation=None, *,
               verdict=None, width=19, requested=False, retry=None, **finish_args):
        detail = self.detail()
        m = next(x for x in detail['milestones'] if x['generation'] == detail['session']['generation'] and x['status']=='pending')
        contract = self.contract()
        contract['completion'].pop('verdict_file')
        if retry:
            c = self.call('retry_contract', dict(contract_id=retry['id'], version=retry['version'], reason='Retry report'))
        elif requested:
            c = self.call('request_engineering_check', dict(state_id=self.base['id'], recipe='test',
                recipe_hash=contract['recipe_hash'], verdict_file='result.json', title='Inspect guide',
                measurement={'plan_path':'plan.json','check_id':'width'},
                acceptance='Guide width is at most 15 mm', rationale='Check fit'))
        else:
            c = self.call('mentor_propose', {'session_id':self.session['id'],'milestone_id':m['id'],
                'input_state':self.base['id'],'evidence':[self.base['id']],'contract':contract})
        e = self.start(c)['execution']
        inputs = {p:sha(self.files[p]) for p in self.check['inputs']}
        report = {k:self.check[k] for k in ('environment','conditions','evaluator')}
        report.update(status='completed',inputs=inputs,limitations=['Recorded bench scope'],
            measurements={'width':{'value':width,'unit':'mm'}})
        if verdict is not None:
            report['verdict'] = verdict
        if 'requirement_refs' in self.check: report['requirement_refs'] = self.check['requirement_refs']
        if scope_observation is not None:
            report['scope_observation'] = scope_observation
        output = canonical(report)
        receipt = {'version':1,'job_id':'job_a','execution_id':e['id'],'plan_path':'plan.json',
            'plan_sha256':self.config['plan_sha256'],'check_id':'width','inputs':inputs,
            'runtime_files':self.config['runtime_files'],'report_path':'result.json','report_sha256':sha(output),
            'problems':[]}
        receipt.update(change_receipt or {})
        logs = self.artifact({'recipe.json':canonical(self.recipe),'measurement.json':canonical(receipt),
            'receipt.json':canonical({'job_id':'job_a','phase':'finished','reason':'completed','exit_code':0})})
        capture = {} if omit_capture else {'logs_snapshot':logs,'measurement_capture':{'plan_path':'plan.json','check_id':'width'}}
        return self.finish(e,output_snapshot=self.artifact({**self.files,'result.json':output}), **capture, **finish_args)

    def view(self, st):
        return self.call('get_development_state', {'state_id':st['id']})['measurement_plan']

    def change(self, **files):
        c = self.begin(self.base, list(self.files))
        return self.checkpoint(c, files={**self.files,**files})['state']

    def test_reuse_narrow_failing_observation_and_explain_changed_evaluator(self):
        self.prepare()
        e = self.record()
        updated = self.change(**{'notes.txt':'new notes'})
        plan = self.view(updated)
        row, = plan['items']
        self.assertFalse(plan['partial'])
        self.assertEqual((row['execution_id'],row['source_state_id'],plan['target_state_id']),
                         (e['id'],self.base['id'],updated['id']))
        self.assertEqual((row['applicability'],row['status']),('reusable','fail'))
        self.assertEqual(row['comparisons'][0]['observation'],{'value':19,'unit':'mm'})
        changed = self.change(**{'probe.py':'new code'})
        row, = self.view(changed)['items']
        self.assertEqual(row['applicability'],'rerun')
        self.assertIn({'path':'probe.py','before':sha('probe code'),'after':sha('new code')},row['changes'])
        self.assertEqual(self.call('get_development_state',{'state_id':changed['id']})['status']['verification'],'unverified')
        self.assertTrue(self.call('replay')['matched'])

    def revise_plan(self, build, approve=True, modify_recipe=None):
        plan = json.loads(self.files['plan.json'])
        build(plan)
        updated = canonical(plan)
        target_recipe = copy.deepcopy(self.recipe)
        target_recipe['measurement']['plan_sha256'] = sha(updated)
        if modify_recipe:
            modify_recipe(target_recipe)
        if approve:
            policy = self.policy()
            policy['recipes']['next'] = sha(canonical(target_recipe))
            self.call('configure_development', {'session_id': self.session['id'],
                'version': self.detail()['session']['version'], 'reason':'Authorize updated check', **policy})
        return self.change(**{'plan.json':updated})

    def test_scoped_change_keeps_old_receipt_only_for_unchanged_check(self):
        self.prepare(scoped=True)
        plan = json.loads(self.files['plan.json'])
        scope = sha(canonical({**plan, 'checks':[self.check]}))
        e = self.record({'check_plan_sha256':scope})
        def sibling(p):
            p['checks'][1]['conditions'] = {'frame':'swivel'}
        target = self.revise_plan(sibling)
        row, = self.view(target)['items']
        self.assertEqual((row['applicability'],row['status'],row['execution_id']),('reusable','fail',e['id']))
        self.assertEqual(row['target_recipe'], 'next')
        self.assertEqual(row['check_plan_sha256'], row['target_check_plan_sha256'])
        def changed(p):
            p['checks'][0]['conditions'] = {'frame':'swivel'}
        row, = self.view(self.revise_plan(changed))['items']
        self.assertEqual(row['applicability'], 'rerun')
        self.assertIn('conditions_changed', row['reasons'])
        self.assertEqual(row['target_conditions'], {'frame':'swivel'})
        for edit in [lambda p: p['components'][0].update(role='shaft'),
                     lambda p: p.update(calibration='revised'),
                     lambda p: p['checks'][0]['criteria'][0].update(max=30)]:
            with self.subTest(edit=edit):
                row, = self.view(self.revise_plan(edit))['items']
                self.assertEqual(row['applicability'], 'rerun')
                self.assertIn('check_definition_changed', row['reasons'])
        added = self.revise_plan(lambda p:p['checks'].append({**self.check,'id':'new-check'}))
        by_id = {row['check_id']: row for row in self.view(added)['items']}
        self.assertEqual(by_id['new-check']['applicability'], 'rerun')
        self.assertIn('no_runner_measurement', by_id['new-check']['reasons'])
        self.assertEqual(by_id['new-check']['plan_path'], 'plan.json')
        row, = self.view(self.revise_plan(sibling, modify_recipe=lambda r:r.update(timeout_seconds=3)))['items']
        self.assertIn('equivalent_target_recipe_unapproved', row['reasons'])
        self.assertEqual(row['applicability'], 'rerun')
        self.assertTrue(self.call('replay')['matched'])

    def test_unattested_legacy_or_incorrect_scope_remains_conservative(self):
        self.prepare(scoped=True)
        self.record()
        target = self.revise_plan(lambda p:p['checks'][1].update(extra='review'))
        row, = self.view(target)['items']
        self.assertEqual(row['applicability'], 'rerun')
        self.assertIn('plan_changed_or_missing',row['reasons'])
        self.record({'check_plan_sha256':'b'*64})
        row, = self.view(self.base)['items']
        self.assertEqual(row['applicability'],'rerun')
        self.assertIn('measurement_scope_mismatch',row['reasons'])

    def test_required_sibling_survives_invalid_source_capture(self):
        self.prepare(scoped=True)
        self.record({'check_plan_sha256':'b'*64})
        target = self.revise_plan(lambda p:p['checks'][1].update(required=True))
        items = {row['check_id']:row for row in self.view(target)['items']}
        self.assertIn('measurement_scope_mismatch',items['width']['reasons'])
        self.assertEqual(items['neighbor']['reasons'], ['no_runner_measurement'])

    def test_corrupt_newest_capture_supersedes_valid_observation(self):
        self.prepare()
        prior = self.record()
        current = self.record({'report_sha256':'f'*64})
        row, = self.view(self.base)['items']
        self.assertEqual(row['execution_id'],current['id'])
        self.assertEqual((row['applicability'],row['status']),('rerun','unknown'))
        self.assertFalse(row['comparisons'])
        self.assertNotEqual(prior['id'],current['id'])

    def test_incomplete_coverage_and_nonzero_exit_are_not_reused(self):
        self.prepare('partial')
        self.record()
        row, = self.view(self.base)['items']
        self.assertIn('input_coverage_partial',row['reasons'])
        self.record(exit_code=3,execution_status='failed')
        row, = self.view(self.base)['items']
        self.assertEqual((row['applicability'],row['status']),('rerun','unknown'))
        self.assertFalse(row['comparisons'])

    def test_studio_activity_tracks_measurements_on_the_open_revision(self):
        ref = self.requirement()
        self.prepare(ref=ref)
        self.record()
        work = self.begin(self.base, list(self.files))
        self.checkpoint(work, files={**self.files, 'notes.txt':'updated'})
        args = {'work_id':work['id'], 'state_id':self.base['id']}
        def poll():
            return self.call('studio_work', {**args, 'activity_only':True})
        before = self.call('studio_work', args)
        original = before['measurement_token']
        self.assertEqual(poll()['measurement_token'], original)
        self.artifact({'unrelated.txt':'independent'})
        self.assertEqual(poll()['measurement_token'], original)
        self.call('configure_development', {'session_id':self.session['id'],
            'version':self.detail()['session']['version'], 'reason':'Change approved recipe',
            **{**self.policy(),'recipes':{'test':'b'*64}}})
        after_recipe = poll()['measurement_token']
        self.assertNotEqual(after_recipe, original)
        self.requirement(ref['revision_id'])
        refreshed = self.call('studio_work', args)
        self.assertNotEqual(refreshed['measurement_token'], after_recipe)
        self.assertEqual(poll()['measurement_token'], refreshed['measurement_token'])
        latest = self.call('studio_work', {'work_id':work['id']})
        self.assertEqual(refreshed['activity_token'], latest['activity_token'])

    def test_new_session_with_identical_manifest_does_not_inherit_measurements(self):
        self.prepare()
        self.record()
        self.session = self.connect()
        other = self.initialize()
        self.assertEqual(self.view(other)['items'], [])

    def test_new_requirement_revision_and_approved_recipe_change(self):
        ref = self.requirement()
        self.prepare(ref=ref)
        self.record()
        newer = self.requirement(ref['revision_id'])
        self.call('configure_development',{'session_id':self.session['id'],'version':self.detail()['session']['version'],
            'reason':'Approve updated instrument',**{**self.policy(),'recipes':{'test':'b'*64}}})
        row = next(i for i in self.view(self.base)['items'] if i['check_id']=='width')
        self.assertEqual(row['applicability'],'rerun')
        self.assertIn('requirement_revision_changed',row['reasons'])
        self.assertIn('approved_recipe_changed',row['reasons'])
        self.assertEqual(row['requirement_changes'],[{'requirement_id':'motion','before':ref['revision_id'],
            'after':newer['revision_id']}])
        self.assertEqual(row['target_recipe_hash'],'b'*64)

    def test_measurements_stay_on_their_branch(self):
        self.prepare()
        original = self.base
        branch = self.change(**{'notes.txt':'private branch notes'})
        self.select(branch)
        self.record()
        peer = self.checkpoint(self.begin(original,['notes.txt']),files={**self.files,'notes.txt':'peer branch'})['state']
        self.assertEqual(self.view(peer)['items'],[])
        self.assertEqual(self.view(original)['items'],[])

    def test_missing_bound_file_and_environment_change(self):
        self.prepare()
        self.record()
        files = dict(self.files)
        del files['probe.py']
        context = copy.deepcopy(self.base['context'])
        context['environment']['python'] = 'changed'
        st = self.checkpoint(self.begin(self.base, ['probe.py']), files=files, context=context)['state']
        row, = self.view(st)['items']
        self.assertIn('state_context_changed',row['reasons'])
        self.assertIn({'path':'probe.py','before':sha('probe code'),'after':None},row['changes'])
        self.assertIn('input_missing',row['reasons'])

    def test_deleted_historical_report_and_invalidated_submission(self):
        self.prepare()
        e = self.record()
        first, = self.view(self.base)['items']
        (self.service.store.blobs/first['report_sha256']).unlink()
        changed, = self.view(self.base)['items']
        self.assertEqual(changed['applicability'],'rerun')
        self.assertIn('source_files_unavailable_or_unchecked',changed['reasons'])
        c = next(c for c in self.detail()['contracts'] if c['id']==e['contract_id'])
        self.call('invalidate_submission', {'contract_id':c['id'],'version':c['version'],'reason':'Withdraw'})
        changed, = self.view(self.base)['items']
        self.assertIn('submission_invalidated',changed['reasons'])

    def test_same_length_damage_in_report_or_receipt_requires_rerun(self):
        self.prepare()
        execution = self.record()
        with self.service.store.connect() as con:
            state = self.service.store.state(con)
            logs = self.service._manifest(state,execution['logs_snapshot'])
        first, = self.view(self.base)['items']
        for sha256 in (first['report_sha256'],logs['measurement.json']['hash'],logs['receipt.json']['hash']):
            with self.subTest(sha256=sha256):
                blob = self.service.store.blobs/sha256
                original = blob.read_bytes()
                try:
                    blob.write_bytes(bytes([original[0] ^ 1]) + original[1:])
                    row, = self.view(self.base)['items']
                    self.assertEqual(row['applicability'],'rerun')
                    self.assertIn('source_evidence_checksum_failed',row['reasons'])
                finally:
                    blob.write_bytes(original)
        with patch.object(measurement_evidence,'MAX_VERIFICATION_BYTES',1):
            row, = self.view(self.base)['items']
        self.assertEqual(row['applicability'],'rerun')
        self.assertIn('source_verification_byte_limit',row['reasons'])

    def test_checksum_budget_is_shared_by_distinct_chunks(self):
        store = self.service.store
        first, second = b'measured', b' value'
        parts = [{'hash':store.put_blob(raw), 'size':len(raw)} for raw in (first,second)]
        info = {'hash':hashlib.sha256(first+second).hexdigest(),'size':len(first+second),'chunks':parts}
        with patch.object(measurement_evidence, 'MAX_VERIFICATION_BYTES',info['size']):
            checks = measurement_evidence._EvidenceFiles(store)
        with patch.object(store,'read_blob',wraps=store.read_blob) as read:
            self.assertIsNone(checks.check(info,True))
            self.assertIsNone(checks.check(parts[0],True))
            self.assertEqual(checks.check({**info,'hash':'f'*64},True),'source_evidence_checksum_failed')
            self.assertEqual(read.call_count,2)
            self.assertEqual(checks.remaining,0)

    def test_unreadable_result_keeps_public_check_without_leaking_receipt(self):
        from gantry.measurement_evidence import measurement_plan
        self.prepare()
        e = self.record()
        with self.service.store.connect() as con:
            s = self.service.store.state(con)
            actor = {'id':'admin','permissions':['read'],'zones':['root']}
            manifest = self.service._manifest(s,self.base['snapshot'])
            real = measurement_evidence._artifact_access
            def access(svc,actor,con,revision):
                if revision == e['logs_snapshot']: raise Fault('unauthorized','Restricted result')
                return real(svc,actor,con,revision)
            with patch.object(measurement_evidence,'_artifact_access',side_effect=access):
                visible = measurement_plan(self.service,s,actor,con,self.base,manifest,
                                           {'checks':[{'id':'width','required':True}]})
        self.assertTrue(visible['partial'])
        row, = visible['items']
        self.assertEqual((row['check_id'],row['applicability'],row['execution_id']),('width','rerun',None))
        self.assertNotIn(e['logs_snapshot'],canonical(visible))
        self.assertNotIn(e['id'],canonical(visible))

    def test_indexed_limits_do_not_reuse_unexamined_ancestors(self):
        self.prepare()
        self.record()
        self.record()
        updated = self.change(**{'notes.txt':'next'})
        with patch.object(measurement_evidence, 'MAX_ROWS',1):
            direct = self.view(self.base)
            inherited = self.view(updated)
        self.assertTrue(direct['partial'] and inherited['partial'])
        self.assertEqual(direct['items'][0]['applicability'],'reusable')
        self.assertIn('measurement_history_partial',inherited['items'][0]['reasons'])

    def test_later_run_without_receipt_cannot_resurrect_prior_result(self):
        self.prepare()
        self.record()
        missing = self.record(omit_capture=True)
        row, = self.view(self.base)['items']
        self.assertEqual(row['execution_id'],missing['id'])
        self.assertEqual((row['applicability'],row['status'],row['comparisons']),('rerun','unknown',[]))

    def test_unknown_environment_preserves_measurement_but_requires_new_check(self):
        self.prepare(environment={'solver_version':'unknown'})
        self.record()
        row, = self.view(self.base)['items']
        self.assertIn('environment_unverified',row['reasons'])
        self.assertEqual((row['applicability'],row['comparisons'][0]['observation']['value']),('rerun',19))
