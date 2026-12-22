"""Both API surfaces over loopback HTTP, with a dedicated identity per caller."""
import io
import json
import secrets
import threading
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from gantry.api import EngineeringClient, PlatformClient
from gantry.client import Client
from gantry.cloud import make_request
from gantry.interfaces import SURFACES
from gantry.mcp import run
from gantry.model import Fault
from gantry.server import Server, CloudServer
from gantry.service import Service
from gantry.contracts import CONTRACTS
import test_production as fixture


class HTTP(fixture.Line):
    def setUp(self):
        super().setUp()
        self.root = Path(self.temp.name)
        self.url = self.serve(Server(('127.0.0.1',0),self.service))
        self.owner = PlatformClient(self.url,self.token)

    def serve(self, server):
        thread = threading.Thread(target=server.serve_forever,args=(.02,),daemon=True)
        thread.start()
        self.addCleanup(thread.join,2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return 'http://%s:%d'%server.server_address

    def access(self, name, role, projects=None):
        token, data = self.root/(name+'.token'), self.root/(name+'.json')
        info = self.owner.call('workspace_members')
        grant = make_request(name,info['ledger_id'],role,['root'],token,data,projects)
        self.owner.call('grant_workspace_member',dict(request=json.loads(data.read_text()),
                    fingerprint=grant['fingerprint'],sessions=[],reason='Local exercise'),name+'-grant')
        return token.read_text().strip()

    def test_allowlists_and_discovery(self):
        for surface, commands in SURFACES.items():
            self.assertFalse(commands-set(CONTRACTS))
            self.assertTrue(all(hasattr(Service,'cmd_'+cmd) for cmd in commands))
            result = self.owner.call('describe_api',{'surface':surface})
            self.assertEqual({c['name'] for c in result['operations']}, commands)
        self.assertEqual(self.owner.describe('project_events')['schema']['required'],['project_id'])
        for path in ['engineering/configure_production','platform/propose_unit_action','platform/../commands/state',
                     'engineering/get_engineering_context/extra','engineering/commit','platform/%69dentity']:
            request = Request(self.url+'/v1/'+path,data=b'{}',headers={'Authorization':'Bearer '+self.token,
                                                                       'Content-Type':'application/json'})
            with self.assertRaises(HTTPError) as caught:
                urlopen(request,timeout=3)
            self.assertEqual(caught.exception.code,404)
        with self.assertRaises(Fault):
            EngineeringClient(self.url,self.token).call('save_project',{})
        with self.assertRaises(Fault):
            self.owner.call('save_project',{'name':'missing key','description':'must fail'})
        self.assertEqual(Client(self.url,self.token).call('identity')['id'],'admin')
        bad = EngineeringClient(self.url,secrets.token_hex(32))
        with self.assertRaises(Fault) as caught:
            bad.call('identity')
        self.assertEqual(caught.exception.code,'unauthorized')

    def test_hundred_serials_retain_first_finding_and_do_not_count_retries(self):
        from examples.production_loop import TARGET, CHECKS, ExampleLine
        station = PlatformClient(self.url,self.access('station','service-station'))
        engineer = EngineeringClient(self.url,self.access('eng','agent-engineering'))
        app = PlatformClient(self.url,self.access('app','service-platform',[self.pid]))
        self.owner.configure_production(dict(project_id=self.pid,integration_id=self.integration['id'],
            expected_version=0,target=TARGET,checks=CHECKS,stations=[dict(id='cell',member_id='station',
            stages=['assembly','precheck','provisioning','rework','final'],fields={'camera':'sku'})]),key='policy')
        submit = station.report

        def retry(report):
            receipt = submit(report)
            if any(r['status']=='fail' for r in report['results']):
                self.assertEqual(submit(report),receipt)
                duplicate = submit(report,key='retry-'+report['unit'])
                self.assertTrue(duplicate['duplicate'])
                self.assertEqual(duplicate['observation_id'],receipt['observation_id'])
            return receipt

        line = ExampleLine(self.pid,station)
        with patch.object(station,'report',side_effect=retry):
            for i in range(1,101):
                unit = f'{i:03}'
                line.inspect(unit,bad=i in (12,37,100))
                if i==12:
                    case = engineer.investigate(self.pid,unit,'detect')
                    line.repair(unit,engineer,self.owner,case)
        current = engineer.investigate(self.pid,'100','detect')
        self.assertEqual(current['matched_lessons'][0]['unit'],'012')
        self.assertEqual(current['comparison']['unit'],'099')
        self.assertEqual(current['distinct_units'],3)
        self.assertTrue(current['recurring'])
        active, cursor = [], 0
        while True:
            page = app.call('find_production_units',dict(project_id=self.pid,match={'configuration':'1.4'},
                                                        limit=7,after=cursor))
            active.extend(r['unit'] for r in page['items'])
            if not page['has_more']:
                break
            self.assertGreater(page['cursor'],cursor)
            cursor = page['cursor']
        self.assertEqual(active,['037','100'])
        self.assertTrue(self.call('replay')['matched'])
        self.assertEqual(engineer.investigate(self.pid,'100','detect'),current)

    def test_station_receipts_mcp_and_resumable_delivery(self):
        token = self.access('service','service-platform',[self.pid])
        app = PlatformClient(self.url, token)
        engine = EngineeringClient(self.url,self.access('eng','agent-engineering'))
        station = PlatformClient(self.url,self.access('sensor','service-station'))
        self.policy['stations'][0].update(member_id='sensor',fields={'camera':'optics_sku'})
        self.owner.configure_production(self.policy,key='v1')
        head = station.station_work(self.pid,'bench','37')
        self.assertIsNone(head['expected_head'])
        report = self.event('37','provisioning',dict(detect='CAM_FAIL'),policy_version=head['policy_version'])
        report['configuration'] = dict(report['configuration'])
        report['configuration']['optics_sku'] = report['configuration'].pop('camera')
        first = station.report(report)
        self.assertEqual(first['observation_id'],station.report(report)['observation_id'])
        info = engine.investigate(self.pid,'37','detect')
        self.assertEqual(info['failure']['configuration']['camera'],'B')
        self.assertEqual(app.observation(self.pid,first['observation_id'])['unit'],'37')
        self.assertEqual(engine.unit(self.pid,'37')['head'],first['observation_id'])
        self.assertEqual(app.submit_revision(self.pid,'fixture','cad','42',None,
                        {'a.step':b'opaque test bytes'},category='cad',summary='Saved geometry')['revision'],'42')
        with self.assertRaises(Fault):
            app.call('configure_production',self.policy,'wrong')
        seen = []
        def fail(row):
            if row['command']=='record_production_event':
                raise RuntimeError('handler unavailable')
            seen.append(row['id'])
        with self.assertRaises(RuntimeError):
            app.consume(self.pid,self.root/'cursor.json',fail)
        previous = list(seen)
        renewed = PlatformClient(self.url,token)
        second = renewed.consume(self.pid,self.root/'cursor.json',lambda row:seen.append(row['id']))
        self.assertEqual(second['processed'],2)
        self.assertEqual(len(set(seen)),len(seen))
        self.assertEqual(len(seen),len(previous)+2)
        self.assertEqual(renewed.consume(self.pid,self.root/'cursor.json',fail)['processed'],0)
        with self.assertRaises(Fault):
            self.owner.consume(self.pid,self.root/'cursor.json',fail)
        for client, profile, operation, args in ((engine,'engineering','get_unit_investigation',
                    {'project_id':self.pid,'unit':'37','check_id':'detect'}),(app,'platform','project_events',
                    {'project_id':self.pid})):
            self.assertFalse('configure_production' in {o['name'] for o in client.describe()['operations']})
            lines = [{'method':'notifications/initialized'},
                     {'method':'tools/call','id':1,'params':{'name':operation,'arguments':{'arguments':args}}},
                     {'method':'tools/call','id':2,'params':{'name':'commit','arguments':{'arguments':{}}}}]
            stdin = io.StringIO(''.join(json.dumps(dict(jsonrpc='2.0',**r))+'\n' for r in lines))
            stdout = io.StringIO()
            with patch('sys.stdin',stdin),patch('sys.stdout',stdout):
                run(client,profile,True)
            rows = [json.loads(row) for row in stdout.getvalue().splitlines()]
            self.assertFalse(rows[0]['result']['isError'])
            self.assertIn('error',rows[1])
        self.assertTrue(self.call('replay')['matched'])

    def test_tenant_prefix_is_retained(self):
        site = self.serve(CloudServer(('127.0.0.1',0),self.root))
        other = Service(self.root/'neighbor')
        other.bootstrap()
        self.assertEqual(PlatformClient(site+'/w/ledger/',self.token).call('identity')['id'],'admin')
        with self.assertRaises(Fault) as caught:
            EngineeringClient(site+'/w/neighbor',self.token).call('identity')
        self.assertEqual(caught.exception.code,'unauthorized')
