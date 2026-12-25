"""Transparent bounded retrieval. Lexical/path matches are not applicability proof."""
import copy
import re

from .model import Fault, digest
from .development import in_scope
from .bot_learning_basis import conditions, material
from .bot_memory_index import page


def tokens(value):
    return set(re.findall(r'[^\W_]+', str(value).lower(), re.UNICODE))


def authorized_memories(core, s, actor, task, con, after=''):
    bot, org = core._persistent_identity(s, task['bot_id'])
    found = {}
    ids, cursor = page(con, bot['id'], org['id'], after)
    for mid in ids:
        try:
            memory = core._learning_source(s, actor, task, mid)
        except Fault:
            continue
        own = memory['bot_id'] == bot['id']
        found[mid] = {**memory, 'memory_scope': 'bot' if own else 'organization',
                      'share_id': None if own else digest([org['id'], mid])}
    return found, cursor


def context_basis(s, task, state_id=None):
    state = s['dev_states'][state_id or task.get('output_state', task['state_id'])]
    context = state['context']
    session = s['dev_sessions'][task['session_id']]
    project = s['bot_projects'][task['session_id']]
    return digest({'requirements': context['requirements'], 'constraints': context['constraints'],
        'environment': context['environment'], 'delegated_constraints': session['constraints'],
        'project_goal': project['goal'], 'project_acceptance': project['acceptance'],
        'task_completion': task['completion']})


def recall(core, s, actor, task, con, after='', limit=20, reassess_ids=()):
    memories, cursor = authorized_memories(core, s, actor, task, con, after)
    for mid in reassess_ids:
        if mid not in memories:
            memories[mid] = core._learning_source(s, actor, task, mid)
    query = tokens([task['title'], task['completion'], task['dependencies']])
    paths = set(task['dependencies'] + task['write_scope'])
    state = s['dev_states'][task.get('output_state', task['state_id'])]
    manifest = core._manifest(s, state['snapshot'])
    environment = s['bot_runtimes'][task['bot_id']]['environment_hash']
    source_cache = {}
    basis = context_basis(s, task)
    ranked = []
    for memory in memories.values():
        # Acknowledging a delivery adds no new observation. The question and
        # dispatch are still on the task, not evidence for a design decision.
        if memory.get('source') == 'measurement_dispatch' and memory['id'] not in reassess_ids:
            continue
        lesson = memory.get('lesson', {})
        overlap = query & tokens([memory['observation'], memory['applicability'], lesson])
        matching_paths = {p for p in memory.get('paths', []) if p in paths or in_scope(p, task['write_scope'])}
        refs = memory.get('requirement_refs')
        matching_requirements = set(r['requirement_id'] for r in refs or []) & set(r['requirement_id'] for r in task.get('requirement_refs', []))
        if memory['id'] not in reassess_ids and not overlap and not matching_paths and not matching_requirements and memory.get('job_id') != task['id']:
            continue
        flags, updates, peer_checks = conditions(core, s, actor, task, memory, con, manifest, basis, environment, source_cache)
        # Feedback is reported utility with its own source access, not a reward model.
        rows = con.execute('SELECT id FROM records WHERE collection=? AND subject_id=? ORDER BY created_seq DESC,id DESC LIMIT 101',
                           ('bot_experience_feedback', memory['id'])).fetchall()
        counts = dict(helpful=0, harmful=0, unknown=0)
        linked = counts.copy()
        for row in rows[:100]:
            entry = core._dev_get(s, 'bot_experience_feedback', row[0])
            try: core._dev_session(s, actor, entry['session_id'])
            except Fault: continue
            counts[entry['outcome']] += 1
            if entry.get('linked_use_ids') and entry.get('report_status') == 'completed':
                linked[entry['outcome']] += 1
        result = copy.deepcopy(memory)
        if peer_checks: result['peer_checks'] = peer_checks
        result.update(relevance={'tokens': sorted(overlap), 'paths': sorted(matching_paths),
            'requirements': sorted(matching_requirements)}, applicability_flags=flags,
            allowed_uses=['recheck', 'reject'] if flags else ['apply', 'recheck', 'reject'],
            related_updates=updates, reported_utility=counts, completed_action_linked_utility=linked,
            utility_truncated=len(rows)>100, evidence_status='reported_experience_not_independent_verification')
        score = len(overlap)*3 + len(matching_paths)*2 + len(matching_requirements)*4
        # Keep scoped procedures and warnings visible even when a newer status
        # report repeats many task keywords. Self-reports alone never promote them.
        priority = 2 if lesson.get('kind') in ('procedure', 'failure') else (1 if lesson else 0)
        ranked.append((memory['id'] in reassess_ids, priority, score, linked['helpful']-linked['harmful'], memory['created_seq'], memory['id'], result))
    ranked.sort(key=lambda x: x[:-1], reverse=True)
    items = [r[-1] for r in ranked[:limit]]
    return {'method': 'scoped_lexical_paths_requirements', 'items': items,
        'scanned_authorized': len(memories), 'next_cursor': cursor, 'truncated': bool(cursor) or len(ranked)>limit,
        'coverage': 'Up to 1000 distinct sources plus mandatory reassessments, lessons first. Authorized corrections checked independently.',
        'source_digest': digest([material(m) for m in items])}


def planning_view(packet):
    """Keep complete source inventories in Core, not repeated in model prompts."""
    result = copy.deepcopy(packet)
    result['full_packet'] = {'operation': 'get_bot_learning_plan', 'plan_id': packet['id'], 'sha256': digest(packet)}
    groups = {}
    for index, memory in enumerate(result['recall']['items']):
        if result.get('compact') and not memory.get('related_updates') and not memory.get('duplicate_of') and not any(
                memory.get(r) or memory.get('lesson', {}).get(r) for r in ('supersedes', 'contradicts')):
            # Exact equivalence only: include evidence, author, source state,
            # conditions, feedback and applicability. Never merge by similarity.
            signature = digest({k: v for k, v in memory.items() if k not in {'id', 'at', 'created_seq', 'share_id'}})
            if signature in groups:
                result['recall']['items'][index] = {k: memory[k] for k in (
                    'id','applicability_flags','allowed_uses','evidence_status')}
                result['recall']['items'][index].update(duplicate_of=groups[signature],
                    source_reference={'operation':'get_bot_learning_plan', 'plan_id':packet['id'], 'memory_id':memory['id']})
                continue
            groups[signature] = memory['id']
        hashes = memory.get('input_hashes', {})
        paths = memory.get('paths', [])
        memory['input_hash_count'] = len(hashes)
        memory['input_hashes'] = dict(list(hashes.items())[:20])
        memory['path_count'] = len(paths)
        memory['paths'] = paths[:20]
        memory['inventory_preview_truncated'] = len(hashes)>20 or len(paths)>20
    if result.get('compact'):
        result['recall']['presentation'] = 'Exact duplicate bodies refer to the first item; every ID still requires its own decision. Full evidence remains in full_packet.'
    return result
