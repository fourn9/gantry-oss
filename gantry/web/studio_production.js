import {esc as e, button, short, time} from './ui.js';
import {canAct,formCommand} from './studio_incident.js';

const encode = encodeURIComponent;
const route = (pid,unit='') => '#production/'+encode(pid)+(unit?'/'+encode(unit):'');
const failureURL = (pid,unit,check,id) =>
  route(pid,unit)+'?check='+encode(check)+'&amp;failure='+encode(id);
const names = value => value?.length?value.map(e).join(', '):'None';
const station = v => e(v||'Unknown');
const buttons = values => '<div class="plant-tools">'+values.filter(Boolean).join('')+'</div>';
const status = {measured:'Measured',reuse_candidate:'Reuse candidate',rerun:'Rerun'};
const valueLabel = v => v==null?'Unknown':e(v);
const stamp = v => v?`<time title="${e(v)}" datetime="${e(v)}">${e(time(v))}</time>`:'Time not reported';
const scopeNote = 'Reported checks only. No shipment authorization.';

function differences(values, label){
  const rows=Object.entries(values||{}).map(([item,v])=>
    `<li><strong>${e(item)}</strong> · ${valueLabel(v.before)} → ${valueLabel(v.after)}</li>`).join('');
  return rows?`<div class="plant-diff"><h3>${e(label)}</h3><ul>${rows}</ul></div>`:'';
}

export function productionEvidence(report){
  if(!report)return '';
  const links=report.failures.map(f=>
    `<li><a href="${failureURL(report.project_id,report.unit,f.check_id,report.failure_id)}">${e(f.check_id)} · ${e(f.code)} →</a> · ${e(f.distinct_units)} affected unit(s)</li>`).join('');
  return `<section class="plant"><h3>Production · ${e(report.unit)}</h3>
    ${report.historical?'<p>Earlier observation. Open the unit to see its current checks.</p>':''}
    <ul>${links}</ul>${report.truncated?'<p>Showing the first three failures.</p>':''}
    <a href="${route(report.project_id,report.unit)}">Review unit →</a></section>`;
}

export function unitList(project,page,after=0){
  const pid=project.id;
  const rows=page.items.map(u=>`<a class="plant-row" href="${route(pid,u.unit)}">
    <strong>${e(u.unit)}</strong><span>${e(u.stage)}</span><span>Process ${station(u.process_revision)}</span>
    <span>${e(u.outstanding_checks)} outstanding${u.target_mismatch?' · Target differs':''}</span></a>`).join('');
  return `<div class="page plant">
    <a href="#studio/${encode(pid)}/~/work">← ${e(project.name)}</a>
    <h1>Production</h1>
    <form id="plant-find"><label>Unit ID<input name="unit" required maxlength="160" autocomplete="off"></label><button type="submit">Find unit</button></form>
    <p>Latest reported stage per unit. An outstanding check may be missing or need a rerun.</p>
    ${rows||'<p>No units reported on this page.</p>'}
    ${buttons([after?`<a href="${route(pid)}">First page</a>`:'',
      page.has_more?`<a href="${route(pid)}?after=${e(page.cursor)}">Next page →</a>`:''])}</div>`;
}

export function unitDetail(project,u,timeline,policy,after=0,actor){
  const pid=project.id;
  const heading=`<a href="${route(pid)}">← All units</a><h1>Unit ${e(u.unit)}</h1>
    <p>${e(u.stage)} · Process ${station(u.process_revision)} · Policy v${e(policy.version)} · ${stamp(u.occurred_at)}</p>`;
  const preview=u.policy_id===policy.id&&Object.keys(u.target_differences).length&&canAct(actor,'preview_unit_rework','read');
  const config=Object.entries(u.configuration).map(([k,v])=>`<dt>${e(k)}</dt><dd>${valueLabel(v)}</dd>`).join('');
  const checks=policy.checks.map(({id})=>{
    const c=u.checks[id];
    const link=u.faults?.[id]?`<a href="${failureURL(pid,u.unit,id,u.faults[id])}">Last failure →</a>`:'';
    const outcome=c.receipt?`Last result · ${e(c.receipt.status)} ${e(c.receipt.code)}`:'Not measured';
    return `<div class="plant-row"><strong>${e(id)}</strong><span>${e(status[c.decision]||'Unknown')}</span>
      <span>${outcome}</span><span>${link||e(c.stage)}</span>
      <details><summary>Basis</summary>
        <p>Inputs · ${names(c.inputs)}<br>Prerequisites · ${names(c.requires)}<br>Reasons · ${names(c.reasons)}</p>
        ${c.receipt?`<code>${e(c.receipt.observation_id)}</code>`:''}</details></div>`;
  }).join('');
  const records=timeline.items.map(item=>{
    const results=item.results.map(r=>r.status==='fail'
      ?`<a href="${failureURL(pid,u.unit,r.id,item.id)}">${e(r.id)} · ${e(r.code)} →</a>`:`${e(r.id)} · ${e(r.status)}`);
    return `<details><summary>${e(item.stage)} · ${item.occurred_at?stamp(item.occurred_at):e(short(item.id))}</summary><p>${results.join(' / ')||'No checks reported'}</p>
      <pre>${e(JSON.stringify(item,null,2))}</pre></details>`;
  }).join('');
  return `${heading}
    ${u.policy_id!==policy.id?'<p>Inspection policy changed. A new observation is required.</p>':''}
    ${differences(u.target_differences,'Target → reported')}
    ${preview?`<button data-action="plant-preview" data-project="${e(pid)}" data-unit="${e(u.unit)}"
      data-head="${e(u.head)}" data-policy="${e(policy.id)}">Preview target correction</button>`:''}
    ${u.missing.length?`<p>Missing · ${names(u.missing)}</p>`:''}
    <details><summary>Installed configuration and test conditions</summary><dl class="context-list">${config}</dl><pre>${e(JSON.stringify(u.conditions,null,2))}</pre></details>
    <h2>Inspection scope</h2><p>${scopeNote}</p>
    ${checks}<h2>Station history</h2>${records||'<p>No observations on this page.</p>'}
    ${buttons([after?`<a href="${route(pid,u.unit)}">First page</a>`:'',
      timeline.has_more?`<a href="${route(pid,u.unit)}?after=${e(timeline.cursor)}">Next page →</a>`:''])}`;
}

function actionButton(action,label,d,id=''){
  return `<button data-action="${action}" data-id="${e(id)}" data-project="${e(d.failure.project_id)}" data-unit="${e(d.failure.unit)}"
    data-head="${e(d.current.head)}" data-failure="${e(d.failure.id)}" data-check="${e(d.check_id)}">${e(label)}</button>`;
}

export function caseView(project,d,actor,policy){
  const unit=d.current, event=d.failure;
  const symptom=event.results.find(r=>r.id===d.check_id);
  const peer=d.comparison;
  const leads=d.matched_lessons.map(l=>`<li><a href="${failureURL(project.id,l.unit,d.check_id,l.failure_id)}">Unit ${e(l.unit)}</a> · ${e(l.cause)}
    ${l.available_at_report===false?'<br>Confirmed after this report.':''}
    <p>${e(l.resolution)}${l.avoid?'<br>Avoid · '+e(l.avoid):''}</p></li>`).join('');
  const usable=unit.policy_id===policy.id&&unit.faults[d.check_id]===event.id&&!d.cause_confirmed;
  const owner=actor?.id===project.owner||actor?.permissions?.includes('admin');
  const actions=d.actions.map(a=>{
    const request=usable&&d.request_options?.length&&canAct(actor,'request_unit_checks','work');
    const confirm=usable&&owner&&unit.checks[d.check_id]?.decision==='measured'&&canAct(actor,'confirm_unit_resolution','work',true);
    const lead=a.lead?`<a href="${failureURL(project.id,a.lead.unit,a.lead.check_id,a.lead.failure_id)}">Based on unit ${e(a.lead.unit)}</a>`:'';
    return `<li>${e(a.bot_id||a.author)} · ${e(a.hypothesis)}<p>${e(a.action)}${a.avoid?'<br>Avoid · '+e(a.avoid):''}</p>${lead}${buttons([
      actionButton('plant-action','Request history',d,a.id),request?actionButton('plant-retest','Request checks',d,a.id):'',
      confirm?actionButton('plant-confirm','Confirm finding',d,a.id):''])}</li>`;
  }).join('');
  return `<a href="${route(project.id,unit.unit)}">← Unit ${e(unit.unit)}</a><h1>${e(d.check_id)} · ${e(symptom?.code)}</h1>
    <p>${station(event.stage)} · ${stamp(event.occurred_at)} · ${e(d.distinct_units)} affected so far${d.recurring?' · Recurring':''}</p>
    ${d.historical?'<p>Earlier observation. The current inspection scope may have changed.</p>':''}
    ${d.finding?`<p>Confirmed by ${e(d.finding.confirmed_by)} · ${e(d.finding.cause)}<br>${e(d.finding.resolution)}</p>`:'<p>Cause unconfirmed. Treat each prior finding as a hypothesis.</p>'}
    ${buttons([canAct(actor,'create_product_session','work',true)?button('from-source','Investigate',event.signal_id):'',
      usable&&unit.rerun.includes(d.check_id)&&canAct(actor,'propose_unit_action','work')?actionButton('plant-plan','Propose action',d):''])}
    <h2>Failed configuration vs. passing peer</h2>
    ${peer?differences(peer.differences,'Passing unit '+peer.unit+' → '+unit.unit)||'<p>No reported differences from the passing unit.</p>':'<p>No comparable passing unit found.</p>'}
    ${d.peer_scan_truncated?'<p>Comparison limited to recently updated units.</p>':''}
    <details><summary>Failure record</summary><pre>${e(JSON.stringify(event,null,2))}</pre></details>
    <h2>Prior findings</h2>${leads?'<ul>'+leads+'</ul>':'<p>No compatible findings.</p>'}
    ${d.excluded_lessons.length?`<details><summary>Excluded findings</summary>${d.excluded_lessons.map(l=>`<p>${e(l.unit)} · ${names(l.reasons)}</p>`).join('')}</details>`:''}
    ${d.lessons_truncated?'<p>Showing the latest matches and selected exclusions.</p>':''}
    ${actions?'<h2>Proposals</h2><ul>'+actions+'</ul>':''}
    ${d.actions_truncated?'<p>Showing five recent proposals.</p>':''}
    ${(d.improvements||[]).map(c=>`<h2>Process change</h2><p>${e(c.title)}</p>
       ${buttons([button('plant-process','Review results',c.id),`<a href="#session/${encode(c.session_id)}">Open session →</a>`])}`).join('')}`;
}

export function changeReport(report){
  const stats=row=>`<p>Revision ${station(row.process_revision)} · ${e(row.observed_units)} reported ·
    ${e(row.recurring_units)} with recurrence · ${e(row.unknown_units)} unknown${row.truncated?' · Partial data':''}</p>`;
  return `<div class="plant"><h3>${e(report.proposal.title)}</h3><p>${e(report.proposal.acceptance)}</p>
    ${report.review_reasons?.length?`<p role="alert">Review required · ${names(report.review_reasons)}. Historical counts are retained.</p>`:''}
    <h3>Before</h3>${stats(report.before)}<h3>After</h3>${report.after?stats(report.after):'<p>No rollout recorded.</p>'}
    <p>Counted by unit and process revision. Counts alone cannot establish a cause.</p></div>`;
}

export async function loadProduction(api,project,hash,actor){
  const [path,query]=hash.split('?'), unit=decodeURIComponent(path.split('/')[2]||'');
  const params=new URLSearchParams(query);
  const after=Number(params.get('after')||0);
  const request={project_id:project.id};
  if(!unit)return unitList(project,await api('find_production_units',{...request,match:{},after,limit:40}),after);
  const ref={...request,unit}, check=params.get('check'),failure=params.get('failure');
  const [policy,current,detail]=await Promise.all([
    api('get_production_policy',request),api('get_production_unit',ref),
    check&&failure?api('get_unit_investigation',{...ref,check_id:check,failure_id:failure}):
                   api('production_timeline',{...ref,after,limit:15})]);
  const loaded=detail.current||detail;
  if(policy.id!==current.current_policy_id||loaded.head!==current.head||loaded.current_policy_id!==policy.id)
    throw new Error('The unit or policy changed. Refresh to review the new evidence.');
  return '<div class="page plant">'+(detail.current?caseView(project,detail,actor,policy):
         unitDetail(project,current,detail,policy,after,actor))+'</div>';
}

export function productionActions({api,modal,toast}){
  const text=(label,name)=>`<label>${label}<textarea name="${name}" maxlength="2000" required></textarea></label>`;
  function pinned(el){
    const {project,unit,head,failure,check}=el.dataset;
    return {project_id:project,unit,expected_head:head,failure_id:failure,check_id:check};
  }
  return {
    'plant-preview':async(id,el)=>{
      const {project:project_id,unit,head,policy}=el.dataset;
      const u=await api('get_production_unit',{project_id,unit});
      if(u.head!==head||u.current_policy_id!==policy||u.policy_id!==policy)throw new Error('Scope changed. Refresh the unit.');
      const changes=Object.fromEntries(Object.entries(u.target_differences).map(([k,d])=>[k,d.before]));
      const result=await api('preview_unit_rework',{project_id,unit,expected_head:head,policy_version:u.current_version,
          changes,touched:Object.keys(changes)});
      modal('Inspection preview',`<div class="plant"><p>Unit ${e(unit)} · No changes saved. Assumes only these inputs change.</p>
        ${differences(u.target_differences,'Target → reported')}
        <h3>Rerun</h3><p>${names(result.rerun)}</p>
        <h3>Reuse candidates</h3><p>${names(result.reuse_candidates)}</p>
        <p>${scopeNote}</p></div>`,null);
    },
    'plant-action':async id=>{
      const info=await api('get_unit_action',{action_id:id});
      const rows=info.requests.map(r=>`<li>${e(r.station)} · ${e(r.stage)} · ${e(r.status)}
        <p>${names(r.checks)}</p>${r.receipt_id?`<code>${e(r.receipt_id)}</code>`:''}</li>`).join('');
      modal('Request history','<div class="plant">'+(rows?'<ul>'+rows+'</ul>':'<p>No checks requested.</p>')+
        (info.requests_truncated?'<p>Showing the latest 50 requests.</p>':'')+'</div>',null);
    },
    'plant-process':async id=>modal('Process change',changeReport(await api('get_process_change',{process_change_id:id})),null),
    'plant-plan':async(id,el)=>{
      const pin=pinned(el), post=formCommand(api,'propose_unit_action');
      const {expected_head,...query}=pin;
      const d=await api('get_unit_investigation',query);
      const u=d.current;
      if(u.head!==expected_head||u.policy_id!==u.current_policy_id||d.cause_confirmed||
         u.faults[pin.check_id]!==pin.failure_id||!u.rerun.includes(pin.check_id))
        throw new Error('Scope changed. Refresh the unit.');
      const options=expected_head===pin.failure_id?d.matched_lessons.map(l=>
        `<option value="${e(l.id)}">Unit ${e(l.unit)} · ${e(l.cause.slice(0,80))}</option>`).join(''):'';
      const source=options?`<label>Prior finding<select name="lesson_id"><option value="">No prior finding</option>${options}</select></label>`:'';
      modal('Propose action',source+text('Hypothesis','hypothesis')+text('Proposed action','action')+
        '<label>What to avoid (optional)<input name="avoid" maxlength="2000"></label>'+
        '<p>Records a proposal for unit '+e(pin.unit)+'. No equipment will be operated.</p>',async form=>{
        const fields=new FormData(form);
        const plan={hypothesis:fields.get('hypothesis'),action:fields.get('action')};
        for(const key of ['lesson_id','avoid'])if(fields.get(key)?.trim())plan[key]=fields.get(key);
        await post({...pin,...plan});
        toast('Proposal recorded');
      },'Save proposal');
    },
    'plant-retest':async(id,el)=>{
      const {expected_head,...pin}=pinned(el), post=formCommand(api,'request_unit_checks');
      const detail=await api('get_unit_investigation',pin);
      if(detail.current.head!==expected_head||!detail.request_options.length)throw new Error('Scope changed. Refresh the unit.');
      const options=detail.request_options.map((r,i)=>`<option value="${i}">${e(r.station)} · ${e(r.stage)} · ${names(r.checks)}</option>`);
      modal('Request checks',`<label>Station, stage and checks<select name="index">${options.join('')}</select></label>
        ${detail.request_options_truncated?'<p>Showing the first 64 station and stage choices.</p>':''}
        <p>Requests are held for the authorized station. Gantry does not operate equipment.</p>`,async form=>{
        const option=detail.request_options[Number(new FormData(form).get('index'))];
        await post({action_id:id,expected_head,station:option.station,stage:option.stage});
        toast('Checks requested');
      },'Request checks');
    },
    'plant-confirm':(id,el)=>{
      const {unit,expected_head}=pinned(el), post=formCommand(api,'confirm_unit_resolution');
      modal('Confirm finding',`<p>Confirm the finding for unit ${e(unit)} after a new measurement.
        Other units may use it as a lead.</p>`+text('Cause','cause')+text('Resolution','resolution')+text('Evidence and rationale','reason'),
        async form=>{
          await post({action_id:id,expected_head,...Object.fromEntries(new FormData(form))});
          toast('Finding recorded');
        },'Confirm finding');
    }
  };
}
