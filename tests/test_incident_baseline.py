"""Field evidence, working references and durable continuation via public commands."""
import secrets
import unittest
import test_product as product
import test_autonomy as autonomy
import test_service as ledger
from gantry.model import Fault, digest
from gantry.service import token_hash


class IncidentBaselineTests(unittest.TestCase):
    setUp = product.ProductTests.setUp
    tearDown = product.ProductTests.tearDown
    call = product.ProductTests.call
    integration = product.ProductTests.integration
    upload = product.ProductTests.upload
    session = product.ProductTests.session
    assertFault = ledger.LedgerTests.assertFault

    def setup_field(self):
        self.primary = self.session()['state']
        self.call('save_project', {**{k:self.project[k] for k in ('name','description','version')},
            'project_id':self.project['id'], 'baseline_state':self.primary['id']})
        self.report = dict(integration_id=self.integration()['id'], source_event_id='fault-1',
            title='Position drift',body='Field return',unit='unit17',occurred_at='2026-01-10T12:00:00Z',
            observed_configuration={'hardware':'rev B'})
        self.open = dict(project_id=self.project['id'],title='Investigate drift',goal='Identify cause')

    def observe(self, slots, at='2026-01-09T12:00:00Z', source='telemetry'):
        config = self.call('record', {'type':'configuration','data':{'slots':slots}})
        return self.call('record', {'type':'configuration_observation','data':{'unit':'unit17',
            'source':source,'configuration':config['revision_id'],'occurred_at':at}})

    def register_unit(self):
        p = self.call('propose',{'title':'Register test unit','changes':[{'id':'unit17','type':'unit',
            'data':{'project_id':self.project['id']}}]})
        ledger.LedgerTests.submit(self,p)
        ledger.LedgerTests.approve(self,p)
        ledger.LedgerTests.commit(self,p)

    def test_unknown_requires_explicit_scoped_working_baseline(self):
        self.setup_field()
        signal=self.call('ingest_signal',self.report)
        args=dict(self.open,signal_id=signal['id'],source_revision=signal['revision_id'])
        read=self.call('get_signal',{'signal_id':signal['id']})['incident']
        self.assertEqual(read['fields']['hardware']['evidence'][0]['revision_id'],signal['revision_id'])
        self.assertEqual(read['fields']['firmware']['status'],'unknown')
        self.assertFault('baseline_missing',lambda:self.call('create_product_session',args))
        selection=self.call('create_product_session',dict(args,incident_basis=read['basis_id'],state_id=self.primary['id']))
        pinned=selection['link']['incident']
        self.assertEqual(pinned['basis_kind'],'working_reference')
        self.assertEqual(pinned,selection['state']['incident'])
        updated=self.call('ingest_signal',dict(self.report,observed_configuration={'hardware':'rev C'}))
        self.assertFault('stale_basis',lambda:self.call('create_product_session',dict(args,state_id=self.primary['id'])))
        detail=self.call('session_details',{'session_id':selection['session']['id']})
        self.assertEqual(detail['link']['incident'],pinned)
        self.assertEqual(detail['investigated_source']['revision_id'],signal['revision_id'])
        self.assertEqual(detail['investigated_source']['observed_configuration'],self.report['observed_configuration'])
        self.assertEqual(detail['source']['revision_id'],updated['revision_id'])
        mentor=self.call('mentor_context',{'session_id':selection['session']['id']})
        self.assertEqual(mentor['incident'],pinned)
        self.assertEqual(mentor['investigated_source']['revision_id'],pinned['signal_revision'])
        self.assertTrue(self.call('replay')['matched'])

    def test_restore_view_keeps_bounded_original_symptom_and_attachment_revisions(self):
        self.setup_field()
        original_body='Encoder skipped steps during homing. ' + ('動' * 4500)
        attached=self.upload({'encoder.log':b'steps=1'})
        signal=self.call('ingest_signal',dict(self.report,body=original_body,artifact_revisions=[attached['snapshot']]))
        opened=self.call('create_product_session',dict(self.open,signal_id=signal['id'],state_id=self.primary['id']))
        self.call('ingest_signal',dict(self.report,body='Later: new symptom'))
        view=self.call('get_development_state',{'state_id':opened['state']['id']})
        excerpt=view['incident_report']
        self.assertEqual(excerpt['body'],original_body[:4000])
        self.assertTrue(excerpt['body_truncated'])
        self.assertEqual(excerpt['session_id'],opened['session']['id'])
        self.assertEqual(excerpt['revision_id'],signal['revision_id'])
        self.assertEqual(excerpt['artifact_revisions'],[attached['snapshot']])
        self.assertNotIn('incident_report',view['state'])
        self.assertNotIn('incident_report',self.call('get_development_state',{'state_id':self.primary['id']}))

    def test_observations_as_of_event_and_late_conflict(self):
        self.setup_field(); self.register_unit()
        reported=self.observe({'hardware':'rev B','firmware':'f2','state_id':self.primary['id']})
        self.observe({'hardware':'new','firmware':'new'},at='2026-01-11T01:00:00Z')
        signal=self.call('ingest_signal',self.report)
        args=dict(self.open,signal_id=signal['id'])
        incident=self.call('get_signal',{'signal_id':signal['id']})['incident']
        self.assertEqual(incident['observed_state_id'],self.primary['id'])
        fw=incident['fields']['firmware']
        self.assertEqual(fw['value'],'f2')
        self.assertEqual(fw['evidence'][0]['revision_id'],reported['revision_id'])
        session=self.call('create_product_session',dict(args,incident_basis=incident['basis_id']))
        self.assertEqual(session['link']['basis_kind'],'reported_state')
        self.observe({'hardware':'rev A','firmware':'f2'},source='service card')
        amended=self.call('get_signal',{'signal_id':signal['id']})['incident']
        self.assertNotEqual(amended['basis_id'],incident['basis_id'])
        self.assertEqual(amended['fields']['hardware']['status'],'conflict')
        self.assertIsNone(amended['observed_state_id'])
        self.assertFault('stale_basis',lambda:self.call('create_product_session',dict(args,incident_basis=incident['basis_id'])))
        self.assertFault('baseline_missing',lambda:self.call('create_product_session',args))

    def test_cross_project_and_malformed_state_refs_rejected(self):
        self.setup_field()
        other=self.call('save_project',{'name':'Other team','description':'Other scope'})
        original=self.project; self.project=other
        other_state=self.session()['state']; other_upload=self.upload({'other.cad':b'test'})
        self.project=original
        signal=self.call('ingest_signal',self.report)
        args=dict(self.open,signal_id=signal['id'])
        self.assertFault('scope_denied',lambda:self.call('create_product_session',dict(args,state_id=other_state['id'])))
        self.assertFault('scope_denied',lambda:self.call('create_product_session',dict(args,snapshot=other_upload['snapshot'])))
        for invalid in ([other_state['id']],other_state['id']):
            with self.assertRaises(Fault):
                self.call('ingest_signal',dict(self.report,observed_configuration={'state_id':invalid}))
        self.assertFault('invalid_input',lambda:self.call('ingest_signal',dict(self.report,occurred_at='last week')))
        self.assertFault('scope_denied',lambda:self.call('ingest_signal',dict(self.report,
            artifact_revisions=[other_upload['snapshot']])))
        fake=self.call('capture_artifact',{'files':{'a.txt':'YQ=='},'source':{'project_id':self.project['id']}})
        self.assertFault('scope_denied',lambda:self.call('ingest_signal',dict(self.report,
            artifact_revisions=[fake['revision_id']])))
        attached=self.call('ingest_signal',dict(self.report,artifact_revisions=[self.primary['snapshot']]))
        self.assertFault('stale_basis',lambda:self.call('ingest_signal',dict(self.report,unit='corrected')))
        corrected=self.call('ingest_signal',dict(self.report,unit='corrected',expected_revision=attached['revision_id']))
        self.assertEqual(corrected['unit'],'corrected')

    def test_manual_checkpoint_cannot_impersonate_or_erase_field_evidence(self):
        self.setup_field()
        signal=self.call('ingest_signal',self.report)
        investigation=self.call('create_product_session',dict(self.open,signal_id=signal['id'],state_id=self.primary['id']))
        def checkpoint(state, incident):
            change=self.call('begin_change',{'state_id':state['id'],'title':'Inspect parts','purpose':'Prepare handoff',
                'assignee':'admin','write_scope':['control.py'],'dependencies':[]})
            context={**state['context'],'environment':{'incident':incident}}
            return self.call('checkpoint_change',{'change_id':change['id'],'version':change['version'],
                'snapshot':state['snapshot'],'summary':'Inspect source','rationale':'Log results',
                'unfinished':[],'work_status':'working','capture':state['capture'],'context':context})
        custom={'internal_ticket':'quality-182'}
        legacy=checkpoint(self.primary,custom)['state']
        self.assertEqual(legacy['context']['environment']['incident'],custom)
        self.assertNotIn('incident',legacy)
        updated=checkpoint(investigation['state'],custom)['state']
        self.assertEqual(updated['context']['environment']['incident'],custom)
        self.assertEqual(updated['incident'],investigation['link']['incident'])
        unrelated=self.call('create_product_session',dict(self.open,state_id=updated['id']))
        self.assertEqual(unrelated['state']['context']['environment']['incident'],custom)
        self.assertNotIn('incident',unrelated['state'])
        self.assertNotIn('incident',unrelated['link'])

    def test_actor_without_session_access_cannot_start_from_reported_state(self):
        self.setup_field()
        signal=self.call('ingest_signal',dict(self.report,observed_configuration={'state_id':self.primary['id']}))
        token=secrets.token_urlsafe(32)
        request=dict(member_id='observer',ledger_id=self.call('workspace_members')['ledger_id'],
            token_hash=token_hash(token),role='contributor',zones=['root'],valid_until=self.service.clock()+3600000)
        self.call('grant_workspace_member',dict(request=request,fingerprint=digest(request),
            sessions=[],reason='Project access without private session access'))
        seen=self.service.call(token,'get_signal',{'signal_id':signal['id']})['incident']
        self.assertIsNone(seen['observed_state_id'])
        self.assertEqual(seen['state_evidence']['evidence'],[])
        self.assertFault('unauthorized',lambda:self.service.call(token,'create_product_session',
            dict(self.open,signal_id=signal['id'],state_id=self.primary['id']),'select-private'))
        self.assertFault('baseline_missing',lambda:self.service.call(token,'create_product_session',
            dict(self.open,signal_id=signal['id']),'auto-private'))

    def test_same_source_ties_and_project_scope(self):
        self.setup_field(); self.register_unit()
        self.observe({'hardware':'obsolete'},at='2025-12-01T22:00:00Z')
        first=self.observe({'hardware':'rev A'})
        second=self.observe({'hardware':'rev B'},at='2026-01-09T15:00:00+03:00')
        self.observe({'hardware':'unknown'},source='operator')
        source=self.call('ingest_signal',self.report)
        field=self.call('get_signal',{'signal_id':source['id']})['incident']['fields']['hardware']
        self.assertEqual(field['status'],'conflict')
        evidence={row['revision_id']:row['value'] for row in field['evidence']}
        self.assertEqual((evidence[first['revision_id']],evidence[second['revision_id']]),('rev A','rev B'))
        self.assertNotIn('obsolete',evidence.values())
        self.assertIn(None,evidence.values())
        self.project=self.call('save_project',{'name':'Other project','description':'Separate fleet'})
        other=self.call('ingest_signal',dict(self.report,integration_id=self.integration()['id'],observed_configuration={}))
        self.assertEqual(self.call('get_signal',{'signal_id':other['id']})['incident']['fields']['hardware'],
            dict(status='unknown',value=None,evidence=[]))

    def test_explicit_working_snapshot_is_scoped(self):
        self.setup_field()
        signal=self.call('ingest_signal', self.report)
        opened=self.call('create_product_session',dict(self.open,signal_id=signal['id'],snapshot=self.primary['snapshot']))
        self.assertIsNone(opened['link']['incident']['working_state_id'])
        self.assertEqual(opened['link']['incident']['working_snapshot'],self.primary['snapshot'])
        self.assertEqual(opened['link']['basis_kind'],'working_reference')


class AutomatedFieldTests(unittest.TestCase):
    setUp = autonomy.AutonomyTests.setUp
    tearDown = autonomy.AutonomyTests.tearDown
    claim = autonomy.AutonomyTests.claim
    complete = autonomy.AutonomyTests.complete
    triage = autonomy.AutonomyTests.triage

    def test_nonfield_group_leader_cannot_hide_unknown_incident(self):
        generic=autonomy.AutonomyTests.signal(self)
        report=self.admin.call('ingest_signal',{'integration_id':self.integration['id'],'source_event_id':'unit alarm',
            'title':'Position drift','body':'','unit':'unit17','occurred_at':'2026-01-10T12:00:00Z',
            'observed_configuration':{}})
        run=self.claim()['run']
        output=self.triage(run)
        output['decisions'][0]['signal_ids']=[generic['id'],report['id']]
        result=self.complete(run,output)
        decision=result['result']['decisions'][0]
        self.assertEqual(decision['disposition'],'held_baseline')
        self.assertIsNone(decision['session_id'])
        self.assertEqual(self.claim()['status'],'idle')
        assessment=self.admin.call('product_overview')['signals']
        self.assertTrue(all(s['assessment']['hold_reason'] for s in assessment))


    def test_held_field_reenters_triage_when_unit_observation_arrives(self):
        signal=self.admin.call('ingest_signal',{'integration_id':self.integration['id'],'source_event_id':'alarm',
            'title':'Position drift','body':'','unit':'unit17','occurred_at':'2026-01-10T12:00:00Z',
            'observed_configuration':{}})
        run=self.claim()['run']
        held=self.complete(run,self.triage(run))
        self.assertEqual(held['result']['decisions'][0]['disposition'],'held_baseline')
        self.assertEqual(self.claim()['status'],'idle')
        p=self.admin.call('propose',{'title':'Record unit','changes':[{'id':'unit17','type':'unit',
            'data':{'project_id':self.project['id']}}]})
        args={'proposal_id':p['id'],'version':p['version']}
        self.admin.call('submit',args)
        self.admin.call('endorse',{**args,'reason':'Unit assigned to this project'})
        self.admin.call('review_adoption',{**args,'reason':'Unit belongs to project','verdict':'approve'})
        self.admin.call('commit',args)
        conf=self.admin.call('record',{'type':'configuration','data':{'slots':{'state_id':self.project['baseline_state']}}})
        self.admin.call('record',{'type':'configuration_observation','data':{'unit':'unit17','source':'boot inventory',
            'configuration':conf['revision_id'],'occurred_at':'2026-01-10T11:00:00Z'}})
        self.now+=2000
        retry=self.claim()['run']
        self.assertEqual(retry['context']['signals'][0]['incident']['observed_state_id'],self.project['baseline_state'])
        decision=self.complete(retry,self.triage(retry))['result']['decisions'][0]
        self.assertEqual(decision['disposition'],'start')
        link=self.admin.call('session_details',{'session_id':decision['session_id']})['link']
        self.assertEqual(link['basis_kind'],'reported_state')
        self.assertEqual(link['source_revision'],signal['revision_id'])
