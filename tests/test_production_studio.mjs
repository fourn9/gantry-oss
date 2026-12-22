import test from 'node:test';
import assert from 'node:assert/strict';
import {productionEvidence,unitList,unitDetail,caseView,changeReport,loadProduction} from '../gantry/web/studio_production.js';

const data={project_id:'cell',unit:'037',head:'obs',current_version:1,policy_id:'p',current_policy_id:'p',stage:'provisioning',process_revision:'r1',
  configuration:{camera:'B',profile:'1.4'},conditions:{fixture:'line'},target_differences:{profile:{before:'1.5',after:'1.4'}},
  missing:[],reuse_candidates:['optics'],rerun:['detect','snapshot'],faults:{detect:'obs'},
  latest_failures:[{check_id:'detect',failure_id:'obs',signal_id:'signal',current_policy:true,outstanding:true}],
  checks:{optics:{decision:'reuse_candidate',stage:'bench',receipt:{status:'pass'},reasons:[]},
    detect:{decision:'rerun',stage:'load',reasons:['input:profile'],requires:['optics']},
    snapshot:{decision:'rerun',stage:'load',reasons:['upstream:detect'],requires:['detect']}}};
const policy={id:'p',version:1,checks:[{id:'optics',stage:'bench'},{id:'detect',stage:'load',requires:['optics']},
  {id:'snapshot',stage:'load',requires:['detect']}],stations:[{id:'loader',stages:['load']}]};
const failure={...data,id:'obs',signal_id:'signal',results:[{id:'detect',code:'BAD_CONFIG',status:'fail'}]};
const detail={check_id:'detect',current:data,failure,cause_confirmed:false,distinct_units:3,recurring:true,threshold:3,actions:[],
              matched_lessons:[{unit:'012',cause:'old <img>',resolution:'correct table',avoid:'Rewire'}],
              excluded_lessons:[],comparison:{unit:'036',differences:data.target_differences}};
const actor={kind:'human',permissions:['admin'],id:'admin'};
const project={id:'cell',name:'Robots',owner:'admin'};

test('evidence links the original observation and separates a newer serial head',()=>{
  assert.equal(productionEvidence(null),'');
  const html=productionEvidence({...data,failure_id:'obs',historical:true,failures:[{check_id:'detect',code:'BAD_CONFIG',distinct_units:3}]});
  for(const s of ['037','Earlier observation','check=detect','failure=obs','BAD_CONFIG'])assert.ok(html.includes(s),s);
});
test('serial list and check basis preserve scope, unknowns and stale results',()=>{
  const list=unitList(project,{items:[{...data, outstanding_checks:2}],has_more:true,cursor:8});
  assert.match(list,/#production\/cell\/037/);
  assert.match(list,/after=8/);
  const html=unitDetail(project,data,{items:[failure]},policy);
  for(const s of ['1.5','1.4','input:profile','Reuse candidate','Rerun','BAD_CONFIG','Not measured'])assert.ok(html.includes(s),s);
  assert.ok(!html.includes('Ready to ship'));
  const empty=unitList(project,{items:[],has_more:false});
  assert.ok(empty.includes('No units'));
});
test('findings are leads, rendered as text, and requests need a current policy and actor permission',()=>{
  const html=caseView(project,detail,actor,policy);
  assert.match(html,/012/);assert.match(html,/036/);assert.ok(!html.includes('<img>'));
  assert.match(html,/hypothesi/i);
  assert.match(html,/Investigate/);
  const restricted=caseView(project,detail,{kind:'human',permissions:['read']},policy);
  assert.ok(!restricted.includes('data-action="from-source"'));
  const open={...detail,actions:[{id:'a',author:'tech',action:'Check profile'}],request_options:[{station:'loader',stage:'load',checks:['detect','snapshot']}]};
  assert.match(caseView(project,open,actor,policy),/Request checks/);
  assert.doesNotMatch(caseView(project,{...open,current:{...data,policy_id:'old'}},actor,policy),/Request checks/);
  const issue=changeReport({proposal:{id:'c',title:'<x>'},before:{observed_units:4,unknown_units:1,recurring_units:2},after:null});
  assert.ok(!issue.includes('<x>'));assert.match(issue,/No rollout/);
  const stale=changeReport({proposal:{title:'Fix'},before:{},after:{},evidence_current:false,review_reasons:['regression_unavailable']});
  assert.match(stale,/Review required/);assert.match(stale,/regression_unavailable/);
  const later=caseView(project,{...detail,matched_lessons:[{unit:'055',available_at_report:false}]},actor,policy);
  assert.match(later,/Confirmed after this report/);
});
test('a person may cite a compatible finding on the original head and follow the evidence',async()=>{
  const {productionActions}=await import('../gantry/web/studio_production.js');
  const lead={id:'prior',unit:'012',failure_id:'fault',check_id:'detect',cause:'Prior <profile>'};
  const d={...detail,matched_lessons:[lead],actions:[{id:'p',author:'eng',hypothesis:'Check',action:'Compare',lead}]};
  const html=caseView(project,d,actor,policy);
  assert.match(html,/Based on unit 012/);
  assert.match(html,/#production\/cell\/012\?check=detect&amp;failure=fault/);
  let body;
  const actions=productionActions({api:async command=>{assert.equal(command,'get_unit_investigation');return d;},
      modal:(_,view)=>{body=view;}});
  const dataset={project:'cell',unit:'037',head:'obs',failure:'obs',check:'detect'};
  await actions['plant-plan']('',{dataset});
  assert.match(body,/name="lesson_id"/);
  assert.match(body,/value="prior"/);
  assert.ok(!body.includes('<profile>'));
  assert.match(body,/value="">No prior finding/);
  await assert.rejects(actions['plant-plan']('',{dataset:{...dataset,head:'old'}}),/changed/);
  d.current={...data,head:'reworked'};
  await actions['plant-plan']('',{dataset:{...dataset,head:'reworked'}});
  assert.doesNotMatch(body,/name="lesson_id"/);
});
test('a stale unit view is held when a newer head arrives during loading',async()=>{
  const api=async(name,args)=>({get_production_policy:policy,get_production_unit:data,production_timeline:{items:[failure]},
                           get_unit_investigation:{...detail,current:{...data,head:'new'}}})[name];
  await assert.rejects(loadProduction(api,project,'#production/cell/037?check=detect&failure=obs',actor),/changed/);
});
test('preview is pinned to the visible unit and only offers known targets, never writes',async()=>{
 const {productionActions}=await import('../gantry/web/studio_production.js');
 const preview=unitDetail(project,data,{items:[]},policy,0,actor);
 assert.match(preview,/Preview target correction/);
 assert.doesNotMatch(unitDetail(project,{...data,policy_id:'retired'},{items:[]},policy,0,actor),/Preview target correction/);
 const calls=[];let html;
 const actions=productionActions({modal:(title,body,submit)=>{html=body;assert.equal(submit,null);},api:async(cmd,args)=>{
    calls.push(cmd);
    if(cmd==='get_production_unit')return data;
    assert.deepEqual(args,{project_id:project.id,unit:'037',expected_head:'obs',policy_version:1,changes:{profile:'1.5'},touched:['profile']});
    return {...data,hypothetical:true};
 }});
 await actions['plant-preview']('',{dataset:{project:'cell',unit:'037',head:'obs',policy:'p'}});
 assert.deepEqual(calls,['get_production_unit','preview_unit_rework']);
 assert.match(html,/optics/);assert.match(html,/detect/);assert.match(html,/No changes/);
 await assert.rejects(actions['plant-preview']('',{dataset:{project:'cell',unit:'037',head:'stale',policy:'p'}}),/changed/);
});
test('station history and the displayed evidence must share a head and policy', async()=>{
 for(const timeline of [{head:'later',current_policy_id:'p'},{head:'obs',current_policy_id:'p2'}]){
   const api=async name=>({get_production_policy:policy,get_production_unit:data,production_timeline:{items:[],...timeline}})[name];
   await assert.rejects(loadProduction(api,project,'#production/cell/037',actor),/changed/);
 }
});
