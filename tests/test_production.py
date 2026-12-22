"""Anonymous line fixtures. No device, cloud or model access."""
import base64
import copy
import datetime
import secrets
import tempfile
import unittest
from pathlib import Path

from gantry.model import Fault, digest
from gantry.service import Service, token_hash


class Line(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name) / 'ledger'
        self.service = Service(self.directory)
        self.token = self.service.bootstrap()['token']
        self.pid = self.call('save_project', name='Cell', description='Camera setup')['id']
        self.integration = self.call('configure_integration', project_id=self.pid, provider='monitoring',
                                     name='Cell bridge', enabled=True)
        self.target = dict(camera='B', pcb='3', wiring='2', firmware='2.3', configuration='1.5')
        self.conditions = dict(fixture='rig-1', environment='lab', program='3.1')
        self.policy = dict(project_id=self.pid, integration_id=self.integration['id'], expected_version=0,
            target=self.target, threshold=3, stations=[dict(id='bench', member_id='admin',
                stages=['assembly', 'precheck', 'provisioning', 'rework', 'final'])],
            checks=[dict(id='power', stage='precheck', inputs=['pcb', 'wiring'], reuse='if_unchanged'),
                    dict(id='optics', stage='precheck', inputs=['camera'], reuse='if_unchanged'),
                    dict(id='detect', stage='provisioning', inputs=['camera', 'firmware', 'configuration'],
                         requires=['power', 'optics'], reuse='if_unchanged'),
                    dict(id='image', stage='provisioning', inputs=['camera'], requires=['detect'], reuse='if_unchanged'),
                    dict(id='release', stage='final', inputs=['firmware'], reuse='never')])
        self.heads = {}
        self.number = 0
        self.origin = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc)
        self.version = 1

    def call(self, cmd, *, token=None, key=None, **args):
        return self.service.call(token or self.token, cmd, args, key or secrets.token_hex(10))

    def deny(self, code, command, **args):
        with self.assertRaises(Fault) as caught:
            self.call(command, **args)
        self.assertEqual(code, caught.exception.code, caught.exception)

    def member(self, name, role, sessions=None):
        token = secrets.token_hex(32)
        request = dict(member_id=name, token_hash=token_hash(token), role=role, zones=['root'],
                       ledger_id=self.call('workspace_members')['ledger_id'],
                       valid_until=self.service.clock() + 100000)
        result = self.call('grant_workspace_member', request=request, fingerprint=digest(request),
                           sessions=sessions or [], reason='Test delegation')
        return token, result['revision_id']

    def upload(self):
        return self.call('upload_project_files', project_id=self.pid, category='code',
            summary='Provisioning', files={'config.py': base64.b64encode(b"version = '1.4'").decode()})['snapshot']

    def event(self, unit, stage, results=None, **changes):
        self.number += 1
        when = self.origin + datetime.timedelta(seconds=self.number)
        return {**dict(project_id=self.pid, unit=unit, station='bench', stage=stage, policy_version=self.version,
                expected_head=self.heads.get(unit), source_event_id='e'+str(self.number), occurred_at=when.isoformat(),
                process_revision='p1', configuration=self.target, conditions=self.conditions, touched=[],
                results=[dict(id=name, status='pass') if verdict == 'pass' else
                         dict(id=name, status='fail', code=verdict) for name, verdict in (results or {}).items()]),
                **changes}

    def send(self, unit, stage, results=None, **changes):
        event = self.event(unit, stage, results, **changes)
        receipt = self.call('record_production_event', **event)
        self.heads[unit] = receipt['observation_id']
        return receipt

    def read(self, unit, **args):
        return self.call('get_production_unit', project_id=self.pid, unit=unit, **args)

    def prepare(self, unit, bad=True, **changes):
        configuration = dict(self.target, configuration='1.4') if bad else self.target
        opts = {'configuration': configuration, **changes}
        self.send(unit, 'assembly', **opts)
        self.send(unit, 'precheck', {'power':'pass', 'optics':'pass'}, **opts)
        return self.send(unit, 'provisioning', {'detect':'CAM_FAIL'} if bad else
                         {'detect':'pass','image':'pass'}, **opts)


class Intake(Line):
    def test_misconfigured_clock_cannot_pin_a_serial_in_the_future(self):
        self.call('configure_production', **self.policy)
        self.deny('invalid_input','record_production_event',**self.event('A','assembly',
                  occurred_at='2099-01-01T00:00:00Z'))
        self.send('A','assembly')
        self.assertEqual(self.read('A')['head'],self.heads['A'])

    def test_scoped_intake_retries_and_replay(self):
        self.call('configure_production', **self.policy)
        a = self.event('A', 'assembly')
        first = self.call('record_production_event', **a)
        self.assertEqual(self.call('record_production_event', **a)['observation_id'], first['observation_id'])
        self.deny('conflict', 'record_production_event', **{**a,'process_revision':'p2'})
        self.deny('stale_basis', 'record_production_event', **self.event('A','precheck'))
        self.heads['A'] = first['observation_id']
        self.deny('stale_basis', 'record_production_event', **self.event('A','assembly',
                    occurred_at='2025-12-01T00:00:00Z'))
        self.deny('invalid_input','record_production_event', **self.event('A','precheck', {'detect':'pass'}))
        receipt = self.prepare('B')
        self.service = Service(self.directory)
        self.assertTrue(self.call('replay')['matched'])
        self.assertEqual(self.read('A')['head'], first['observation_id'])
        page = self.call('production_timeline', project_id=self.pid, unit='B', limit=2)
        self.assertEqual([e['stage'] for e in page['items']], ['assembly','precheck'])
        next_page = self.call('production_timeline', project_id=self.pid, unit='B', after=page['cursor'])
        self.assertEqual([e['id'] for e in next_page['items']], [receipt['observation_id']])
        source = self.call('get_signal', signal_id=receipt['signal_id'])
        self.assertEqual(source['unit'], 'B')
        self.assertEqual(source['observed_configuration']['configuration'], '1.4')
        self.assertEqual(source['production_event_id'], receipt['observation_id'])
        self.deny('invalid_input','ingest_signal', integration_id=self.integration['id'],
                  source_event_id=source['source_event_id'], title='Impersonate station', body='',
                  occurred_at=a['occurred_at'], observed_configuration={})

    def test_authority_mapping_disconnect_and_stale_policy(self):
        station, rev = self.member('meter','service-station')
        developer, _ = self.member('robot','agent-developer')
        self.deny('unauthorized','configure_production', token=developer, **self.policy)
        rules = copy.deepcopy(self.policy)
        rules['stations'][0].update(member_id='meter', stages=['precheck'], fields={'camera':'lens'})
        self.call('configure_production', **rules)
        event = self.event('A','precheck', {'optics':'pass'})
        self.deny('unauthorized','record_production_event', token=developer,**event)
        self.deny('unauthorized','record_production_event',**event)
        self.deny('invalid_input','record_production_event',token=station,**event)
        self.deny('unauthorized','record_production_event',token=station,**self.event('A','final'))
        native = {**self.target, 'lens':'B'}
        del native['camera']
        self.send('A','precheck', {'optics':'pass'}, configuration=native, token=station)
        self.assertEqual(self.read('A')['configuration'], self.target)
        self.deny('unauthorized','get_production_unit',token=station, project_id=self.pid, unit='A')
        self.call('configure_production', **{**rules,'expected_version':1})
        self.assertIn('policy_changed', self.read('A')['checks']['optics']['reasons'])
        self.deny('stale_basis','record_production_event',token=station,**self.event('A','precheck'))
        self.call('configure_integration', **{k:self.integration[k] for k in ('name','provider','project_id','version')},
                  integration_id=self.integration['id'],enabled=False)
        self.deny('mode_disabled','record_production_event',token=station,
                  **self.event('A','precheck', configuration=native, policy_version=2))
        self.call('revoke_workspace_member', member_id='meter', expected_revision=rev, reason='Retired')
        self.deny('unauthorized','get_station_work',token=station,project_id=self.pid,station='bench',unit='A')

    def test_bad_policies_and_sensitive_text(self):
        for checks in [[self.policy['checks'][0]]*2, [{**self.policy['checks'][0],'requires':['power']}],
                       [{**self.policy['checks'][0],'inputs':['typo']}]]:
            self.deny('invalid_input','configure_production',**{**self.policy,'checks':checks})
        self.call('configure_production',**self.policy)
        self.deny('invalid_input','record_production_event', **self.event('Q','assembly',note='password='+'x'*32))
        self.deny('invalid_input','record_production_event', **self.event('Q','assembly',configuration={'pcb':[]}))
        self.deny('invalid_input','record_production_event', **self.event('Q','assembly',conditions={**self.conditions,'url':'bad'}))
        self.deny('invalid_input','record_production_event', **self.event('Q','rework'))


class Inspection(Line):
    def setUp(self):
        super().setUp()
        self.call('configure_production', **self.policy)

    def test_selective_rework_transitive_invalidation_and_mandatory(self):
        self.prepare('good',bad=False)
        self.send('good','final', {'release':'pass'})
        self.send('good','rework', configuration=dict(self.target,configuration='1.4'),touched=['configuration'])
        report = self.read('good')
        self.assertEqual({c:r['decision'] for c,r in report['checks'].items()},
            dict(power='reuse_candidate', optics='reuse_candidate', detect='rerun',image='rerun',release='rerun'))
        self.assertIn('input:configuration',report['checks']['detect']['reasons'])
        self.assertIn('upstream:detect',report['checks']['image']['reasons'])
        self.assertIn('mandatory',report['checks']['release']['reasons'])
        self.assertFalse(report['shipping_authorized'])
        self.send('good','rework',touched=['configuration'])
        self.assertEqual(self.read('good')['checks']['image']['decision'],'rerun')
        self.send('good','provisioning', {'detect':'pass'})
        self.assertEqual(self.read('good')['checks']['image']['decision'],'rerun')
        self.send('good','provisioning', {'image':'pass'})
        self.assertEqual(self.read('good')['checks']['image']['decision'],'measured')
        self.send('other','assembly')
        self.assertEqual(self.read('other')['checks']['power']['decision'],'rerun')

    def test_missing_and_touched_inputs_untrusted_conditions_failed_prerequisites(self):
        self.prepare('case',bad=False)
        self.send('case','rework',touched=['wiring'])
        self.assertIn('input:wiring',self.read('case')['checks']['power']['reasons'])
        self.send('case','precheck', {'power':'LOOSE'})
        self.send('case','provisioning', {'detect':'pass'})
        self.assertIn('upstream:power',self.read('case')['checks']['detect']['reasons'])
        self.send('case','precheck', {'power':'pass'})
        self.assertEqual(self.read('case')['checks']['detect']['decision'],'rerun')
        self.send('case','precheck', {'optics':'pass'}, conditions=dict(self.conditions,fixture='unknown'))
        self.assertEqual(self.read('case')['checks']['optics']['decision'],'rerun')
        self.prepare('other',bad=False)
        self.send('other','assembly',conditions=dict(self.conditions,program='3.2'))
        self.assertIn('condition:program',self.read('other')['checks']['power']['reasons'])
        self.send('other','precheck', {'power':'pass'}, configuration={})
        self.assertEqual(self.read('other')['checks']['power']['decision'],'rerun')
        self.assertIn('pcb', self.read('other')['missing'])


class CaseFixtures(Line):
    def setUp(self):
        super().setUp()
        self.call('configure_production', **self.policy)
        self.agent, _ = self.member('engineer', 'agent-developer')

    def case(self, unit, **kwargs):
        return self.call('get_unit_investigation', project_id=self.pid, unit=unit,
                         check_id='detect', token=self.agent, **kwargs)

    def action(self, unit, **kwargs):
        return self.call('propose_unit_action', project_id=self.pid, unit=unit, token=self.agent,
            failure_id=self.heads[unit], expected_head=self.heads[unit], check_id='detect',
            hypothesis='Old profile', action='Compare the installed camera with the selected profile',
            avoid='Replacing wiring before comparison', **kwargs)

    def repair(self, unit, action_id):
        self.send(unit,'rework', touched=['configuration'])
        ref = dict(action_id=action_id, expected_head=self.heads[unit], station='bench', stage='provisioning')
        request = self.call('request_unit_checks',token=self.agent, **ref)
        tasks = self.call('get_station_work',project_id=self.pid,station='bench',unit=unit)
        self.assertEqual(tasks['requests'][0]['checks'], ['detect','image'])
        self.assertEqual(tasks['requests'][0]['id'],request['id'])
        self.deny('invalid_input','record_production_event',**self.event(unit,'provisioning',
            {'image':'pass'},request_id=request['id']))
        retest = self.send(unit,'provisioning', {'detect':'pass','image':'pass'}, request_id=request['id'])
        self.assertEqual(self.call('get_station_work',project_id=self.pid,station='bench',unit=unit)['requests'],[])
        self.deny('stale_basis','request_unit_checks',token=self.agent, **ref)
        self.assertEqual(self.call('get_unit_action',action_id=action_id)['requests'][0]['receipt_id'],
                         retest['observation_id'])
        return dict(action_id=action_id,expected_head=self.heads[unit],cause='Wrong camera profile',
                    resolution='Installed matching configuration',reason='Matched the serial and checked capture')

    def resolve(self, unit):
        self.prepare(unit)
        proposal = self.action(unit)
        return self.call('confirm_unit_resolution', **self.repair(unit, proposal['id']))


class Cases(CaseFixtures):
    def test_many_station_choices_have_an_explicit_bound(self):
        config = dict(self.policy, expected_version=1, stations=[
            {**self.policy['stations'][0], 'id':'bench' if not i else 'bench'+str(i)} for i in range(40)])
        self.call('configure_production',**config)
        self.version = 2
        self.prepare('037')
        case = self.case('037')
        self.assertEqual(len(case['request_options']),64)
        self.assertTrue(case['request_options_truncated'])

    def test_later_touch_does_not_reopen_a_confirmed_failure(self):
        lesson = self.resolve('012')
        self.send('012','rework',touched=['camera'])
        self.deny('stale_basis','propose_unit_action',project_id=self.pid,unit='012',
                  check_id='detect',failure_id=lesson['failure_id'],expected_head=self.heads['012'],
                  hypothesis='Old configuration',action='Inspect again')
        self.deny('stale_basis','request_unit_checks',action_id=lesson['action_id'],
                  expected_head=self.heads['012'],station='bench',stage='provisioning')

    def test_compatible_prior_lesson_survives_more_recent_unrelated_fixtures(self):
        prior = self.resolve('012')
        original = self.conditions
        self.conditions = {**original,'fixture':'other'}
        for i in range(11):
            self.resolve('newer-'+str(i))
        self.conditions = original
        self.prepare('100')
        info = self.case('100')
        self.assertEqual([r['id'] for r in info['matched_lessons']],[prior['id']])
        self.assertEqual(info['distinct_units'],13)
        self.assertTrue(info['lessons_truncated'])
        self.assertTrue(info['matched_lessons'][0]['available_at_report'])
        self.assertTrue(self.action('100',lesson_id=prior['id']))

    def test_station_discovers_only_its_own_pending_requests(self):
        options = dict(project_id=self.pid, station='bench',limit=1)
        for unit in ('37','45','46'):
            self.prepare(unit)
            action = self.action(unit)
            self.send(unit,'rework',touched=['configuration'])
            self.call('request_unit_checks',action_id=action['id'],expected_head=self.heads[unit],
                      station='bench',stage='provisioning',token=self.agent)
        self.deny('unauthorized','list_station_requests',token=self.agent,**options)
        self.deny('unauthorized','list_station_requests',project_id=self.pid,station='other')
        self.send('37','rework',touched=['configuration'])
        stale = self.call('list_station_requests',**options)
        self.assertEqual(stale['items'],[])
        self.assertTrue(stale['has_more'])
        page = self.call('list_station_requests',after=stale['cursor'],**options)
        self.assertEqual([r['unit'] for r in page['items']],['45'])
        self.assertNotIn('hypothesis',page['items'][0])
        self.send('45','provisioning',{'image':'pass','detect':'pass'},request_id=page['items'][0]['id'])
        remaining = self.call('list_station_requests',project_id=self.pid,station='bench')
        self.assertEqual([r['unit'] for r in remaining['items']],['46'])
        self.call('configure_production',**{**self.policy,'expected_version':1})
        self.assertEqual(self.call('list_station_requests',**options)['items'],[])
        self.assertTrue(self.call('replay')['matched'])

    def test_failure_context_lessons_and_exact_scope(self):
        self.prepare('36',bad=False)
        earlier = self.resolve('12')
        failure = self.prepare('37')
        view = self.case('37')
        self.assertEqual(view['matched_lessons'][0]['id'],earlier['id'])
        self.assertEqual(view['matched_lessons'][0]['author'], 'engineer')
        self.assertEqual(view['matched_lessons'][0]['confirmed_by'], 'admin')
        self.assertEqual(view['comparison']['differences']['configuration'],{'before':'1.5','after':'1.4'})
        self.assertFalse(view['cause_confirmed'])
        self.assertEqual(view['distinct_units'],2)
        self.assertFalse(view['recurring'])
        reference = self.case('37',reference_unit='36')
        self.assertEqual(reference['comparison']['unit'],'36')
        self.assertEqual(reference['failure']['id'], failure['observation_id'])
        found = self.call('find_production_units',project_id=self.pid,match={'configuration':'1.4'})
        self.assertEqual([row['unit'] for row in found['items']],['37'])
        self.prepare('45',configuration=dict(self.target,configuration='1.4',camera='C'))
        other = self.case('45')
        self.assertEqual(other['matched_lessons'],[])
        self.assertIn('input:camera',other['excluded_lessons'][0]['reasons'])
        self.deny('stale_basis','propose_unit_action',project_id=self.pid,unit='45',check_id='detect',
            failure_id=self.heads['45'],expected_head=self.heads['45'],hypothesis='Same',action='Retry',lesson_id=earlier['id'])
        self.assertTrue(other['recurring'])
        self.deny('invalid_input','get_unit_investigation',project_id=self.pid,unit='37',check_id='detect',reference_unit='45')
        self.send('45','provisioning',{'detect':'CAM_FAIL'})
        self.assertEqual(self.case('45')['distinct_units'],3)
        proposed = self.action('37',lesson_id=earlier['id'])
        self.assertEqual(proposed['lesson_id'],earlier['id'])
        self.assertEqual(self.case('37')['actions'][0]['lead'],
                         {k:earlier[k] for k in ('id','failure_id','unit','check_id','measurement_id')})
        self.assertTrue(self.call('replay')['matched'])

    def test_receipt_order_is_distinct_from_event_time(self):
        self.prepare('010')
        reported_later = self.resolve('011')
        lead = self.case('010')['matched_lessons'][0]
        self.assertEqual(lead['id'],reported_later['id'])
        self.assertFalse(lead['available_at_report'])
        self.send('010','rework',touched=['camera'])
        self.deny('stale_basis','propose_unit_action',project_id=self.pid,unit='010',
                  failure_id=self.read('010')['faults']['detect'],expected_head=self.heads['010'],
                  check_id='detect',hypothesis='Wrong profile',action='Compare',lesson_id=lead['id'])

    def test_prerequisite_exception_and_invalid_approval(self):
        self.resolve('12')
        bad = dict(self.target,configuration='1.4')
        self.send('37','precheck',{'power':'pass','optics':'NO_LENS'},configuration=bad)
        self.send('37','provisioning',{'detect':'CAM_FAIL'},configuration=bad)
        report = self.case('37')
        self.assertFalse(report['matched_lessons'])
        self.assertIn('upstream:optics',report['excluded_lessons'][0]['reasons'])
        blocked = self.action('37')
        self.deny('invalid_input','request_unit_checks',action_id=blocked['id'],expected_head=self.heads['37'],
                  station='bench',stage='provisioning')
        self.prepare('45')
        proposal = self.action('45')
        ref = dict(action_id=proposal['id'],expected_head=self.heads['45'],cause='x',resolution='y',reason='z')
        self.deny('evidence_invalid','confirm_unit_resolution', **ref)
        confirm = self.repair('45',proposal['id'])
        self.deny('unauthorized','confirm_unit_resolution', token=self.agent,**confirm)
        self.call('confirm_unit_resolution', **confirm)
        self.deny('conflict','confirm_unit_resolution',**confirm)
        self.send('45','rework',touched=['camera'])
        self.deny('stale_basis','confirm_unit_resolution',**confirm)

    def test_stale_request_expires_and_wrong_serial_cannot_answer(self):
        self.prepare('37')
        proposal = self.action('37')
        ref = dict(action_id=proposal['id'],expected_head=self.heads['37'],station='bench',stage='provisioning')
        request = self.call('request_unit_checks',token=self.agent, **ref)
        self.deny('conflict','request_unit_checks',token=self.agent, **ref)
        self.deny('stale_basis','record_production_event',**self.event('36','provisioning',
            {'detect':'pass','image':'pass'},request_id=request['id']))
        self.send('37','rework',touched=['camera'])
        self.assertEqual(self.call('get_unit_action',action_id=proposal['id'])['requests'][0]['status'],'stale')
        self.deny('stale_basis','record_production_event',**self.event('37','provisioning',
            {'detect':'pass','image':'pass'},request_id=request['id']))

    def test_change_preview_matches_receipt_without_mutating(self):
        self.prepare('36',bad=False)
        before = self.read('36')
        args = dict(project_id=self.pid,unit='36',expected_head=before['head'],policy_version=1,
                    changes={'configuration':'1.4'},touched=['configuration'])
        preview = self.call('preview_unit_rework',token=self.agent,**args)
        self.assertEqual(self.read('36'),before)
        self.assertTrue(preview['hypothetical'])
        self.send('36','rework',configuration=dict(self.target,configuration='1.4'), touched=['configuration'])
        self.assertEqual(preview['checks'],self.read('36')['checks'])
        self.deny('stale_basis','preview_unit_rework',**args)
