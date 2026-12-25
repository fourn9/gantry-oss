"""Bind experience to the inputs actually used, separately from Bot-authored prose."""
import json

from .model import Fault, digest, require


def corrections(core, s, actor, task, mid, con):
    result = []
    withheld = False
    for source, relation in con.execute(
            'SELECT source,relation FROM crew_corrections WHERE target=? ORDER BY source,relation', (mid,)):
        try:
            core._learning_source(s, actor, task, source)
        except Fault:
            # No private correction ID, author, text or count may be disclosed.
            # A correction already shared into this organization cannot become
            # a clean bill of health when its underlying source is withdrawn.
            _, org = core._persistent_identity(s,task['bot_id'])
            if digest([org['id'],source]) in s.get('organization_memories',{}):
                withheld = True
            continue
        result.append({'kind': relation, 'memory_id': source})
    if withheld:
        result.append({'kind':'recheck_required','memory_id':''})
    return result


def captured_inputs(core, s, task, state_id, through, con, explicit=()):
    """Bounded attempt receipts and actual changes. Never infer relevance from file order."""
    current = core._manifest(s, s['dev_states'][state_id]['snapshot'])
    original = core._manifest(s, s['dev_states'][task['state_id']]['snapshot'])
    changed = {p for p in original.keys() | current.keys()
               if current.get(p, {}).get('hash') != original.get(p, {}).get('hash')}
    observed = set()
    checks = {}
    actions = con.execute("SELECT id FROM records WHERE collection='bot_actions' AND subject_id=? "
        "AND created_seq<=? AND COALESCE(json_extract(body,'$.value.attempt'),json_extract(body,'$.attempt'))=? "
        "ORDER BY created_seq DESC, id DESC LIMIT 201", (task['id'], through, task['attempt'])).fetchall()
    for row in actions[:200]:
        action = s['bot_actions'][row[0]]
        details = action.get('details') or {}
        if not isinstance(details, dict):
            continue
        result = details.get('result')
        if not isinstance(result, dict) or result.get('error'):
            continue
        if action['kind'] == 'observe' and isinstance(result.get('items'), list):
            for item in result['items']:
                if not isinstance(item,dict) or not isinstance(item.get('result'),dict) or item['result'].get('error'):
                    continue
                request = item.get('request')
                if not isinstance(request,dict) or request.get('action') not in ('read','inspect_json'):
                    continue
                args = request.get('arguments')
                if isinstance(args,dict) and isinstance(args.get('path'),str) and args['path'] in current:
                    observed.add(args['path'])
        if action['kind'] == 'apply_observation' and isinstance(result.get('source'),dict):
            source = result['source']
            if isinstance(source.get('path'),str):
                observed.add(source['path'])
                recorded = source.get('sha256')
                checks.setdefault(source['path'],set()).add(recorded if isinstance(recorded,str) else None)
        if action['kind'] in ('read', 'inspect_json', 'edit', 'replace', 'plan_verification', 'extract_evidence','apply_observation'):
            try:
                args = json.loads(details.get('arguments', '{}'))
            except (TypeError, ValueError):
                continue
            if not isinstance(args, dict):
                continue
            for key in ('path', 'plan_path'):
                if isinstance(args.get(key), str) and args[key] in current:
                    observed.add(args[key])
        if action['kind'] in ('plan_verification','tool_evidence'):
            publication = result if action['kind']=='plan_verification' else result.get('evidence_publication')
            if not isinstance(publication,dict) or not isinstance(publication.get('checks'),list):
                continue
            for check in publication['checks']:
                inputs = check.get('input_hashes',check.get('inputs')) if isinstance(check, dict) else None
                if isinstance(inputs, dict):
                    for path, recorded in inputs.items():
                        checks.setdefault(path, set()).add(recorded if isinstance(recorded, str) else None)
    # These are persisted file references; action arguments alone are not proof of execution.
    ordered = list(dict.fromkeys([*explicit, *task['dependencies'], *sorted(checks), *sorted(observed), *sorted(changed)]))
    missing = [p for p in ordered if p not in current]
    paths = [p for p in ordered if p in current][:100]
    inconsistent = any(hashes != {current.get(p, {}).get('hash')} for p, hashes in checks.items())
    return {'paths': paths, 'capture_incomplete': bool(missing or len(ordered) > 100 or len(actions) > 200 or inconsistent),
            'capture_counts': dict(changed=len(changed), observed=len(observed), verification=len(checks),
                                   missing=len(missing), inconsistent_checks=inconsistent)}


def _same_procedure_runtime(s, task, memory):
    """Bot IDs can label otherwise identical runtimes. No other aliases are inferred."""
    source = memory.get('bot_id')
    target = task['bot_id']
    if (not source or target == source or memory.get('source') != 'experience_reflection'
            or (memory.get('lesson') or {}).get('kind') != 'procedure'):
        return False
    env = s['bot_runtimes'][target]['environment']
    definition = env.get('definition', '')
    if (env['name'] != target or len(definition) != 64
            or any(c not in '0123456789abcdef' for c in definition)):
        return False
    # Compare with the immutable historical declaration. The live source
    # runtime might have changed since that report. Lease checks still use
    # the complete, unmodified environment including its name.
    return digest({**env, 'name':source}) == memory['environment_hash']


def conditions(core, s, actor, task, memory, con, manifest, basis, environment, source_cache):
    """The same tests are used to plan and to recheck an accepted plan before acting."""
    from .bot_experience_checks import recalled
    lesson = memory.get('lesson') or {}
    flags = []
    if lesson.get('unresolved_paths'):
        flags.append('unresolved_path_references')
    if memory.get('capture_incomplete'):
        flags.append('incomplete_input_capture')
    inputs = memory.get('input_hashes', {})
    if any(manifest.get(p, {}).get('hash') != h for p, h in inputs.items()):
        flags.append('input_changed')
    # Even an older lesson may have omitted the file the current task explicitly depends on.
    if lesson.get('kind') in {'procedure', 'failure'}:
        missing = set(task['dependencies']) - inputs.keys()
        if missing:
            ident = memory['state_id']
            if ident not in source_cache:
                source_cache[ident] = core._manifest(s, s['dev_states'][ident]['snapshot'])
            original = source_cache[ident]
            if any(p not in original or p not in manifest or
                   original[p]['hash'] != manifest[p]['hash'] for p in missing):
                flags.append('dependency_changed_or_missing')
        if not inputs and not task['dependencies']:
            flags.append('inputs_not_captured')
    refs = memory.get('requirement_refs')
    if refs is None:
        flags.append('requirements_not_captured')
    elif refs != task.get('requirement_refs', []):
        flags.append('requirements_changed')
    if not memory.get('context_basis'):
        flags.append('context_not_captured')
    elif memory['context_basis'] != basis:
        flags.append('context_changed')
    if not memory.get('environment_hash'):
        flags.append('environment_not_captured')
    elif memory['environment_hash'] != environment and not _same_procedure_runtime(s, task, memory):
        flags.append('environment_changed')
    updates = corrections(core, s, actor, task, memory['id'], con)
    if updates:
        flags.append('replacement_or_contradiction')
    peers = recalled(core, s, actor, task, memory, con)
    supported = [c for c in peers if c['same_basis'] and c['verdict'] == 'supported_for_scope']
    if len(peers) != len(supported):
        flags.append('peer_check_requires_reassessment')
    if (lesson.get('contradicts') or (memory.get('self_assessment') or {}).get('needs_independent_check')) and not supported:
        flags.append('independent_check_required')
    return flags, updates, peers


def material(memory):
    return digest({k: memory.get(k) for k in ('id', 'applicability_flags', 'related_updates', 'peer_checks',
        'allowed_uses', 'input_hashes', 'observation', 'lesson', 'state_id', 'context_basis', 'environment_hash',
        'requirement_refs', 'bot_id', 'principal_id', 'applicability', 'limitations', 'evidence', 'self_assessment')})


def _discoveries(core, s, actor, task, con, plan):
    # Query new ownership and share events, not just a re-ranked top K. This also
    # finds an old memory newly shared after planning and avoids lexical filters.
    bot, org = core._persistent_identity(s, task['bot_id'])
    known = {m['id'] for m in plan['recall']['items']}
    for table, owner in (('bot_memories',bot['id']), ('organization_memories',org['id'])):
        changes = con.execute('SELECT id FROM records WHERE collection=? AND subject_id=? AND created_seq>? '
            'ORDER BY created_seq,id LIMIT 501',(table,owner,plan['created_seq'])).fetchall()
        require(len(changes)<=500,'evidence_required','Too many new sources. Review a fresh scope before acting')
        for (key,) in changes:
            mid = key if table=='bot_memories' else s[table][key]['memory_id']
            if mid in known:
                continue
            known.add(mid)
            try:
                yield core._learning_source(s,actor,task,mid)
            except Fault as exc:
                if exc.code!='unauthorized':
                    raise


def basis_check(core, s, actor, task, con, plan, decisions):
    """One fence for submission and execution. A rank change is not a correction."""
    from . import decision_basis
    from .bot_learning_recall import context_basis
    from .design_assessment import state_maps
    active = {d['memory_id'] for d in decisions if d['use']!='reject'}
    state = s['dev_states'][plan['state_id']]
    manifest = core._manifest(s,state['snapshot'])
    basis = context_basis(s, task, plan['state_id'])
    environment = s['bot_runtimes'][task['bot_id']]['environment_hash']
    changed, cache, watched = [], {}, set(task['dependencies'])
    for old in plan['recall']['items']:
        memory = core._learning_source(s, actor, task, old['id'])
        if old['id'] not in active:
            continue
        watched.update(old.get('input_hashes',{}))
        flags, links, checks = conditions(core,s,actor,task,memory,con,manifest,basis,environment,cache)
        if (set(flags)!=set(old['applicability_flags']) or links!=old['related_updates']
                or checks!=old.get('peer_checks',[])):
            changed.append(old['id'])
    links = None
    count = 0
    for source in _discoveries(core,s,actor,task,con,plan):
        if links is None:
            from .engineering_context import assess
            from .measurement_evidence import measurement_plan
            links = decision_basis.engineering_links(state)
            # Spatial or scoped-map effects cannot be disproved by path disjointness.
            if state_maps(s,state['id']):
                links.append(([],[]))
            if con.execute("SELECT 1 FROM records WHERE collection='runner_measurements' AND session_id=? LIMIT 1",
                           (task['session_id'],)).fetchone():
                live = measurement_plan(core,s,actor,con,state,manifest,assess(state['context'],manifest))
                links.extend(decision_basis.measurement_links(live))
        relation = decision_basis.relation(s, {**task,'dependencies':list(watched)}, state,active,source,links)
        if relation=='disjoint':
            count += 1
        else:
            changed.append(source['id'])
    require(len(changed)<=40,'evidence_required','Too many material changes. Review the unresolved scope')
    return {'memory_ids':sorted(changed),'discovery_only':count}


def pending_changes(core, s, actor, task, con):
    """A retry must see material additions even if its top-K page is full."""
    hit = con.execute("SELECT id FROM records WHERE collection='bot_learning_plans' AND subject_id=? "
        "AND COALESCE(json_extract(body,'$.value.task_id'),json_extract(body,'$.task_id'))=? "
        "ORDER BY created_seq DESC,id DESC LIMIT 1",(task['bot_id'],task['id'])).fetchone()
    if not hit: return []
    old = s['bot_learning_plans'][hit[0]]
    if (old['status']!='pending' or old['attempt']!=task['attempt']
            or old['state_id']!=task.get('output_state',task['state_id'])):
        return []
    changed = basis_check(core,s,actor,task,con,old,
        [{'memory_id':item['id'],'use':'recheck'} for item in old['recall']['items']])['memory_ids']
    required = sorted(set(changed).union(old['query'].get('reassess_ids', ())))
    require(len(required)<=40,'evidence_required','Narrow the unresolved scope before retrying')
    return required


def plan_staleness(core, s, actor, task, con):
    if not task.get('learning_plan_id'):
        return None
    plan = s['bot_learning_plans'][task['learning_plan_id']]
    if plan['attempt']!=task['attempt'] or plan['status']!='completed':
        return None
    check = basis_check(core,s,actor,task,con,plan,plan['output']['decisions'])
    if check['memory_ids']:
        return {'replan_reason':'experience_changed','previous_plan_id':plan['id'],'memory_ids':check['memory_ids']}


def followthrough(s, task, record, plan, uses):
    """Observed links, separately from the author's interpretation of the outcome."""
    planned = set(plan['output']['consult_bot_ids'])
    requests = [s['bot_task_messages'][i] for i in task.get('consultations', [])]
    actual = {r['to_bot_id'] for r in requests if r.get('attempt') == plan['attempt']
              and plan['completed_seq'] <= r['created_seq'] <= record['created_seq']}
    links = {}
    for use in uses:
        if use['plan_id'] != plan['id'] or use['attempt'] != plan['attempt']:
            continue
        for ident in use['action_ids']:
            action = s['bot_actions'][ident]
            result = action['details'].get('result')
            if (action['task_id'] == task['id'] and action['attempt'] == plan['attempt']
                    and action['principal_id'] == record['principal_id']
                    and plan['completed_seq'] < action['created_seq'] <= use['created_seq']
                    and action['kind'] not in ('finish', 'experience_use', 'remember')
                    and isinstance(result, dict) and not result.get('error')):
                links.setdefault(use['memory_id'], []).append(use['id'])
                break
    return dict(planned_consultations=sorted(planned), requested_consultations=sorted(actual),
        planned_without_request=sorted(planned-actual), additional_requests=sorted(actual-planned),
        linked_memory_ids=sorted(links), linked_use_ids=links,
        report_status=record['report']['status'], report_rationale=record['report']['rationale'],
        limits='Observed requests and executor-linked actions, not proof of benefit or causality.')
