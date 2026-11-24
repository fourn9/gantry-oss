import test from 'node:test';
import assert from 'node:assert/strict';
import {incidentEvidence, observationArgs, reviewArgs, reviewHistory, canAct} from '../gantry/web/studio_incident.js';

test('field evidence preserves conflicts, unknown fields and their sources', () => {
  const html=incidentEvidence({unit:'unit-4',signal_revision:'report-2',fields:{
    hardware:{status:'conflict',evidence:[{value:'A',source:'fleet',revision_id:'first'},{value:'B',source:'technician',revision_id:'second'}]},
    firmware:{status:'reported',value:'fw7'},configuration:{status:'unknown'}}});
  for(const text of ['unit-4','report-2','Conflicting reports','fleet','technician','Unknown','fw7'])assert.ok(html.includes(text),text);
});
test('recording a report preserves an unknown firmware and the external event ID',()=>{
  const args=observationArgs({integration_id:'i',source_event_id:'event1',unit:'r',title:'observation',body:'detail',occurred_at:'2026-11-24T12:00',hardware:'A',firmware:'',configuration:''});
  assert.deepEqual(args.observed_configuration,{hardware:'A'});
  assert.equal(args.source_event_id,'event1'); assert.match(args.occurred_at,/Z$/);
});
const detail={work:{id:'work',project_id:'p'},selected:{state:{id:'state'},requirement_coverage:{items:[{requirement_id:'r',revision_id:'rev'}]},manifest:{'shape.step':{hash:'a'},'control.py':{hash:'b'}}},participants:[{id:'eng'}]};
test('review submission derives exact artifact hashes and requirement revision from displayed state',()=>{
  const fields={requirement:'r',disposition:'discrepancy',finding:'Mismatch',first:'shape.step',first_role:'design',second:'control.py',second_role:'control',mention:'eng'};
  const args=reviewArgs(detail,fields);assert.deepEqual(args.sources,[{path:'shape.step',role:'design',hash:'a'},{path:'control.py',role:'control',hash:'b'}]);
  assert.equal(args.revision_id,'rev');assert.equal(args.state_id,'state');assert.deepEqual(args.mentions,['eng']);
  assert.throws(()=>reviewArgs(detail,{...fields,second:'shape.step'}),/different/);
  assert.throws(()=>reviewArgs(detail,{...fields,second:'missing'}),/this version/);
  const html=reviewHistory([{...args,finding:'<unsafe>',state_id:'state'}],'p','state');assert.ok(html.includes('%22hash%22'));assert.ok(html.includes('&lt;unsafe&gt;'));
});
test('read-only and scoped record principals get only their authorized incident controls',()=>{
  assert.equal(canAct({kind:'human',permissions:['read']},'ingest_signal','record'),false);
  assert.equal(canAct({kind:'human',permissions:['read','record'],allowed_commands:['get_signal']},'ingest_signal','record'),false);
});

import {inbox} from '../gantry/web/views.js';
import {checks} from '../gantry/web/studio_views.js';

test('Incoming respects project scope and read-only access while keeping source navigation',()=>{
  const data={projects:[{id:'a',name:'A'},{id:'b',name:'B'}],signals:[
    {id:'sa',project_id:'a',kind:'observation',title:'Local report'},{id:'sb',project_id:'b',kind:'observation',title:'Other report'}],
    sessions:[],integrations:[{project_id:'a',provider:'monitoring',enabled:true}]};
  const html=inbox(data,{kind:'human',permissions:['read']},'a');
  assert.ok(html.includes('Local report'));assert.ok(!html.includes('Other report'));
  assert.ok(html.includes('data-action="source"'));assert.doesNotMatch(html,/data-action="(?:record-observation|from-source|connect-monitoring)"/);
  assert.match(inbox(data,{kind:'human',permissions:['read','record','work']},'a'),/Record field observation/);
  assert.doesNotMatch(inbox(data,{kind:'human',permissions:['read','record','work']},'b'),/Record field observation/);
});
test('findings respect selected shared state, capability and server truncation',()=>{
  const state={...detail.selected,engineering:{checks:[]},evaluations:[]};
  const input={...detail,selected:state,can_record_requirement_review:true,requirement_reviews_truncated:true,
    requirement_reviews:[{state_id:'state',requirement_id:'r',revision_id:'rev',disposition:'reviewed',finding:'Visual review',sources:[],work_id:'work',thread_id:'thread'},
      {state_id:'other',finding:'Old review'}]};
  const html=checks(input);
  assert.match(html,/Record integration finding/);assert.match(html,/Visual review/);assert.match(html,/latest 50/);
  assert.doesNotMatch(html,/Old review/);assert.match(html,/Not tested/);
  assert.doesNotMatch(checks({...input,can_record_requirement_review:false}),/Record integration finding/);
});

import {formCommand} from '../gantry/web/studio_incident.js';
test('a resubmitted form uses the same intent after a lost reply; editing it creates a separate intent',async()=>{
  const calls=[];
  const send=formCommand(async (command,args,key)=>{calls.push(key);if(calls.length===1)throw new Error('Interrupted');},'create_product_session');
  await assert.rejects(send({title:'First'}),/Interrupted/);await send({title:'First'});await send({title:'Changed'});
  assert.equal(calls[0],calls[1]);assert.notEqual(calls[1],calls[2]);
});

test('user environment metadata cannot impersonate a pinned field report',()=>{
  const incident={title:'Report from fixture',signal_revision:'r',fields:{}};
  const state={...detail.selected,engineering:{checks:[]},evaluations:[],state:{id:'state',context:{environment:{incident}}}};
  const input={...detail,selected:state};
  assert.doesNotMatch(checks(input),/<summary>Field incident<\/summary>/);
  assert.match(checks({...input,selected:{...state,state:{...state.state,incident}}}),/<summary>Field incident<\/summary>/);
});
