"""Synthetic production feedback over the two APIs. No external account or device.

The station, engineer decisions and operator confirmations are scripted. Gantry
executes the local, fixed regression on both saved inputs. No generated code runs.
"""
import argparse
import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import threading

from gantry.api import EngineeringClient, PlatformClient
from gantry.cloud import make_request
from gantry.model import digest
from gantry.server import Server
from gantry.service import Service


TARGET = dict(camera='B',pcb='3',wiring='2',body='1',firmware='2.3',configuration='1.5')
CHECKS = [
    dict(id='dimensions',stage='precheck',inputs=['body'],reuse='if_unchanged'),
    dict(id='power',stage='precheck',inputs=['pcb','wiring'],reuse='if_unchanged'),
    dict(id='optics',stage='precheck',inputs=['camera'],reuse='if_unchanged'),
    dict(id='detect',stage='provisioning',inputs=['camera','firmware','configuration'],
         requires=['power','optics'],reuse='if_unchanged'),
    dict(id='image',stage='provisioning',inputs=['camera'],requires=['detect'],reuse='if_unchanged'),
    dict(id='fusion',stage='provisioning',inputs=['firmware'],requires=['image'],reuse='if_unchanged'),
    dict(id='outgoing',stage='final',inputs=['body'],requires=['fusion'],reuse='never')]
CONDITIONS = dict(environment='lab',fixture='cell-1',program='3.1')
REGRESSION = """import json
from pathlib import Path
profiles = json.loads(Path('software/profiles.json').read_text())
cameras = json.loads(Path('mechanical/parts.json').read_text())
expected = json.loads(Path('electrical/board.json').read_text())
passed = (set(cameras)==set(expected)==set(profiles) and
          all(profiles.get(k)==expected[k] for k in cameras) and profiles.get('UNKNOWN') is None)
Path('verdict.json').write_text(json.dumps({'verdict':'pass' if passed else 'fail'}))
"""
RECIPE = dict(argv=[sys.executable,'-I','-c',REGRESSION],timeout_seconds=10)


def now():
    return datetime.now(timezone.utc).isoformat()


def delegate(owner, url, root, name, role, *, projects=None, sessions=()):
    # Real callers create the token on their own machine. Only the request goes to the owner.
    token, request = root/(name+'.token'), root/(name+'.json')
    invitation = make_request(name,owner.describe()['ledger_id'],role,['root'],token,request,projects)
    owner.call('grant_workspace_member',dict(request=json.loads(request.read_text()),
               fingerprint=invitation['fingerprint'],sessions=list(sessions),reason='Simulated delegation'),'grant-'+name)
    client = EngineeringClient if role=='agent-engineering' else PlatformClient
    return client(url,token.read_text().strip())


class ExampleLine:
    def __init__(self, pid, station):
        self.pid = pid
        self.station = station
        self.sequence = 0
        self.heads = {}

    def report(self, unit, stage, checks=(), *, bad=False, change=False, process='p1', request_id=None):
        self.sequence += 1
        config = dict(TARGET)
        config['sku'] = config.pop('camera')
        if bad:
            config['configuration'] = '1.4'
        results = [dict(id=k,status='pass') for k in checks]
        if bad and stage=='provisioning':
            results = [dict(id='detect',status='fail',code='CAM_FAIL')]
        payload = dict(project_id=self.pid,station='cell',stage=stage,unit=unit,source_event_id='e'+str(self.sequence),
            policy_version=1,expected_head=self.heads.get(unit),occurred_at=now(),process_revision=process,
            configuration=config,conditions=CONDITIONS,results=results,touched=['configuration'] if change else [])
        if request_id:
            payload['request_id'] = request_id
        receipt = self.station.report(payload)
        self.heads[unit] = receipt['observation_id']
        return receipt

    def inspect(self, unit, *, bad=True, process='p1'):
        self.report(unit,'assembly',bad=bad,process=process)
        self.report(unit,'precheck',['dimensions','power','optics'],bad=bad,process=process)
        return self.report(unit,'provisioning',['detect','image','fusion'],bad=bad,process=process)

    def repair(self, unit, engineer, owner, case):
        leads = case['matched_lessons']
        plan = engineer.propose_action(case,key='plan-'+unit,hypothesis='Old profile for camera B',
            action='Check installed model against the selected profile', avoid='Replacing wiring before comparison',
            **({'lesson_id':leads[0]['id']} if leads else {}))
        view = engineer.preview(self.pid,unit,expected_head=self.heads[unit],policy_version=1,
                                changes={'configuration':'1.5'},touched=['configuration'])
        self.report(unit,'rework',change=True)
        engineer.request_checks(plan['id'],expected_head=self.heads[unit],station='cell',
                                stage='provisioning',key='retest-'+unit)
        request, = self.station.station_requests(self.pid,'cell')['items']
        assert request['unit']==unit and request['expected_head']==self.heads[unit]
        self.report(unit,'provisioning',request['checks'],request_id=request['id'])
        owner.call('confirm_unit_resolution',dict(action_id=plan['id'],expected_head=self.heads[unit],
            cause='Wrong profile installed for camera B',resolution='Updated profile to 1.5',
            reason='Observed selection corrected. Same-unit detection and capture now pass.'),'review-'+unit)
        return view


def regression(runner, contract, root, label):
    result = runner.run_check(contract['id'],{'compare':RECIPE},root/'runs',interval=.04)
    return runner.call('record_state_evaluation',dict(execution_id=result['id'],state_id=contract['input_state'],
                       scope='Profile selection for A, B and unknown camera types'),'evaluate-'+label)


def prevent(owner, app, engineer, developer, pid, incident, url, root):
    parts = app.submit_revision(pid,'design','camera-mount','m12',None,{'parts.json':b'["A","B"]'},
                                category='cad',summary='Simulated supported-camera list from the assembly')
    board = app.submit_revision(pid,'board','compatibility','e3',None,{'board.json':b'{"A":"1.4","B":"1.5"}'},
                                category='electrical',summary='Simulated board profile compatibility export')
    code = app.submit_revision(pid,'plant','profiles','r1',None,{'profiles.json':b'{"A":"1.4","B":"1.4"}'},
                               category='code',summary='Simulated provisioning table')
    source = app.compose(pid,{'mechanical':parts['id'],'electrical':board['id'],'software':code['id']},
                         freshness='require_latest',summary='Three saved inputs for the regression',key='compose')
    bundle = owner.call('create_product_session',dict(project_id=pid,title='Repeated camera fault',
                        goal='Select the supported profile by model',snapshot=source['snapshot'],
                        signal_id=incident['signal_id']),'open')
    base, session = bundle['state']['id'],bundle['session']
    config = owner.call('configure_development',dict(session_id=session['id'],version=session['version'],
        mode='execute',actors=['admin','engineer','developer'],write_scope=['software/profiles.json','verdict.json'],
        recipes={'compare':digest(RECIPE)},max_executions=2,max_parallel=1,timeout_seconds=15,
        reason='Fixed, local comparison of profile selection'),'delegate')
    runner = delegate(owner,url,root,'test-runner','service-runner',
                      sessions=[dict(session_id=session['id'],version=config['version'])])
    context = engineer.context(base)
    problem = context['production']
    failure = problem['failures'][0]
    criteria = 'Select profile 1.5 for B. Preserve A. Reject unknown models.'
    initial = engineer.request_check(base,recipe='compare',recipe_hash=digest(RECIPE),verdict_file='verdict.json',
        title='Reproduce the selection fault',rationale='Check the current mapping',acceptance=criteria,key='reproduce')
    old = regression(runner,initial,root,'old')
    proposal = engineer.call('propose_process_change',dict(project_id=pid,unit=problem['unit'],
        failure_id=problem['failure_id'],expected_head=problem['head'],check_id=failure['check_id'],state_id=base,
        paths=['software/profiles.json'],recipe='compare',title='Correct automatic selection for B',acceptance=criteria,
        rationale='Repeated failures and a failed baseline comparison'),'prevent')
    work = developer.call('begin_change',dict(state_id=base,title=proposal['title'],purpose=criteria,
        assignee='developer',write_scope=proposal['paths'],
        dependencies=['mechanical/parts.json','electrical/board.json']),'change')
    files = developer.call('restore_artifact',dict(revision_id=context['snapshot']))['files']
    files['software/profiles.json'] = base64.b64encode(b'{"A":"1.4","B":"1.5"}').decode()
    snapshot = developer.call('capture_artifact',dict(files=files),'capture')['revision_id']
    updated = developer.call('checkpoint_change',dict(change_id=work['id'],version=work['version'],
        snapshot=snapshot,summary='Corrected B',rationale=criteria,unfinished=['Production inspection'],
        work_status='working',capture=dict(scope='Saved profile table',missing=[])),'candidate')
    state = updated['state']['id']
    developer.call('share_change',dict(change_id=work['id'],version=updated['change']['version']),'share')
    owner.call('select_development_state',dict(state_id=state,version=engineer.context(base)['delegation']['version'],
               reason='Evaluate the proposed fix'),'select')
    contract = engineer.call('request_process_regression',dict(process_change_id=proposal['id'],state_id=state,
                             verdict_file='verdict.json'),'compare')
    evaluation = regression(runner,contract,root,'new')
    # This file simulates an external operator receipt. No deployment takes place.
    receipt = app.submit_revision(pid,'plant','installation','p2',None,
        {'receipt.txt':('Simulated external rollout of '+state).encode()},category='logs',summary='Fixture receipt')
    applied = owner.call('record_process_rollout',dict(process_change_id=proposal['id'],state_id=state,
        evaluation_id=evaluation['id'],process_revision='p2',applied_at=now(),artifact_revision=receipt['snapshot'],
        reason='Operator attestation in this fixture only'),'attest')
    current = engineer.context(state)
    return dict(affected_units=proposal['distinct_units'],change=proposal['id'],baseline_regression=old['verdict'],
        input_versions={i['mount']:i['revision'] for i in current['tool_inputs']['inputs']},
        inputs_current=current['tool_inputs']['current'],
        regression=evaluation['verdict'],runner=evaluation['actor'],adoption=current['status']['adoption'],
        deployed_by_gantry=applied['deployment_performed'])


def scenario(owner, url, root):
    pid = owner.call('save_project',dict(name='Demo assembly line',description='Synthetic camera setup'),'project')['id']
    integration = owner.call('configure_integration',dict(project_id=pid,provider='monitoring',
                             name='Plant intake',enabled=True),'integration')
    app = delegate(owner,url,root,'bridge','service-platform',projects=[pid])
    station = delegate(owner,url,root,'station','service-station')
    engineer = delegate(owner,url,root,'engineer','agent-engineering')
    developer = delegate(owner,url,root,'developer','agent-engineering')
    owner.configure_production(dict(project_id=pid,integration_id=integration['id'],expected_version=0,
        target=TARGET,checks=CHECKS,threshold=3,stations=[dict(id='cell',member_id='station',
            stages=['assembly','precheck','provisioning','rework','final'],fields={'camera':'sku'})]),key='policy')
    line = ExampleLine(pid,station)
    line.inspect('012')
    line.repair('012',engineer,owner,engineer.investigate(pid,'012','detect'))
    line.inspect('036',bad=False)
    line.inspect('037')
    case = engineer.investigate(pid,'037','detect',reference_unit='036')
    affected = engineer.call('find_production_units',dict(project_id=pid,match={'configuration':'1.4'}))
    view = line.repair('037',engineer,owner,case)
    result = prevent(owner,app,engineer,developer,pid,line.inspect('045'),url,root)
    line.inspect('046',bad=False,process='p2')
    line.inspect('047',bad=True,process='p2')
    line.report('048','assembly',process='p2')
    monitoring = engineer.call('get_process_change',dict(process_change_id=result['change']))
    return dict(project_id=pid,prior_unit=case['matched_lessons'][0]['unit'],peer_differences=case['comparison']['differences'],
                matching_units=[r['unit'] for r in affected['items']],reuse_candidates=view['reuse_candidates'],
                rerun=view['rerun'],before=monitoring['before'],after=monitoring['after'],**result)


def preview_details(root,url,token,pid):
    path = root/'preview.token'
    with open(path,'x',opener=lambda name,flags:os.open(name,flags,0o600)) as handle:
        handle.write(token+'\n')
    return dict(studio=url+'/#production/'+pid,token_file=str(path),
                instructions='Synthetic workspace. Open this token file in the sign-in form. Ctrl+C removes the demo.')


def exercise(*,studio=False):
    with tempfile.TemporaryDirectory(prefix='gantry-production-') as tmp:
        root = Path(tmp)
        service = Service(root/'ledger')
        token = service.bootstrap()['token']
        with Server(('127.0.0.1',0),service) as server:
            thread = threading.Thread(target=server.serve_forever,args=(.02,),daemon=True)
            thread.start()
            try:
                url = 'http://%s:%d'%server.server_address
                result = scenario(PlatformClient(url,token),url,root)
                result.update(replay=service.call(token,'replay',{},'audit')['matched'],
                              basis='Synthetic units and scripted decisions. Real HTTP, ledger and local regression.')
                if studio:
                    print(json.dumps(preview_details(root,url,token,result['project_id']),indent=2),flush=True)
                    try:
                        threading.Event().wait()
                    except KeyboardInterrupt:
                        pass
                return result
            finally:
                server.shutdown()
                thread.join(2)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--studio',action='store_true',help='Keep temporary Studio on loopback until Ctrl+C.')
    args = parser.parse_args()
    result = exercise(studio=args.studio)
    if not args.studio:
        print(json.dumps(result,indent=2))
