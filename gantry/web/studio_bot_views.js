import {esc as e,short} from './ui.js';
const button=(name,label,value='',extra='')=>`<button type="button" data-studio="${name}" data-value="${e(value)}" ${extra}>${label}</button>`;
export function requestStatus(r){
  if(r.status==='pending')return r.runtime?.presence==='online'?'Queued':'Queued · runtime offline';
  if(r.status==='running')return r.runtime?.presence==='online'?'Working':'Connection lost · recovery required';
  return ({waiting:'Waiting for reports',held:'Paused · recovery required',handoff_requested:'Handoff pending',completed:'Completed',blocked:'Needs attention',failed:'Failed',cancelled:'Stopped'})[r.status]||r.status;
}
export function requestActions(detail){
  return `<div class="studio-bot-actions">${detail.can_ask_bot?button('ask-bot','Ask Crew agent'):''}${detail.can_assign_bot?button('assign-bot','Assign work'):''}</div>`;
}
export function requestList(detail,selection){
  const same=r=>r.state_id===selection.state_id&&JSON.stringify(Object.entries(r.anchor).sort())===JSON.stringify(Object.entries(selection.anchor).sort());
  return (detail.bot_requests||[]).filter(same).map(r=>`<div class="studio-bot-request"><div><strong>${e(r.bot_name)}</strong><span>${e(r.mode==='ask'?'Question':'Assigned work')}</span></div>${r.body?`<p>${e(r.body.slice(0,180))}${r.body.length>180?'…':''}</p>`:''}${detail.can_comment?button('reply','Reply'):''}<p>${e(requestStatus(r))}</p>${checkSummary(r)}${r.body?.length>180||r.hold_reason?`<details><summary>Request details</summary>${r.body?.length>180?`<p>${e(r.body)}</p>`:''}${r.hold_reason?`<p>${e(r.hold_reason)}</p>`:''}</details>`:''}${r.result_work_id?`<a href="#studio-work/${encodeURIComponent(r.result_work_id)}">Open candidate →</a>`:''}${r.children?.length?`<details><summary>${r.children.length} delegated task${r.children.length===1?'':'s'}</summary>${r.children.map(c=>`<p>${e(c.bot_id)}${c.candidate_id?' · '+e(c.candidate_id):''} · ${e(c.status)}${c.change_id?` <a href="#studio-work/${encodeURIComponent(c.change_id)}">Open candidate</a>`:''}</p>`).join('')}</details>`:''}${r.can_stop&&r.stop_scope?button('stop-request','Stop work',r.id,`aria-label="Stop work by ${e(r.bot_name)}"`):''}${r.can_handoff&&!['completed','failed','blocked','cancelled','handoff_requested'].includes(r.status)?button('handoff-bot','Hand off',r.id):''}${r.handoff?.phase==='requested'&&r.can_acknowledge?button('ack-handoff','Confirm executor stopped',r.id):''}${r.handoff?.phase==='ready'?'<small>Waiting for the receiving Bot to connect and accept.</small>':''}</div>`).join('');
}
export function teamView(team){
  if(!team.sessions.length)return '<p>Import a saved project and start work before configuring its team.</p>';
  return team.sessions.map(s=>`<section class="studio-team-session"><div class="studio-row"><strong>${e(s.title)}</strong>${s.can_configure?button('crew-setup','Initial team setup',s.id)+button('team-add','Add Bot',s.id):''}</div><p class="studio-small">${s.project?e(s.project.goal):'No team configured'} · ${s.mode==='execute'?'Assigned execution enabled':'Execution disabled'}</p>${s.bots.map(({bot:b,binding,runtime,continuation})=>`<div class="studio-team-member"><div><strong>${e(b.name)}</strong><small>${e(b.profile.mission)}${b.parent_bot_id?' · Reports to '+e(s.bots.find(r=>r.bot.id===b.parent_bot_id)?.bot.name||b.parent_bot_id):''}</small><small>${e(binding.write_scope.join(', ')||'Read only')} · ${e(binding.principal_id)}</small>${continuation?`<small>${e(scheduleStatus(continuation))}</small>`:''}</div><div><span>${e(runtime.presence.replaceAll('_',' '))}</span>${continuation?button('bot-schedule','Schedule',s.id+'|'+b.id,`aria-label="Schedule for ${e(b.name)}"`):''}${s.can_configure?button('team-edit','Edit',s.id+'|'+b.id)+button('bot-runtime','Runtime',s.id+'|'+b.id):''}</div></div>`).join('')||'<p>No Bots yet. Each Bot keeps its identity and experience across work.</p>'}<div class="studio-bot-actions">${s.can_configure?button('team-execution','Execution settings',s.id):''}${button('agent-connect','Connect a customer agent',s.id)}</div></section>`).join('')+'<p class="studio-small">Bots use your agent runtime and account. Opening this panel starts no process. Mentor is a separate, optional review workflow.</p>';
}
export function requestForm(s,detail,selection,mode,draft){
  const paths=selection.anchor.path?[selection.anchor.path]:detail.work.write_scope;
  const covers=r=>paths.every(p=>r.binding.write_scope.some(x=>x==='*'||p===x||p.startsWith(x.replace(/\/$/,'')+'/')));
  const bots=s.bots.filter(r=>r.bot.enabled&&r.binding.enabled).sort((a,b)=>Number(covers(b))-Number(covers(a)));
  return `<p>${e(detail.work.title)} · ${e(selection.anchor.path||'Entire work')}${selection.anchor.line?':'+selection.anchor.line:''} · ${e(short(selection.state_id))}</p><label>Bot<select name="bot" required>${bots.map(r=>`<option value="${e(r.bot.id)}">${e(r.bot.name)} · ${e(r.runtime.presence.replaceAll('_',' '))}</option>`).join('')}</select></label><label>${mode==='ask'?'Question':'Purpose'}<textarea name="body" required maxlength="4000">${e(draft||'')}</textarea></label>${mode==='assign'?`<label>Files or directories this Bot may change (one per line)<textarea name="scope" required>${e((selection.anchor.path?[selection.anchor.path]:detail.work.write_scope).join('\n'))}</textarea></label><label>Done when (one condition per line)<textarea name="completion" required></textarea></label>${checksForm()}`:'<p>Read-only question. No file edits, tool execution, adoption or automatic assignment.</p>'}<p class="studio-small">${s.mode!=='execute'?'Execution is currently disabled. The request will wait until the owner enables it.': 'An offline Bot keeps the request queued until its customer runtime connects.'}</p>`;
}

function checkSummary(r){
  const receipt=r.verified_submission;
  if(receipt?.state_id && receipt.state_id===r.result_state_id && r.status==='completed'){
    return `<p class="studio-small">Checks passed · ${e(Object.keys(receipt.checks).join(', '))} · ${e(short(r.result_state_id))} · Not adopted by this submission</p>`;
  }
  return r.submission_checks?`<p class="studio-small">Checks required · ${e(r.submission_checks.check_ids.join(', '))} · No confirmed result here</p>`:'';
}
function checksForm(){
  return `<details class="crew-options"><summary>Required checks · optional</summary>
    <p class="studio-small">Leave blank to allow an unverified update. For checked delivery, include the report files in the editable scope.</p>
    <label>Saved plan path<input name="plan_path" placeholder="physical-plan.json"></label>
    <label>Check IDs, one per line<textarea name="check_ids" rows="2"></textarea></label>
    <label class="onboarding-consent"><input type="checkbox" name="independent"> Require a separate verifier and identity</label></details>`;
}
function scheduleStatus(c){
  const names={one_off:'Individual assignments only',awaiting_watch:'No watch or due date set',offline:'Waiting for the assigned runtime',
    needs_review:'Review required · '+(c.reason||'settings changed'),configured:'Reassessment configured'};
  if(c.status==='one_off')return names.one_off;
  const facts=[names[c.status]||'Unknown schedule'];
  if(c.watched_files || c.watched_tasks)facts.push(`${c.watched_files} files, ${c.watched_tasks} tasks`);
  if(c.due_at)facts.push('Due '+new Date(c.due_at).toLocaleString());
  if(c.next_due_at)facts.push('Next interval '+new Date(c.next_due_at).toLocaleString());
  return facts.join(' · ');
}
export function scheduleForm(row){
  const c=row.continuation;
  const mode=c.status==='one_off'?'one_off':c.routine?'routine':'watch';
  const options=[['one_off','Individual assignments only'],['watch','Changes or due dates'],['routine','Watches and interval']];
  const text=(title,key,values)=>`<label>${title}<textarea rows="2" name="${key}">${e((values||[]).join('\n'))}</textarea></label>`;
  return `<p><strong>${e(row.bot.name)}</strong> · ${e(scheduleStatus(c))}</p>
    <label>Reassess<select name="cadence">${options.map(([key,name])=>`<option value="${key}" ${key===mode?'selected':''}>${name}</option>`).join('')}</select></label>
    <div class="crew-schedule-options">
    <p class="studio-small">The Bot sets watches and due dates. A connected continuity worker uses your account. A new interval starts when saved. Changing the schedule invalidates earlier scheduled work.</p>
    <label class="crew-interval">Interval in minutes<input name="minutes" type="number" step="any" value="${e((c.routine?.interval_ms||3600000)/60000)}"></label>
    ${text('Editable paths · leave empty for read only','scope',c.write_scope)}
    ${text('Saved dependencies · one per line','depends',c.dependencies)}
    ${text('Done when · required for reassessment','completion',c.completion)}
    </div>`;
}
export function stopForm(r){
  const n=r.stop_scope.descendants.length;
  return `<p>${e(r.bot_name)} · ${n} delegated tasks still active, including ${r.stop_scope.running.length} running or paused.</p>
    ${n?'<label class="onboarding-consent"><input name="subtree" type="checkbox"> Also stop the delegated tasks</label><p class="studio-small">If unchecked, delegated work continues.</p>':''}
    <p class="studio-small">Consultations stay separate. Local tools may still be running. Check the runtime before handing off.</p>
    <label>Reason for stopping<textarea name="reason" required></textarea></label>`;
}
