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
        when = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc) + datetime.timedelta(seconds=self.number)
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
