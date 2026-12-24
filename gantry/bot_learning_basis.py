"""Bind experience to the inputs actually used, separately from Bot-authored prose."""
import json

from .model import Fault, digest


def corrections(core, s, actor, task, mid, con):
    result = []
    for source, relation in con.execute(
            'SELECT source,relation FROM crew_corrections WHERE target=? ORDER BY source,relation', (mid,)):
        try:
            core._learning_source(s, actor, task, source)
        except Fault:
            continue
        result.append({'kind': relation, 'memory_id': source})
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


def plan_staleness(core, s, actor, task, con):
    if not task.get('learning_plan_id'):
        return None
    plan = s['bot_learning_plans'][task['learning_plan_id']]
    if plan['attempt'] != task['attempt'] or plan['status'] != 'completed':
        return None
    active = {d['memory_id'] for d in plan['output']['decisions'] if d['use'] != 'reject'}
    cache = {}
    changed = []
    # An edit produced by this task is not itself a retraction of the plan that
    # motivated the edit. Recheck against the pinned inputs, plus *new* evidence.
    manifest = core._manifest(s, s['dev_states'][plan['state_id']]['snapshot'])
    from .bot_learning_recall import context_basis
    basis = context_basis(s, task, plan['state_id'])
    environment = s['bot_runtimes'][task['bot_id']]['environment_hash']
    for old in plan['recall']['items']:
        memory = core._learning_source(s, actor, task, old['id'])
        if old['id'] not in active:
            continue
        flags, links, checks = conditions(core, s, actor, task, memory, con, manifest, basis, environment, cache)
        if (set(flags) != set(old['applicability_flags']) or links != old['related_updates']
                or checks != old.get('peer_checks', [])):
            changed.append(old['id'])
    if changed:
        return {'replan_reason': 'experience_changed', 'previous_plan_id': plan['id'], 'memory_ids': changed}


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
