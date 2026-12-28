"""One check decision across Runner completion, evaluation and dependency gates.

The recorded label stays available for audit. Only an exact, successful execution
can support a positive conclusion. A negative observation survives a missing label.
"""
from .model import Fault, require
from .requirement_traceability import stale_refs

INVALID = (Fault, ValueError, TypeError, KeyError, IndexError, OverflowError, RecursionError, OSError, AttributeError)


def plans(context, manifest):
    """Explicit inventory, plus the conventional physical-plan filename for legacy states."""
    paths = context.get('measurement_plans', [])
    if 'plan.json' in manifest and 'plan.json' not in paths:
        return [*paths, 'plan.json']
    return paths


def inventory(service, state, manifest, extra=()):
    from .measurement_evidence import _saved_json
    explicit = set(state['context'].get('measurement_plans', ())) | set(extra)
    found = {}
    remaining = 4 * 1024**2
    for path in dict.fromkeys([*plans(state['context'], manifest), *extra]):
        plan = _saved_json(service, manifest, path, min(remaining, 1024**2))
        remaining -= manifest[path]['size']
        # A conventional filename alone is not a claim of measurement coverage.
        if path not in explicit and 'runner_plan_scope' not in plan and not {'checks','components'} <= plan.keys():
            continue
        checks = plan['checks']
        require(isinstance(checks, list) and 0 < len(checks) <= 100, 'invalid_input', 'Invalid inspection plan')
        for check in checks:
            key = (path, check['id'])
            require(isinstance(check['id'], str) and 0 < len(check['id']) <= 160
                    and key not in found and type(check.get('required', True)) is bool
                    and isinstance(check.get('report'), str),
                    'invalid_input', 'Each inspection needs a unique check and output')
            found[key] = check
    return found


def pin(service, s, state, c):
    output = c['completion'].get('verdict_file')
    ref = c['completion'].get('measurement')
    if not output and not ref:
        return
    manifest = service._manifest(s, state['snapshot'])
    try:
        checks = inventory(service, state, manifest, [ref['plan_path']] if ref else [])
    except INVALID:
        raise Fault('measurement_plan_invalid', 'Check the declared plan and its immutable source') from None
    if ref:
        matches = [(ref['plan_path'],ref['check_id'])]
    else:
        matches = [key for key,check in checks.items() if check['report']==output]
    require(matches or not any(ch.get('required',True) for ch in checks.values()),
            'invalid_input','Declare a plan check for this report before requesting inspection')
    if matches:
        require(len(matches)==1, 'invalid_input', 'Ambiguous report. Name the measurement plan and check')
        path, cid = matches[0]
        check = checks.get((path,cid))
        require(check and check['report'] in c['completion']['required_files']
                and (not output or output==check['report'])
                and all(r in c['requirement_refs'] for r in check.get('requirement_refs', [])),
                'invalid_input','Bind the exact output, plan and requirements')
        c['inspection_target'] = dict(plan_path=path, check_id=cid, plan_sha256=manifest[path]['hash'],
                                      report_path=check['report'])


def decide(c, e, row, label, complete):
    target = c.get('inspection_target')
    expects_label = bool(c['completion'].get('verdict_file'))
    reasons = []
    numeric = 'unknown'
    if target or row or e.get('measurement_requested'):
        if not row or (target and any(row.get(k)!=v for k,v in target.items())):
            reasons.append('measurement_missing_or_mismatched')
        elif expects_label and c['completion']['verdict_file'] != row.get('report_path'):
            reasons.append('report_scope_mismatch')
        else:
            numeric = row['status']
            if row['capture_reasons'] or row['bindings']['coverage'] != 'declared_complete' or numeric=='unknown':
                reasons.append('measurement_incomplete')
    if expects_label and label=='unknown':
        reasons.append('label_missing')
    if expects_label and numeric!='unknown' and label!='unknown' and label!=numeric:
        reasons.append('conflicting_verdict')
    if not complete or not e['valid'] or e['status']!='completed' or e['exit_code']!=0:
        reasons.append('execution_incomplete')
    verdict = ('fail' if 'fail' in (numeric,label) else
               'unknown' if reasons or not (expects_label or target or row) else 'pass')
    return dict(declared=label, measured=numeric, verdict=verdict, reasons=reasons)


def supports(service, s, e, c, *, files=None):
    """Bind to the actual submitted attempt, including pre-upgrade evaluations."""
    submission = c.get('submission', {})
    if not (e.get('valid') and submission.get('valid') and submission.get('execution_id')==e.get('id')
            and submission.get('snapshot')==e.get('output_snapshot')
            and e.get('status')=='completed' and e.get('exit_code')==0 and not e.get('reasons')
            and not stale_refs(s,c.get('requirement_refs', []))):
        return False
    if not (c.get('inspection_target') or e.get('measurement_id') or c['completion'].get('verdict_file')):
        return True
    row = s.get('runner_measurements',{}).get(e.get('measurement_id'))
    if e.get('measurement_id') and (not row or row.get('execution_id')!=e.get('id')):
        return False
    try:
        if (c.get('input_state') and c['completion'].get('verdict_file') and
                not c.get('inspection_target')):
            # Older contracts could be evaluated from a label alone, even
            # when a saved physical check already required a measurement.
            c = dict(c)
            pin(service,s,s['dev_states'][c['input_state']],c)
        from .measurement_evidence import _EvidenceFiles
        files = files or _EvidenceFiles(service.store)
        # A newer observation for this check cannot validate another attempt.
        if not row or e['id'] not in files.verified_executions:
            manifests = {}
            def lookup(rev,path):
                if rev not in manifests:
                    manifests[rev] = service._dev_artifact(s,rev)['data']['files']
                return manifests[rev].get(path)
            if row:
                source = service._dev_artifact(s,row['source_snapshot'])['data']['files']
                if files.check_row(None,row,source,lookup=lookup):
                    return False
            elif c['completion'].get('verdict_file') and files.check(
                    lookup(e['output_snapshot'],c['completion']['verdict_file']),verify=True):
                return False
    except INVALID:
        return False
    label = e.get('inspection',{}).get('declared',e['engineering_verdict'])
    return decide(c,e,row,label,True)['verdict']=='pass'


def correction(service, s, actor, state, c, e, a, fx, new):
    """A replacement is a separate event, never a destructive edit to an old evaluation."""
    require('corrects' in a and a.get('correction_reason','').strip(), 'invalid_input',
            'Provide an evaluation and correction reason')
    session = service._dev_session(s,actor,state['session_id'])
    service._dev_human(actor,session)
    old = service._dev_get(s,'dev_evaluations',a['corrects'])
    before = service._dev_get(s,'dev_executions',old['execution_id'])
    prior = s.get('runner_measurements',{}).get(before.get('measurement_id'),{})
    report = s.get('runner_measurements',{}).get(e.get('measurement_id'),{})
    require(old['state_id']==state['id'] and old['scope']==a['scope']
            and before['contract_id']==c['id'] and before['id']!=e['id']
            and before['id'] in c['attempts'] and c['attempts'][-1]==e['id']
            and old['verdict']=='unknown' and before.get('engineering_verdict')=='unknown'
            and prior.get('status')!='fail' and e['engineering_verdict']=='pass'
            and supports(service,s,e,c) and not service._external_blocks(s,c)
            and session['generation']==e['generation'] and session['recipes'].get(e['recipe'])==e['recipe_hash']
            and e['policy_version']==session['version'] and not c.get('invalidated')
            and all(before.get(k)==e.get(k) for k in ('input_state','input_snapshot','recipe_hash','generation'))
            and accessible(service,s,actor,before) and accessible(service,s,actor,e)
            and ((not c.get('inspection_target') and not prior and not report) or (
                prior.get('comparisons') and not prior.get('capture_reasons') and all(
                prior.get(k)==report.get(k) for k in ('inputs','plan_sha256','check_id','bindings','scope_evidence','comparisons'))))
            and not any(x.get('corrects')==old['id'] for x in s['dev_evaluations'].values()),
            'evidence_invalid','Only an authorized matching retry may resolve an unknown report')
    c.setdefault('corrections',{})[old['id']] = new['id']
    c.setdefault('resolved_attempts',{})[before['id']] = new['id']
    c['version'] += 1
    if not conflicts(s,c,e):
        c['submission']['condition_met'] = True
        c['submission']['blockers'] = []
        c['status'] = 'done'
    service._dev_save(s,fx,'dev_contracts',c)


def evaluations(service, s, actor, state, plan, files):
    items = []
    checks = set()
    withheld = False
    from .indexed import records_for
    for old in records_for(s.get('dev_evaluations',{}),'session_id',state['session_id']):
        if old['session_id']!=state['session_id']:
            continue
        e = s.get('dev_executions',{}).get(old['execution_id'],{})
        c = s.get('dev_contracts',{}).get(e.get('contract_id'),{})
        if not accessible(service,s,actor,e):
            withheld |= old['state_id']==state['id']
            continue
        item = dict(old, applicable=False)
        items.append(item)
        if old['state_id']!=state['id']:
            continue
        row = s.get('runner_measurements',{}).get(e.get('measurement_id'),{})
        if row.get('status')=='fail':
            item['verdict']='fail'
        if old['id'] in c.get('corrections',{}):
            item['corrected_by']=c['corrections'][old['id']]
            continue
        if item['verdict']=='pass' and (not supports(service,s,e,c,files=files) or conflicts(s,c,e)):
            item['verdict']='unknown'
        if not e.get('valid') or not c.get('submission',{}).get('valid'):
            withheld = True
            continue
        item['applicable'] = True
        if row and item['verdict']=='pass':
            checks.add((row['plan_path'],row['check_id']))
    active = [item for item in items if item['applicable']]
    if not active:
        return items, active, 'unverified'
    if any(item['verdict']=='fail' for item in active):
        return items, active, 'fail'
    if withheld or plan['partial'] or any(item['verdict']!='pass' for item in active):
        return items, active, 'unknown'
    for need in plan.get('required',()):
        if (need.get('plan_path'),need['check_id']) not in checks:
            return items,active,'unknown'
    for row in plan['items']:
        if (row.get('plan_path'), row['check_id']) in checks and (
                row['status']!='pass' or row['reasons'] or row['source_state_id']!=state['id']):
            return items,active,'unknown'
    return items,active,'pass'


def prior_reason(s,row,pending=None):
    source = (pending if pending and row['contract_id']==pending['id']
              else s['dev_contracts'][row['contract_id']])
    previous = s['dev_executions'][row['execution_id']]
    if row['status']=='fail' or previous['engineering_verdict']=='fail':
        return 'prior_failure'
    if (row['status']=='unknown' or row['capture_reasons'] or (
            source['completion'].get('verdict_file') and previous['engineering_verdict']=='unknown')):
        if row['execution_id'] not in source.get('resolved_attempts',{}):
            return 'uncorrected_observation'


def conflicts(s, c, execution):
    """An unresolved attempt still counts even if the next request has a new ID."""
    from .indexed import records_for
    target = c.get('inspection_target') or s.get('runner_measurements',{}).get(execution.get('measurement_id'))
    if not target:
        return []
    for row in records_for(s.get('runner_measurements',{}),'state_id',c['input_state']):
        if row['execution_id']==execution['id'] or any(
                row.get(key)!=target[key] for key in ('plan_path','plan_sha256','check_id')):
            continue
        reason = prior_reason(s,row,c)
        if reason:
            return [reason]
    return []


def accessible(service,s,actor,e):
    try:
        refs = [e[key] for key in ('input_snapshot','output_snapshot','logs_snapshot') if e.get(key)]
        if e.get('observation_step'):
            refs.append(s['dev_steps'][e['observation_step']]['snapshot'])
        for ref in refs:
            source = service._dev_artifact(s,ref)
            service.zone_write(actor,source['zone'])
            entry = s['entries'][source['id']]
            service.zone_write(actor,entry['zone'])
        return True
    except (Fault,KeyError):
        return False
