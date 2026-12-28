"""Current, actor-scoped projections. Decisions and acceptance stay with authorized callers."""
import base64
import hmac
import json

from .model import Fault, canonical, digest, require
from .requirement_traceability import stale_refs
from .engineering_index import impacts

ROW_LIMIT = 64
SECTION_LIMIT = 66000  # reserve envelope and cursor space below the 96 KiB response limit
GROUPS = ('wait_for','gaps','missing_dependencies','measurements','requirements','open_checks',
          'changes','dependencies','components','impacts')


def _pick(row, keys):
    return {k:row[k] for k in keys.split() if k in row}


def _confirmed(row, proof):
    """Name only comparisons made against the selected revision, never fill gaps."""
    if row['decision'] == 'hold':
        return []
    changes = set(row['decision_reasons'])
    matched = []
    if 'subject_binding_changed' not in changes and row.get('target_subject') == proof['subject']:
        matched.extend(('unit', 'assembly', 'configuration'))
    if 'check_definition_changed' not in changes:
        if 'conditions_changed' not in changes:
            matched.append('conditions')
        if 'criterion_changed' not in changes and 'reassessment' not in row:
            matched.append('criterion')
        if 'procedure_changed' not in changes:
            matched.append('procedure')
        if row.get('requirement_refs') and not row.get('requirement_changes'):
            matched.append('requirement')
        if 'input_changed' not in changes:
            matched.append('direct_inputs')
        if (not changes.intersection({'observed_dependency_changed','dependency_scope_changed'}) and
                proof['coverage'] == 'attested_for_declared_branches'):
            matched.append('branch_inputs')
    return matched


def measurement(row, purpose):
    item = _pick(row, 'check_id plan_path decision source_state_id execution_id status inspection reassessment')
    item['reasons'] = row['decision_reasons']
    item['changes'] = row['changes']
    if 'source_proof' in row:
        item['source_features'] = [{**_pick(x,'feature frame unit precision extractor'),
            'source_sha256':x['source_sha256'],'projection_sha256':x['projection_sha256']}
            for x in row['source_proof']['features']]
        if 'target_proof' in row:
            item['target_features'] = [_pick(x,'feature source_sha256 projection_sha256')
                for x in row['target_proof']['features']]
    if row.get('report_sha256'):
        item['evidence'] = dict(snapshot=row['output_snapshot'], path=row['report_path'], sha256=row['report_sha256'])
    if row.get('requirement_changes'):
        item['requirement_changes'] = row['requirement_changes']
    proof = row.get('scope_evidence')
    if proof:
        missing = sorted(proof['declared']['branches'].keys() - proof['observed']['branches'].keys())
        item.update(coverage=proof['coverage'], missing_branches=missing,
                    input_paths=sorted(row['inputs']), confirmed_unchanged=_confirmed(row, proof),
                    prerequisites=sorted({p for v in proof['declared']['branches'].values() for p in v}),
                    declared_branches=sorted(proof['declared']['branches']),
                    observed_branches=sorted(proof['observed']['branches']))
        # An approved recipe identifies an operation, never execution authority.
        approved = row.get('target_recipe_hash') == row.get('recipe_hash') and row.get('recipe')
        item['approved_recipe'] = row.get('target_recipe') or approved or None
        if item['approved_recipe']:
            item['approved_recipe_hash'] = row['target_recipe_hash']
        if purpose == 'verify':
            item['scope'] = {**proof, 'bindings':row['bindings'], 'target_subject':row.get('target_subject'),
                             'inputs':row['inputs'], 'requirements':row['requirement_refs']}
            item['comparisons'] = row['comparisons']
        elif purpose == 'plan':
            item['components'] = proof['components']
    return item


def _broken(item):
    return bool(item.get('source_exit_code') not in (None,0)
                or item.get('source_execution_status') not in (None,'completed')
                or 'execution_not_valid_or_completed' in item['decision_reasons'])


def outcome(items, partial):
    if partial or not items:
        return 'hold'
    # The current acquisition failure is the next action. Preserve earlier
    # violations in decision_reasons without mislabelling an aborted process.
    if any(_broken(i) for i in items):
        return 'execution_failed'
    if any(i.get('inspection',{}).get('verdict')=='fail' or 'prior_failure' in i['decision_reasons']
           for i in items):
        return 'failed_check'
    if any(i['decision']=='hold' for i in items):
        return 'hold'
    if any(i['decision']=='rerun' for i in items):
        return 'checks_required'
    if any(i['status']!='pass' for i in items):
        return 'failed_check'
    return 'completed'


def _handoff(core, s, actor, state, detail):
    status = 'shared' if detail['shares'] else 'not_sent'
    change_id = state.get('change_id')
    review_id = s.get('review_heads',{}).get(change_id,{}).get('submission_id')
    if not review_id:
        return {'status':status}
    if 'get_change_review' not in actor.get('allowed_commands', ['get_change_review']):
        return {'status':'unavailable'}
    review, team = core._review_access(s, actor, review_id)
    if review['state_id'] != state['id']:
        return {'status':status}
    try:
        core._review_current(s, review, team)
    except Fault:
        return {'status':'stale','submission_id':review_id}
    runtime = core._review_runtime(s, review)
    result = dict(status=runtime['status'], submission_id=review_id,
                  pending_roles=runtime['recovery']['missing_roles'])
    if runtime['status'] in ('failed','interrupted'):
        result['status'] = 'handoff_failed'
    if runtime['status']=='completed':
        result.update(_pick(runtime.get('output',{}),'verdict'))
    return result


def _wait(rows, handoff, gaps, assignee):
    for item in rows:
        if _broken(item):
            action, owner = 'recover_execution','runner_owner'
        elif item['decision']=='hold':
            action, owner = 'resolve_evidence','measurement_owner'
        elif item['decision']=='rerun':
            action, owner = 'run_check','runner_owner'
        elif item['status']=='fail':
            action, owner = 'resolve_failure',assignee
        else:
            continue
        yield {**_pick(item,'plan_path check_id'), 'action':action,'owner':owner}
    status = handoff['status']
    if status in {'pending','running'}:
        for role in handoff['pending_roles'] or ['review_coordinator']:
            yield {'owner':role,'action':'return_review'}
    elif status in {'stale','handoff_failed','unavailable'}:
        yield {'owner':assignee,'action':'recover_handoff'}
    elif handoff.get('verdict') == 'changes_requested':
        yield {'owner':assignee,'action':'address_review'}
    if gaps:
        yield {'owner':assignee,'action':'resolve_gaps'}


def _cursor(actor, fingerprint, positions):
    data = canonical([fingerprint, positions]).encode()
    tag = hmac.digest(bytes.fromhex(actor['token_hash']), b'gantry.brief.page.v1\0'+data, 'sha256')
    return base64.urlsafe_b64encode(tag+data).decode()


def _page(groups, actor, fingerprint, token):
    positions = [0] * len(GROUPS)
    if token:
        try:
            _, positions = json.loads(base64.b64decode(token,altchars=b'-_',validate=True)[32:])
            if not (isinstance(positions,list) and len(positions)==len(GROUPS)
                    and all(type(pos) is int and 0 <= pos <= len(groups[g]) for pos,g in zip(positions,GROUPS))
                    and hmac.compare_digest(token, _cursor(actor, fingerprint, positions))):
                raise ValueError
        except (TypeError, ValueError, RecursionError):
            raise Fault('stale_basis', 'Restart the brief after evidence or access changes') from None
    # Waits and missing prerequisites precede potentially bulky measurement detail.
    remaining = SECTION_LIMIT
    sections, more = {}, []
    for i, name in enumerate(GROUPS):
        section = sections[name] = []
        for row in groups[name][positions[i]:]:
            size = len(canonical(row).encode()) + 1
            if size > remaining or len(section) >= ROW_LIMIT:
                more.append(name)
                break
            section.append(row)
            positions[i] += 1
            remaining -= size
    next_page = _cursor(actor, fingerprint, positions) if more and any(sections.values()) else None
    return sections, more, next_page


def authority(s, actor, session):
    return digest([s['ledger_id'], actor, session['id'], session['zone'], session['actors'],
                   session['mode'], session['recipes'], session['write_scope']])


def build(core, s, actor, detail, session, assessment, purpose, page=None):
    state = detail['state']
    link = s.get('product_sessions',{}).get(session['id'],{})
    signal = s.get('product_signals',{}).get(link.get('signal_id'))
    selected = session.get('active_state')
    change = s.get('dev_changes',{}).get(state.get('change_id'),{})
    target = dict(project_id=link.get('project_id'), session_id=session['id'], state_id=state['id'],
                  snapshot=state['snapshot'], baseline_state_id=assessment['baseline_state_id'],
                  active_state=selected, change_head=change.get('head'))
    handoff = _handoff(core, s, actor, state, detail)
    gaps = list(assessment['gaps'])
    if change and change['head'] != state['id']: gaps.append('superseded_checkpoint')
    if link.get('signal_id') and (not signal or signal['revision_id']!=link.get('source_revision')):
        gaps.append('source_revision_changed')
    if (detail.get('tool_inputs') or {}).get('blocked'): gaps.append('refresh_tool_inputs')
    if handoff['status']=='unavailable': gaps.append('review_unavailable')
    rows = detail['measurement_plan']['items']
    if not rows: gaps.append('measurement_scope_unknown')
    if not detail['requirement_coverage']['configured']: gaps.append('requirements_unlinked')
    if not assessment['partial']:
        gaps.extend('unmet:'+r['requirement_id'] for r in assessment['requirements']['items'] if r['status']!='met')
    gaps = sorted(set(gaps))
    dep = detail['engineering'].get('dependency_impact',{})
    projected = [measurement(row,purpose) for row in rows]
    omissions = []
    groups = dict(
        measurements=projected,
        requirements=[_pick(r,'requirement_id revision_id current_revision status gaps description')
                      for r in detail['requirement_coverage']['items']],
        open_checks=[_pick(c,'id required status components reasons') for c in assessment['open_checks']],
        changes=assessment['changes'], dependencies=dep.get('reasons',[]),
        missing_dependencies=[_pick(row,'plan_path check_id missing_branches reasons')
                              for row in projected if row['decision']=='hold'],
        impacts=list(impacts(core._impact_index,authority(s,actor,session),detail,
                             assessment['changes'])) if not assessment['partial'] else [],
        wait_for=list(_wait(rows,handoff,gaps,change.get('assignee','design_owner'))),
        gaps=gaps, components=assessment['impact']['affected_components'])
    if assessment['partial']: omissions.append('assessment')
    if detail['measurement_plan']['partial']: omissions.append('measurement_history')
    if len(canonical(handoff).encode())>4096:
        handoff = {'status':'unavailable'}
        omissions.append('handoff')
    status = _pick(detail['status'],'work verification adoption sharing')
    # A single row larger than a page cannot be delivered by any cursor.
    omissions.extend(name for name, values in groups.items() if values and (
        ROW_LIMIT <= 0 or any(len(canonical(row).encode())+1 > SECTION_LIMIT for row in values)))
    partial = bool(omissions)
    result = dict(schema='engineering-brief-v1', target=target, purpose=purpose, counts={k:len(v) for k,v in groups.items()},
        partial=partial, omitted=omissions, status=status, handoff=handoff,
        measurement_outcome=outcome(rows,partial), formal_adoption=False,
        sources={'state':{'command':'get_development_state','state_id':state['id']},
                 'assessment':{'command':'get_design_assessment','state_id':state['id'],
                               'baseline_state_id':assessment['baseline_state_id']},
                 'evidence_command':'read_artifact_batch'},
        boundary='Measurements cover declared scope only. Resolve gaps separately. A handoff is not adoption.')
    # No ledger sequence in the basis. Unrelated writes cannot invalidate an unchanged decision.
    fingerprint = digest([result, groups, authority(s,actor,session), assessment['id'], detail['measurement_plan'],
                          detail['tool_inputs'], session.get('generation'), change.get('version'),
                          (signal or {}).get('revision_id')])
    sections, more, next_page = _page(groups,actor,fingerprint,page)
    result.update(sections, next_page=next_page, remaining_sections=more)
    result['engineering_basis'] = None if partial else dict(state_id=state['id'],purpose=purpose,
        baseline_state_id=assessment['baseline_state_id'], fingerprint=fingerprint)
    return result


def recheck(core, s, actor, args, state_id, con, purposes):
    basis = args.get('engineering_basis')
    if basis is None:
        return None
    require('get_engineering_context' in actor.get('allowed_commands', ['get_engineering_context']),
            'unauthorized','Brief access required')
    require(basis['purpose'] in purposes and basis['state_id']==state_id, 'stale_basis','Refresh the target brief')
    current = core.cmd_get_engineering_context(s,actor,_pick(basis,'purpose state_id baseline_state_id'),[],[],con)
    st = s['dev_states'][state_id]
    require(current['engineering_basis']==basis and not stale_refs(s,st['context'].get('requirement_refs',[]))
            and not core._tool_blocked(s,st), 'stale_basis','Refresh the current evidence before acting')
    return basis
