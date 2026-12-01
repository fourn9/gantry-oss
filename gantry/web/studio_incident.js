import {intentKey} from './intent_key.js';
import {esc as e, options, short} from './ui.js';
import {libraryURL} from './studio_model.js';

const dimensions=['hardware','firmware','configuration'];
const titles={hardware:'Hardware',firmware:'Firmware',configuration:'Configuration',state_id:'Reported development state'};
// Retrying a lost response must return the original case, work item or mention.
export function formCommand(api,command){
  let payload,key;
  return args=>{
    const next=JSON.stringify(args);
    if(next!==payload){payload=next;key=intentKey();}
    return api(command,args,key);
  };
}

export function canAct(actor,command,permission,human=false){
  return Boolean(actor && (!human || actor.kind==='human') &&
    (!actor.allowed_commands || actor.allowed_commands.includes(command)) &&
    (actor.permissions?.includes('admin') || actor.permissions?.includes(permission)));
}

export function incidentEvidence(incident){
  if(!incident)return '';
  const statuses={reported:'Reported',unknown:'Unknown',conflict:'Conflicting reports'};
  const keys=incident.state_evidence?[...dimensions,'state_id']:dimensions;
  const rows=keys.map(key=>{
    const field=(key==='state_id'?incident.state_evidence:incident.fields?.[key])||{status:'unknown'};
    const citations=(field.evidence||[]).map(item=>
      `<li>${e(item.value)} · ${e(item.source)}${item.observed_at?' · '+e(item.observed_at):''} <code>${e(item.revision_id)}</code></li>`).join('');
    return `<dt>${titles[key]}</dt><dd>${e(statuses[field.status]||'Unknown')}${field.value?' · '+e(field.value):''}${citations?`<details><summary>Source evidence</summary><ul>${citations}</ul></details>`:''}</dd>`;
  }).join('');
  const reference=incident.basis_kind
    ? `<p class="caption">${incident.basis_kind==='reported_state'?'Investigation starts at reported state':'Investigation starts at selected working reference'} <code>${e(incident.working_state_id||incident.working_snapshot)}</code></p>`:'';
  const attachments=(incident.artifact_revisions||[]).map(ref=>`<li><code>${e(ref)}</code></li>`).join('');
  const missing=incident.unavailable_artifact_count||0;
  const evidence=attachments||missing?`<details><summary>Attached evidence</summary><ul>${attachments}</ul>${missing?`<p>${e(missing)} unavailable</p>`:''}</details>`:'';
  return `<div class="section"><h3>Field configuration</h3><p class="caption">${e(incident.unit||'Unidentified unit')} · ${e(incident.occurred_at||'Time unknown')}<br>Report revision <code>${e(incident.signal_revision)}</code></p><dl class="context-list">${rows}</dl>${reference}${evidence}</div>`;
}

export function observationFields(connections,bundles=[]){
  return `<label>Reporting source<select name="integration_id" required>${options(connections)}</select></label>
    <div class="form-row"><label>Event ID<input name="source_event_id" maxlength="240" required></label><label>Unit ID<input name="unit" maxlength="240" required></label></div>
    <label>Occurrence time (local)<input name="occurred_at" type="datetime-local" required></label>
    <label>Title<input name="title" required maxlength="240"></label><label>Observation<textarea name="body" required></textarea></label>
    <details><summary>Reported configuration</summary>${dimensions.map(key=>`<label>${titles[key]}<input name="${key}" placeholder="Unknown" maxlength="240"></label>`).join('')}</details>
    ${bundles.length?`<label>Evidence bundle (optional)<select name="evidence"><option value="">None</option>${options(bundles.map(b=>({id:b.snapshot,name:b.summary+' · '+short(b.snapshot)})))}</select></label>`:''}`;
}

export function observationArgs(values){
  const {integration_id,source_event_id,unit,title,body,occurred_at}=values;
  return {integration_id,source_event_id:source_event_id.trim(),unit:unit.trim(),title:title.trim(),body:body.trim(),
    occurred_at:new Date(occurred_at).toISOString(),...(values.evidence?{artifact_revisions:[values.evidence]}:{}),observed_configuration:Object.fromEntries(
      dimensions.filter(key=>values[key]?.trim()).map(key=>[key,values[key].trim()]))};
}

const roles=['design','control','test','other'];
const slots=['first','second','third'];
export function requirementReviewForm(detail){
  const v=detail.selected;
  const requirements=v.requirement_coverage?.items||[];
  const paths=Object.keys(v.manifest).sort();
  const sourceFields=slots.map((slot,index)=>`<div class="form-row"><label>Source ${index+1}${index===2?' (optional)':''}<input name="${slot}" list="review-files" ${index<2?'required':''}></label><label>Role<select name="${slot}_role">${options(roles.map(id=>({id,name:id})),'id','name',roles[index])}</select></label></div>`).join('');
  return `<p class="caption">Shared state <code>${e(v.state.id)}</code></p>
    <label>Requirement<select name="requirement" required><option value="">Choose a requirement</option>${options(requirements.map(r=>({id:r.requirement_id,name:(r.description||r.requirement_id)+' · '+short(r.revision_id)})))}</select></label>
    <datalist id="review-files">${paths.map(p=>`<option value="${e(p)}"></option>`).join('')}</datalist>${sourceFields}
    <label>Finding type<select name="disposition"><option value="discrepancy">Discrepancy</option><option value="reviewed">Reviewed together</option></select></label>
    <label>Finding<textarea name="finding" required maxlength="2000" placeholder="What agrees or differs across these files?"></textarea></label>
    <label>Notify a teammate<select name="mention"><option value="">No mention</option>${options(detail.participants.map(p=>({id:p.id,name:p.name||p.id})))}</select></label>`;
}

export function reviewArgs(detail,values){
  const state=detail.selected;
  const req=state.requirement_coverage?.items.find(r=>r.requirement_id===values.requirement);
  if(!req)throw new Error('Select a requirement from this version.');
  const sources=[];
  for(const slot of slots){
    const path=values[slot];
    if(slot==='third'&&!path)continue;
    if(!Object.hasOwn(state.manifest,path)||!roles.includes(values[slot+'_role']))throw new Error('Select a saved file and role for this version.');
    if(sources.some(s=>s.path===path))throw new Error('Select different files for each source.');
    sources.push({path,role:values[slot+'_role'],hash:state.manifest[path].hash});
  }
  return {work_id:detail.work.id,state_id:state.state.id,requirement_id:req.requirement_id,revision_id:req.revision_id,
    disposition:values.disposition,finding:values.finding.trim(),sources,mentions:values.mention?[values.mention]:[]};
}

export function reviewHistory(reviews,project,state,truncated=false){
  const items=(reviews||[]).filter(r=>r.state_id===state);
  if(!items.length)return '';
  return `<div class="section"><h3>Cross-discipline findings</h3>${items.map(r=>{
    const req={kind:'requirement',requirement_id:r.requirement_id,revision_id:r.revision_id};
    const reqURL=libraryURL(project,'','requirements',state,req);
    const discussion='studio-work/'+[r.work_id,state,r.thread_id].map(encodeURIComponent).join('/');
    return `<article><strong>${r.disposition==='discrepancy'?'Discrepancy':'Reviewed together'}</strong> · <a href="#${e(reqURL)}">${e(r.requirement_id)} · ${e(short(r.revision_id))}</a><p class="text-block">${e(r.finding)}</p>
      <ul>${r.sources.map(s=>`<li>${e(s.role)} · <a href="#${e(libraryURL(project,'','files',state,{kind:'file',path:s.path,hash:s.hash}))}">${e(s.path)}</a> <code>${e(short(s.hash))}</code></li>`).join('')}</ul><a href="#${e(discussion)}">Open finding in work</a> · ${e(r.author)}</article>`;
  }).join('')}${truncated?'<p>Showing the latest 50 findings.</p>':''}</div>`;
}
