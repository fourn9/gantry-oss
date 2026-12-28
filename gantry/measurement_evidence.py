"""Immutable Runner observations and a bounded, read-only comparison with saved inputs."""
import hashlib
import stat
from .measurement_lineage import History

from .manifest_store import file_info
from .model import Fault, canonical, digest, require
from .physical_evidence import evaluate, measurement_check, scoped_measurement_plan, validate_measurement_recipe
from .requirement_traceability import stale_refs
from . import measurement_scope, feature_provenance

# Safety limits on the actual computation. Presentation has a separate budget.
MAX_STATES = 4096
MAX_ROWS = 2048
MAX_ROW_BYTES = 32768
MAX_VIEW_BYTES = 4 * 1024**2
MAX_VERIFICATION_BYTES = 4 * 1024 * 1024


def _saved_json(service, manifest, path, limit):
    info = manifest.get(path)
    require(info and info['size'] <= limit, 'measurement_file_unavailable', 'Missing or oversized saved file')
    raw = b''.join(service.store.verified_parts(info))
    data = feature_provenance.strict(raw)
    require(isinstance(data, dict), 'measurement_file_invalid', 'Expected a JSON object')
    return data


def _check(condition, code):
    require(condition, code, 'Runner measurement evidence did not match its frozen inputs')


def _unknown_binding(value):
    if isinstance(value, dict):
        return not value or any(_unknown_binding(v) for v in value.values())
    if isinstance(value, list):
        return not value or any(_unknown_binding(v) for v in value)
    return value is None or isinstance(value, str) and value.strip().casefold() in {
        '', 'unknown', 'unverified', 'unspecified', 'not captured', 'not recorded'}


def _observation(service, row, e, c, config, manifests, context, *, checkpoint=False):
    before, after, logs = manifests
    _check(row['plan_path'] in before and before[row['plan_path']]['hash'] == config['plan_sha256'],
           'plan_changed_or_missing')
    plan = _saved_json(service, before, row['plan_path'], 1024**2)
    check = measurement_check(plan, row['check_id'], row['plan_path'])
    if 'evidence_scope' in check:
        row['scope_required'] = True
    paths = check['inputs']
    report = check['report']
    _check(report in c['expected_outputs'] and report in c['completion']['required_files'], 'report_not_declared')
    refs = check.get('requirement_refs', [])
    _check(isinstance(refs, list) and all(ref in c.get('requirement_refs', []) for ref in refs),
           'requirement_binding_mismatch')
    row.update(report_path=report, inputs={p:before.get(p, {}).get('hash') for p in paths})
    _check(all(row['inputs'].values()), 'input_missing')
    _check(all(after.get(p, {}).get('hash') == h for p, h in {**row['inputs'],row['plan_path']:row['plan_sha256']}.items()),
           'inputs_changed_during_execution')
    cap = _saved_json(service, logs, 'measurement.json', 131072)
    _check(cap.get('execution_id') == e['id'] and all(cap.get(k) == row[k] for k in
        ('plan_path','plan_sha256','check_id')), 'measurement_receipt_mismatch')
    if 'check_plan_sha256' in cap:
        scoped = scoped_measurement_plan(plan, check)
        _check(scoped is not None and cap['check_plan_sha256'] == digest(scoped), 'measurement_scope_mismatch')
        row['check_plan_sha256'] = cap['check_plan_sha256']
    if not checkpoint and (e['status'] != 'completed' or not e['valid'] or e['exit_code'] != 0):
        # Only transport the recognized reason code from customer-local logs.
        # Messages may include absolute paths, source fragments or credentials.
        for problem in cap.get('problems', []):
            code = problem.partition(':')[0] if isinstance(problem,str) else None
            if code in {'operation_failed','runtime_changed','runtime_unavailable','input_changed',
                        'input_missing','plan_changed','measurement_unknown','scope_denied','acquisition_limit'}:
                row['capture_reasons'].append(code)
        _check(False, 'execution_not_valid_or_completed')
    if not checkpoint:
        _check(not e['reasons'], 'execution_evidence_incomplete')
        _check(all(p in after for p in c['completion']['required_files']), 'required_output_missing')
    terminal = _saved_json(service, logs, 'receipt.json', 65536)
    _check(cap.get('version') == 1 and cap.get('execution_id') == e['id'] and
           isinstance(cap.get('job_id'), str) and cap['job_id'] and cap['job_id'] == terminal.get('job_id')
           and terminal.get('phase') == 'finished' and terminal.get('reason') == 'completed' and
           type(terminal.get('exit_code')) is int and terminal['exit_code'] == 0,
           'terminal_receipt_mismatch')
    _check(cap.get('problems') == [] and cap.get('inputs') == row['inputs'] and
           cap.get('runtime_files') == config['runtime_files'] and
           all(cap.get(k) == row[k] for k in ('plan_path','plan_sha256','check_id','report_path')),
           'measurement_receipt_mismatch')
    report_hash = after.get(report, {}).get('hash')
    _check(report_hash and cap.get('report_sha256') == report_hash, 'report_hash_mismatch')
    raw_report = _saved_json(service, after, report, 1024**2)
    result = evaluate(check, raw_report, row['inputs'])
    _check(result['status'] in {'pass','fail'}, 'report_inputs_or_measurements_invalid')
    comparisons = [{'criterion':item['criterion'],'observation':{k:item['observation'][k] for k in ('value','unit')} if item['observation'] else None,
                    'status':item['status']} for item in result['comparisons']]
    if result['reasons']:
        row['capture_reasons'].append('missing_metrics')
    details = {k:check[k] for k in ('evaluator','environment','conditions')}
    _check(len(canonical([comparisons, details, result['limitations']]).encode()) <= MAX_ROW_BYTES // 2,
           'measurement_details_too_large')
    row.update(report_sha256=report_hash, status=result['status'], comparisons=comparisons,
               limitations=result['limitations'])
    row['bindings'].update(details)
    row['check_requirement_refs'] = refs
    if row.get('scope_required'):
        # Binding a completed measurement is distinct from attesting the
        # environment. Keep the negative result even if a trace is missing.
        try:
            proof, flags = measurement_scope.capture_scope(check, raw_report, before, after,
                lambda path: _saved_json(service, before, path, 16384))
            row['scope_evidence'] = proof
            row['capture_reasons'].extend(flags)
        except (Fault,ValueError,TypeError,KeyError,IndexError,OverflowError,RecursionError,OSError,AttributeError) as exc:
            row['capture_reasons'].append(exc.code if isinstance(exc,Fault) else 'scope_unavailable')
    if 'source_scope' in check:
        files = _EvidenceFiles(service.store)
        def read_source(path):
            info = before.get(path)
            _check(info and after.get(path,{}).get('hash')==info['hash'],'feature_source_missing_or_changed')
            return files.verified_bytes(info,1024**2)
        try:
            row['source_proof'] = feature_provenance.prove(check,before,context,read_source)
        except (Fault,ValueError,TypeError,KeyError,IndexError,OverflowError,RecursionError,OSError,AttributeError) as exc:
            # A completed observation with unresolved source provenance can
            # still carry a known violation. Keep it and block any positive use.
            row['capture_reasons'].append(exc.code if isinstance(exc,Fault) else 'feature_binding_invalid')
    if row.get('scope_evidence') and ('source_scope' not in check or row.get('source_proof')):
        row['unbound_geometry'] = feature_provenance.unbound(before,check)
    for key in details:
        if _unknown_binding(details[key]):
            row['capture_reasons'].append(key+'_unverified')


def recorded_measurement_recipe(con, session_id, recipe_hash):
    return con.execute("SELECT 1 FROM records WHERE collection='runner_measurements' "
        "AND session_id=? AND subject_id=? LIMIT 1", (session_id, recipe_hash)).fetchone() is not None


def record_measurement(service, s, actor, fx, con, e, c, session, pointer):
    # An omitted capture on a later run of the same measured recipe must shadow
    # earlier success. The stored recipe digest identifies its approved mapping.
    prior = recorded_measurement_recipe(con, e['session_id'], e['recipe_hash'])
    target = c.get('inspection_target')
    if not pointer and not prior and not target: return
    identity = dict.fromkeys(('plan_path','check_id','plan_sha256'))
    config = None
    evidence_error = None
    try:
        manifests = []
        for revision in (e['input_snapshot'],e['output_snapshot'],e.get('logs_snapshot')):
            source = service._dev_artifact(s, revision)
            _check(source['zone'] == session['zone'], 'measurement_artifact_outside_session_zone')
            service.zone_write(actor, source['zone'])
            manifests.append(source['data']['files'])
        recipe = _saved_json(service, manifests[2], 'recipe.json', 131072)
        _check(digest(recipe) == e['recipe_hash'], 'recipe_hash_mismatch')
        config = validate_measurement_recipe(recipe)
        identity = {k:config[k] for k in identity}
        _check(pointer == {k:identity[k] for k in ('plan_path','check_id')}, 'measurement_capture_missing_or_mismatched')
    except (Fault, ValueError, TypeError, KeyError, IndexError, OverflowError, RecursionError, OSError) as exc:
        evidence_error = exc.code if isinstance(exc,Fault) else 'measurement_file_invalid'
    if target and (not identity['check_id'] or any(target[k]!=identity[k] for k in identity)):
        identity = {k:target[k] for k in identity}
        evidence_error = 'measurement_capture_missing_or_mismatched'
    if not identity['check_id'] and not prior: return  # No authenticated mapping to a check.
    state = s['dev_states'][e['input_state']]
    row = {'id':'measurement_'+e['id'], 'state_id':state['id'],'source_state_id':state['id'],
           'source_snapshot':e['input_snapshot'],'session_id':e['session_id'],'subject_id':e['recipe_hash'],
           'execution_id':e['id'],'contract_id':c['id'],'recipe':e['recipe'],'recipe_hash':e['recipe_hash'],
           'output_snapshot':e['output_snapshot'],'logs_snapshot':e.get('logs_snapshot'),'created_seq':s['seq']+1,
           'context_hash':digest(state['context']), 'requirement_refs':c.get('requirement_refs',[]),
           'recorded_at':e['finished_at'], 'source_execution_status':e['status'], 'source_exit_code':e['exit_code'],
           'inputs':{},'report_path':None,'report_sha256':None,'status':'unknown','comparisons':[],
           'bindings':{'coverage':config['input_coverage'] if config else 'unknown',
                       'runtime_fingerprint':digest(config['runtime_files']) if config else None},
           'capture_reasons':[], **identity}
    if evidence_error: row['capture_reasons'].append(evidence_error)
    else:
        try:
            _check(state['session_id'] == e['session_id'] and state['snapshot'] == e['input_snapshot'],
                   'source_state_mismatch')
            _observation(service, row, e, c, config, manifests,state['context'])
            if e.get('observation_step'):
                step = s['dev_steps'][e['observation_step']]
                frozen = service._dev_artifact(s,step['snapshot'])
                service.zone_write(actor,frozen['zone'])
                raw = frozen['data']['files']
                _check(step['execution_id']==e['id'] and step['observation']['report_sha256']==row['report_sha256']
                       and all(raw[k]['hash']==manifests[2][k]['hash'] for k in
                               ('measurement.json','receipt.json','recipe.json')),
                       'observation_changed_before_delivery')
                row['observation_step'] = step['id']
                row['observation_snapshot'] = step['snapshot']
        except (Fault, ValueError, TypeError, KeyError, IndexError, OverflowError, RecursionError, OSError) as exc:
            row['capture_reasons'].append(exc.code if isinstance(exc,Fault) else 'measurement_file_invalid')
    if len(canonical(row).encode()) > MAX_ROW_BYTES:
        row.pop('scope_evidence', None)
        row.pop('source_proof', None)
        row.update(inputs={}, comparisons=[], status='unknown', limitations=[], bindings={'coverage':'unknown'},
                   requirement_refs=[], capture_reasons=['measurement_details_too_large'])
    service._dev_save(s, fx, 'runner_measurements', row)
    e['measurement_id'] = row['id']
    return row


def _artifact_access(service, actor, con, revision):
    # Metadata only. Loading the logical artifact would expand its entire
    # historical manifest to answer a zone/retraction check.
    if not revision: return False
    select = """SELECT COALESCE(json_extract(body,'$.value.id'),json_extract(body,'$.id')),
        COALESCE(json_extract(body,'$.value.zone'),json_extract(body,'$.zone')),
        COALESCE(json_extract(body,'$.value.retracted'),json_extract(body,'$.retracted'),0)
        FROM records WHERE collection=? AND id=?"""
    original = con.execute(select, ('revisions',revision)).fetchone()
    if not original: return False
    current = con.execute(select, ('entries',original[0])).fetchone()
    service.zone_write(actor, original[1])
    if current: service.zone_write(actor, current[1])
    return bool(current and not original[2] and not current[2])


def _lineage(service, s, actor, con, target):
    def authorize(st):
        for ref in st['context'].get('requirement_refs', []):
            service.zone_write(actor, s['revisions'][ref['revision_id']]['zone'])
            service.zone_write(actor, s['entries'][ref['requirement_id']]['zone'])
        _check(_artifact_access(service, actor, con, st['snapshot']), 'source_artifact_unavailable')

    history = History(target['id'])
    history.read(s['dev_states'], target['session_id'], authorize, MAX_STATES)
    return history


def _artifacts_available(service, actor, con, row):
    # Check all three access boundaries even if an earlier artifact is missing.
    available = [_artifact_access(service, actor, con, row[key])
                 for key in ('source_snapshot','output_snapshot','logs_snapshot','observation_snapshot') if key in row]
    return all(available)


class _EvidenceFiles:
    """Share availability checks and bounded receipt reads across a single state view."""

    def __init__(self, store):
        self.store = store
        self.verified_executions = set()
        self.sizes = {}
        self.chunks = {}
        self.json_cache = {}
        self.remaining = MAX_VERIFICATION_BYTES
        self.logical = 32 * 1024**2

    def check(self, info, verify=False):
        if not info: return 'source_files_unavailable_or_unchecked'
        if verify:
            self.logical -= info['size']
            if self.logical<0: return 'source_verification_byte_limit'
        whole = hashlib.sha256() if verify else None
        for part in self.store.file_parts(info):
            key, size = part['hash'], part['size']
            if key not in self.sizes:
                if len(self.sizes) >= 1024: return 'source_files_unavailable_or_unchecked'
                try:
                    meta = (self.store.blobs/key).lstat()
                    self.sizes[key] = meta.st_size if stat.S_ISREG(meta.st_mode) else None
                except OSError:
                    self.sizes[key] = None
            if self.sizes[key] != size: return 'source_files_unavailable_or_unchecked'
            if not verify: continue
            if key not in self.chunks:
                if size > self.remaining: return 'source_verification_byte_limit'
                self.remaining -= size
                try:
                    self.chunks[key] = self.store.read_blob(key, expected_size=size)
                except (Fault, OSError):
                    self.chunks[key] = None
            raw = self.chunks[key]
            if raw is None: return 'source_evidence_checksum_failed'
            whole.update(raw)
        if verify and whole.hexdigest() != info['hash']: return 'source_evidence_checksum_failed'
        return None

    def verified_bytes(self, info, limit):
        _check(info and info['size']<=limit,'measurement_file_unavailable')
        reason = self.check(info,verify=True)
        _check(reason is None,reason)
        return b''.join(self.chunks[p['hash']] for p in self.store.file_parts(info))

    def verified_json(self, info, limit):
        _check(info and info['size'] <= limit, 'measurement_file_unavailable')
        key = info['hash']
        if key not in self.json_cache:
            reason = self.check(info, verify=True)
            _check(reason is None, reason)
            raw = b''.join(self.chunks[part['hash']] for part in self.store.file_parts(info))
            data = feature_provenance.strict(raw)
            _check(isinstance(data, dict), 'measurement_file_invalid')
            self.json_cache[key] = data
        return self.json_cache[key]

    def check_row(self, con, row, target_manifest, *, lookup=None):
        # Positive use always needs intact inputs. A legacy declaration with
        # no physical scope must not turn a matching byte count into proof.
        source = row['source_snapshot']
        logs = row['logs_snapshot']
        files = [(source,row['plan_path']), (logs,'recipe.json'),
                 (row['output_snapshot'],row['report_path']), (logs,'measurement.json'), (logs,'receipt.json')]
        if row.get('observation_snapshot'):
            files.append((row['observation_snapshot'],'observation.bin'))
        for proof in row.get('source_proof',{}).get('features',[]):
            files.append((source,proof['source']))
        files.extend((source,path) for path in row['inputs'])
        if row.get('scope_evidence'):
            declaration = row['scope_evidence']['declared']
            paths = {p for branch in declaration['branches'].values() for p in branch}
            paths.add(declaration['subject_path'])
            files.extend((source,path) for path in sorted(paths))
        for revision, path in dict.fromkeys(files):
            info = lookup(revision, path) if lookup else file_info(con,revision,path)
            reason = self.check(info, verify=True)
            if reason: return reason
        for path in [row['plan_path'],*row['inputs']]:
            reason = self.check(target_manifest.get(path),verify=True)
            if reason: return reason
        self.verified_executions.add(row['execution_id'])
        return None


def _target_plan(files, info, plan_path, required):
    plan = files.verified_json(info, 1024**2)
    checks = plan.get('checks')
    if plan.get('runner_plan_scope') == 'check':
        _check(isinstance(checks, list) and 1 <= len(checks) <= 100, 'measurement_plan_invalid')
        required.update((plan_path, check['id']) for check in checks if isinstance(check, dict)
                        and check.get('required') is True and isinstance(check.get('id'), str)
                        and 0 < len(check['id']) <= 160)
    return plan


def _compare_scoped_plan(item, row, plan, target_info, session, files, con):
    """Compare the current projection and prove an equivalent recipe was authorized."""
    plan_path = row['plan_path']
    try:
        target_check = measurement_check(plan, row['check_id'], plan_path)
        target_scope = scoped_measurement_plan(plan, target_check)
        _check(target_scope is not None, 'target_plan_scope_unbound')
        target_scope_hash = digest(target_scope)
        item['target_check_plan_sha256'] = target_scope_hash
        if target_scope_hash != row['check_plan_sha256']:
            old_conditions = row['bindings'].get('conditions')
            if digest(target_check.get('conditions')) != digest(old_conditions):
                item['reasons'].append('conditions_changed')
                if len(canonical(target_check.get('conditions')).encode()) <= MAX_ROW_BYTES // 2:
                    item['target_conditions'] = target_check.get('conditions')
            item['reasons'].append('check_definition_changed')

        source_info = file_info(con, row['source_snapshot'], plan_path)
        source_plan = files.verified_json(source_info, 1024**2)
        source_check = measurement_check(source_plan, row['check_id'], plan_path)
        _check(source_info['hash'] == row['plan_sha256'] and
               digest(scoped_measurement_plan(source_plan, source_check)) == row['check_plan_sha256'],
               'measurement_scope_mismatch')
        original = files.verified_json(file_info(con, row['logs_snapshot'], 'recipe.json'), 131072)
        _check(digest(original) == row['recipe_hash'], 'recipe_hash_mismatch')
        config = validate_measurement_recipe(original)
        _check(config['plan_sha256'] == row['plan_sha256'] and config['check_id'] == row['check_id']
               and config['plan_path'] == plan_path, 'measurement_receipt_mismatch')
        target_recipe_hash = digest({**original, 'measurement': {**config, 'plan_sha256': target_info['hash']}})
        matches = sorted(name for name, value in session['recipes'].items() if value == target_recipe_hash)
        item.update(target_recipe_hash=target_recipe_hash, target_recipe=matches[0] if matches else None)
        _check(matches, 'equivalent_target_recipe_unapproved')
        item['reasons'] = [reason for reason in item['reasons']
                           if reason not in ('plan_changed_or_missing', 'approved_recipe_changed')]
        if target_scope_hash != row['check_plan_sha256']:
            feature_provenance.thresholds(item,row,scoped_measurement_plan(source_plan,source_check),target_scope)
    except (Fault, ValueError, TypeError, KeyError, OverflowError, RecursionError, OSError) as exc:
        item['reasons'].append(exc.code if isinstance(exc, Fault) else 'measurement_file_invalid')


def _compare(s, target, manifest, session, row, available, context_hash):
    reasons = list(row['capture_reasons'])
    changes = []
    if row['bindings']['coverage'] != 'declared_complete': reasons.append('input_coverage_partial')
    for path, before in {**row['inputs'], row['plan_path']:row['plan_sha256']}.items():
        after = manifest.get(path, {}).get('hash')
        if before == after and before is not None: continue
        changes.append({'path':path,'before':before,'after':after})
        reasons.append('plan_changed_or_missing' if path == row['plan_path'] else 'input_missing' if after is None else 'input_changed')
    if row['context_hash'] != context_hash: reasons.append('state_context_changed')
    if session['recipes'].get(row['recipe']) != row['recipe_hash']: reasons.append('approved_recipe_changed')
    refs = row['requirement_refs']
    pinned = target['context'].get('requirement_refs', [])
    linked = [ref for ref in pinned if row['check_id'] in
              s['revisions'][ref['revision_id']]['data'].get('verification_checks',[])]
    relevant = {r['requirement_id']:r for r in [*linked,*refs]}
    stale = set(stale_refs(s, relevant.values()))
    requirement_changes = [
        {'requirement_id':rid,'before':ref['revision_id'],
         'after':s['entries'].get(rid,{}).get('revision_id')}
        for rid,ref in relevant.items() if rid in stale or ref not in pinned]
    if requirement_changes: reasons.append('requirement_revision_changed')
    contract = s['dev_contracts'][row['contract_id']]
    submission = contract.get('submission', {})
    if not submission.get('valid') or submission.get('execution_id') != row['execution_id']:
        reasons.append('submission_invalidated')
    if not available:
        reasons.append('source_artifact_unavailable')
    public = {k:v for k,v in row.items() if k not in {
        'state_id','subject_id','session_id','context_hash','created_seq','capture_reasons','unbound_geometry'}}
    return {**public,'reasons':list(dict.fromkeys(reasons)), 'changes':changes,
            'source_context_sha256':row['context_hash'], 'target_context_sha256':context_hash,
            'target_recipe_hash':session['recipes'].get(row['recipe']), 'requirement_changes':requirement_changes}


def measurement_plan(service, s, actor, con, state, manifest, engineering, *, evidence_files=None):
    result = {'target_state_id':state['id'], 'target_snapshot':state['snapshot'], 'items':[], 'partial':False}
    try:
        session = service._dev_session(s, actor, state['session_id'])
        target_available = _artifact_access(service,actor,con,state['snapshot'])
    except Fault:
        return {**result, 'partial':True, 'required':[]}
    rows = []
    if con.execute('SELECT 1 FROM records WHERE collection=? AND session_id=? LIMIT 1',
                   ('runner_measurements',session['id'])).fetchone():
        history = _lineage(service, s, actor, con, state)
        rows = history.records(con, MAX_ROWS)
        result['partial'] = history.partial
    # A later terminal submission with missing logs can invalidate an earlier
    # capture. Its recipe digest is sufficient: never borrow names from another
    # session, sibling, or unreadable artifact to describe that submission.
    known = {}
    candidates = []
    for (rid,) in rows:
        row = s['runner_measurements'][rid]
        try:
            available = _artifacts_available(service, actor, con, row)
        except Fault:
            # A newer inaccessible submission must suppress older evidence of
            # this recipe, without returning its identifiers to this reader.
            candidates.append((row, None))
            continue
        candidates.append((row, available))
        if row['check_id']:
            known[row['recipe_hash']] = {k:row[k] for k in ('plan_path','check_id','plan_sha256')}
    grouped = {}
    from . import inspection
    adverse = {}
    for row, available in candidates:
        identity = known.get(row['recipe_hash'])
        # A hidden row's own trusted identity may be used to suppress an old
        # matching check internally. Its name is never disclosed by this path.
        if not row['check_id']:
            if not identity:
                if available is None: result['partial'] = True
                continue
            row = {**row, **identity}
        versions = grouped.setdefault((row['plan_path'],row['check_id']), {})
        if row['state_id'] in versions:
            if available is None:
                result['partial'] = True
            else:
                reason = inspection.prior_reason(s,row)
                if reason:
                    key = (row['state_id'],row['plan_path'],row['check_id'],row['plan_sha256'])
                    adverse.setdefault(key,set()).add(reason)
        versions.setdefault(row['state_id'], (row, available))  # newest completion on that state
    seen = set()
    try:
        inventory = inspection.inventory(service,state,manifest)
        required_in_plans = {key for key, check in inventory.items() if check.get('required',True)}
    except inspection.INVALID:
        result['partial'] = True
        required_in_plans = set()
    target_plans = {}
    target_plan_errors = {}
    budget = 0
    context_hash = digest(state['context'])
    evidence_files = evidence_files or _EvidenceFiles(service.store)
    for versions in grouped.values():
        newest_states = history.frontier(versions)
        if history.partial:
            result['partial'] = True
        if not newest_states:
            continue
        latest = [versions[sid] for sid in newest_states]
        if any(available is None for _,available in latest):
            result['partial'] = True
            continue
        row, available = max(latest, key=lambda pair:pair[0]['created_seq'])
        item = _compare(s, state, manifest, session, row, available, context_hash)
        plan_path = row['plan_path']
        target_info = manifest.get(plan_path)
        if target_available and target_info:
            if plan_path not in target_plans and plan_path not in target_plan_errors:
                try:
                    target_plans[plan_path] = _target_plan(evidence_files, target_info, plan_path, required_in_plans)
                except (Fault, ValueError, TypeError, KeyError, OverflowError, RecursionError, OSError) as exc:
                    target_plan_errors[plan_path] = exc.code if isinstance(exc, Fault) else 'measurement_file_invalid'
            if plan_path in target_plan_errors:
                item['reasons'].append(target_plan_errors[plan_path])
            elif available and row.get('check_plan_sha256') and not row['capture_reasons']:
                item['target_plan_sha256'] = target_info['hash']
                if target_info['hash'] == row['plan_sha256']:
                    item['target_check_plan_sha256'] = row['check_plan_sha256']
                else:
                    _compare_scoped_plan(item, row, target_plans[plan_path], target_info, session, evidence_files, con)
        if not target_available:
            item['reasons'].append('target_artifact_unavailable')
        seen.add((row['plan_path'], row['check_id']))
        prior = adverse.get((row['state_id'],row['plan_path'],row['check_id'],row['plan_sha256']),set())
        item['reasons'].extend(sorted(reason for reason in prior
                                      if row['status']!='fail' or reason!='prior_failure'))
        decision = s.get('dev_executions',{}).get(row['execution_id'],{}).get('inspection',{})
        if decision and row['state_id']==state['id'] and available:
            item['inspection'] = decision
        if decision.get('verdict')=='unknown' or 'conflicting_verdict' in decision.get('reasons',[]):
            item['reasons'].extend(decision['reasons'])
        if len(newest_states) > 1: item['reasons'].append('conflicting_ancestor_measurements')
        if result['partial'] and row['state_id'] != state['id']:
            item['reasons'].append('measurement_history_partial')
        if row.get('scope_required') and available and plan_path in target_plans:
            try:
                check = measurement_check(target_plans[plan_path], row['check_id'], plan_path)
                evaluate(check, None, manifest)
                if any(_unknown_binding(check[key]) for key in ('conditions','environment','evaluator')):
                    item['reasons'].append('target_conditions_unverified')
                measurement_scope.compare_scope(item, check, manifest, evidence_files)
                feature_provenance.compare(item,row,check,manifest,state['context'],evidence_files)
                geometry = row.get('unbound_geometry')
                if geometry is None:
                    source_files = service._manifest(s,row['source_snapshot'])
                    geometry = feature_provenance.unbound(source_files,check)
                if geometry != feature_provenance.unbound(manifest,check):
                    item['reasons'].append('unbound_geometry_changed')
                if item.get('reassessment'):
                    item['reasons'] = [x for x in item['reasons'] if x!='criterion_changed']
                proof = row.get('scope_evidence')
                if proof and row['state_id']!=state['id']:
                    for mid in history.intermediates(row['state_id']):
                        ref = file_info(con,s['dev_states'][mid]['snapshot'],proof['declared']['subject_path'])
                        if not ref or ref['hash']!=proof['subject_sha256']:
                            item['reasons'].append('intervening_assembly_change')
                            break
                    if history.partial:
                        result['partial'] = True
            except inspection.INVALID as exc:
                item['reasons'].append(exc.code if isinstance(exc, Fault) else 'scope_unavailable')
        if not item['reasons'] or (available and row.get('scope_evidence')):
            reason = evidence_files.check_row(con,row,manifest)
            if reason: item['reasons'].append(reason)
        item['reasons'] = list(dict.fromkeys(item['reasons']))
        if 'reassessment' in item and (item['reasons'] or result['partial']):
            del item['reassessment']
            item.update(status=row['status'],comparisons=row['comparisons'])
            item['reasons'].append('criterion_changed')
        reusable = not item['reasons']
        item.update(applicability='reusable' if reusable else 'rerun',
            action='Use this observation for the recorded criterion.' if reusable else 'Run this check on the selected saved inputs.')
        measurement_scope.finalize(item, result['partial'])
        size = len(canonical(item).encode())
        if budget+size > MAX_VIEW_BYTES:
            result['partial'] = True
            break
        budget += size
        result['items'].append(item)

    if target_plan_errors:
        result['partial'] = True
    declared = [c['id'] for c in engineering['checks'] if c['required']]
    for ref in state['context'].get('requirement_refs', []):
        declared.extend(s['revisions'][ref['revision_id']]['data'].get('verification_checks', []))
    result['required'] = [dict(plan_path=path,check_id=cid) for path,cid in sorted(required_in_plans)]
    result['required'].extend(dict(plan_path=None,check_id=cid) for cid in sorted(set(declared))
                              if not any(name==cid for _,name in required_in_plans))
    scoped_missing = sorted((path,cid) for path,cid in required_in_plans - seen
                            if cid in declared or path in target_plans or path in state['context'].get('measurement_plans', []))
    identified = {check_id for _, check_id in seen | required_in_plans}
    missing = scoped_missing + [(None, cid) for cid in dict.fromkeys(declared) if cid not in identified]
    for plan_path, check_id in missing:
        item = {'check_id':check_id,'applicability':'rerun','reasons':['no_runner_measurement'],
                'changes':[], 'source_state_id':None,'source_snapshot':None,'execution_id':None,
                'status':'unknown','comparisons':[], 'inputs':{}, 'action':'Run this check on the selected saved inputs.'}
        if plan_path: item['plan_path'] = plan_path
        measurement_scope.finalize(item, result['partial'])
        budget += len(canonical(item).encode())
        if len(result['items']) >= MAX_ROWS or budget > MAX_VIEW_BYTES:
            result['partial'] = True
            break
        result['items'].append(item)
    # The last row may be the first to exhaust the budget or reveal a hidden source.
    if result['partial']:
        for item in result['items']:
            measurement_scope.finalize(item, True)
    return result
