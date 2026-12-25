"""Separate discovery from invalidation with declared, version-bound dependencies.

A disjoint result applies to the recorded decision scope only. It is never proof
of physical independence, and must never authorize a measurement or adoption.
"""
from collections import defaultdict, deque

from .development import in_scope


def overlap(left, right):
    return any(in_scope(p,right) for p in left) or any(in_scope(p,left) for p in right)


def dependency_relation(left, right, links):
    """Conservative intersection over file scopes, including both ends of shared premises."""
    if not left or not right:
        return 'unknown'
    if overlap(left,right):
        return 'dependent'
    adjacent = defaultdict(set)
    for a,b in links:
        if not a or not b:
            return 'unknown'
        paths = list(dict.fromkeys([*a,*b]))
        # A star represents one connected group, without a quadratic clique.
        for path in paths[1:]:
            adjacent[paths[0]].add(path)
            adjacent[path].add(paths[0])
    if not adjacent:
        return 'disjoint'
    if len(adjacent)>10000 or any(p.endswith('/') for p in adjacent):
        return 'unknown'
    reached = {p for p in adjacent if in_scope(p,left)}
    queue = deque(reached)
    while queue:
        path = queue.popleft()
        if in_scope(path,right):
            return 'dependent'
        for child in adjacent[path]-reached:
            reached.add(child)
            queue.append(child)
    return 'disjoint'


def engineering_links(state):
    env = state['context']['environment'].get('engineering') or {}
    inputs = {c['id']:list(c['inputs']) for c in env.get('components',[])}
    edges = [(paths,paths) for paths in inputs.values()]
    for link in env.get('dependencies',[]):
        edges.append((list(link['inputs']),inputs[link['dependent']]))
    for check in env.get('checks',[]):
        paths = [p for cid in check['components'] for p in inputs[cid]]
        edges.append((paths,list(check['inputs'])))
    return edges


def measurement_links(plan):
    """A shared physical premise can couple otherwise disjoint digital inputs."""
    if plan['partial']:
        return [([],[])]
    edges = []
    for item in plan['items']:
        proof = item.get('scope_evidence') or {}
        if (proof.get('coverage')!='attested_for_declared_branches'
                or item.get('decision')=='hold' or 'check_definition_changed' in item.get('reasons',[])):
            return [([],[])]
        spec = proof['declared']
        paths = [*item['inputs'],spec['subject_path'],item['plan_path']]
        paths.extend(path for branch in spec['branches'].values() for path in branch)
        edges.append((paths,paths))
    return edges


def relation(s, task, state, active, memory, links):
    lesson = memory.get('lesson') or {}
    targets = set(memory.get('used_memories',[]))
    for key in ('supersedes','contradicts'):
        targets.update(lesson.get(key,[]))
        if memory.get(key):
            targets.add(memory[key])
    if targets & active or task['id'] in memory.get('evidence',[]) or memory.get('job_id') == task['id']:
        return 'dependent'
    if (memory.get('capture_incomplete') or lesson.get('unresolved_paths')
            or memory.get('session_id') != task['session_id'] or memory.get('state_id') != state['id']):
        return 'unknown'
    job_id = memory.get('job_id')
    if memory.get('reflection_id'):
        job_id = s['bot_reflections'][memory['reflection_id']]['task_id']
    source = s['bot_tasks'].get(job_id,{})
    refs = memory.get('requirement_refs',source.get('requirement_refs'))
    if refs is None or not memory.get('paths'):
        return 'unknown'
    recipients = {r['requirement_id'] for r in task.get('requirement_refs',[])}
    if any(r['requirement_id'] in recipients for r in refs):
        return 'dependent'
    if (source.get('id') in task.get('after_tasks',[]) or source.get('id') in task.get('children',[])
            or task['id'] in source.get('after_tasks',[]) or source.get('parent_task_id') == task['id']):
        return 'dependent'
    # A source without a complete saved footprint cannot establish disjointness.
    if set(memory['paths']) != set(memory.get('input_hashes',{})):
        return 'unknown'
    scope = [*task['dependencies'],*task['write_scope']]
    return dependency_relation(scope,[*memory['paths'],*source.get('write_scope',[])],links)
