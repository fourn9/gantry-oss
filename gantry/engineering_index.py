"""Rebuildable reachability for a fresh, authorized engineering view.

Only typed IDs, content versions and edges live in this process-local index.
No approval, report body, actor token, cached decision or file bytes are served
from it. A cold build, a different order of reads and cache eviction agree.
"""
from collections import defaultdict, deque, OrderedDict
from threading import Lock
from types import MappingProxyType
from typing import NamedTuple

from .model import digest


class Fact(NamedTuple):
    revision: str
    needs: frozenset


class Projection(NamedTuple):
    facts: object
    reverse: object
    effects: object
    changed: frozenset


def _walk(edges, root):
    seen, queue = {root}, deque([root])
    while queue:
        for child in edges.get(queue.popleft(), ()):
            if child not in seen:
                seen.add(child)
                queue.append(child)
    seen.remove(root)
    return frozenset(seen)


def project(parent, facts, roots):
    """Diff the actual parent and child, including removals and same-state corrections.

    Every new route from a root begins at an already reachable vertex with
    a changed outgoing edge. This also works for cycles and removed routes.
    """
    facts = dict(facts)
    old = parent.facts if parent else {}
    changed = frozenset(k for k in old.keys() | facts.keys() if old.get(k) != facts.get(k))
    reverse = dict(parent.reverse) if parent else {}
    touched = {}
    for key in changed:
        before = old[key].needs if key in old else frozenset()
        after = facts[key].needs if key in facts else frozenset()
        for origin in before ^ after:
            if origin not in touched:
                touched[origin] = set(reverse.get(origin, ()))
            if origin in after:
                touched[origin].add(key)
            else:
                touched[origin].discard(key)
    for origin, children in touched.items():
        if children:
            reverse[origin] = frozenset(children)
        else:
            reverse.pop(origin, None)
    invalid = changed | touched.keys()
    effects = {}
    for root in roots:
        old_route = parent.effects.get(root) if parent else None
        if old_route is None or root in invalid or not old_route.isdisjoint(invalid):
            effects[root] = _walk(reverse, root)
        else:
            effects[root] = old_route
    return Projection(MappingProxyType(facts), MappingProxyType(reverse),
                      MappingProxyType(effects), changed)


class ImpactCache:
    def __init__(self, capacity=12):
        self._items = OrderedDict()
        self._capacity = capacity
        self._lock = Lock()

    def clear(self):
        with self._lock:
            self._items.clear()

    def __len__(self):
        with self._lock:
            return len(self._items)

    def update(self, scope, state_id, parents, facts, roots):
        key = scope, state_id
        with self._lock:
            parent = self._items.get(key)
            if parent is None and parents:
                parent = self._items.get((scope,parents[0]))
        # A validated immutable snapshot can safely be consumed outside the lock.
        result = project(parent if isinstance(parent,Projection) else None, facts, roots)
        weight = len(facts) + sum(len(x.needs) for x in facts.values()) + sum(map(len,result.effects.values()))
        if weight <= 50000:
            with self._lock:
                self._items[key] = result
                self._items.move_to_end(key)
                while len(self._items)>self._capacity:
                    self._items.popitem(last=False)
        return result


def _files(paths):
    return {('file',p) for p in paths}


def facts_for(detail):
    state = detail['state']
    facts = {}
    for key, part in state['components'].items():
        facts['part',key] = Fact(part['version'],frozenset(_files(part['files'])))
    env = state['context']['environment'].get('engineering') or {}
    parents = defaultdict(set)
    for link in env.get('dependencies',[]):
        refs = parents[link['dependent']]
        refs.add(('component',link['prerequisite']))
        refs.update(_files(link['inputs']))
    for component in detail['engineering']['components']:
        key = component['id']
        refs = _files(component['inputs']) | parents[key]
        facts['component',key] = Fact(digest(component),frozenset(refs))
    for check in detail['engineering']['checks']:
        refs = _files(check['inputs']) | _files(check.get('evidence',{}))
        refs.update(('component',part) for part in check['components'])
        facts['check',check['id']] = Fact(digest(check),frozenset(refs))
    measured = defaultdict(set)
    for item in detail['measurement_plan']['items']:
        plan = item.get('plan_path','')
        key = ('measurement',plan,item['check_id'])
        refs = _files(item['inputs'])
        if plan:
            refs.add(('file',plan))
        proof = item.get('scope_evidence')
        if proof:
            spec = proof['declared']
            refs.add(('file',spec['subject_path']))
            for paths in spec['branches'].values():
                refs.update(_files(paths))
            for trace in proof['observed']['branches'].values():
                refs.update(_files(trace['dependencies']))
        facts[key] = Fact(digest(item),frozenset(refs))
        measured[item['check_id']].add(key)
    for row in detail['requirement_coverage']['items']:
        checks = {('check',c['check_id']) for c in row['checks']}
        refs = checks | {key for _,cid in checks for key in measured[cid]}
        facts['requirement',row['requirement_id']] = Fact(digest(row),frozenset(refs))
    return facts


def impacts(cache, scope, detail, changes):
    state = detail['state']
    index = cache.update(scope,state['id'],state['parents'],facts_for(detail),
                         [('file',r['path']) for r in changes])
    for (_,path), edges in index.effects.items():
        row = {'path':path}
        for key in sorted(edges):
            kind, ident = key[:2]
            item = {'plan_path':ident or None,'check_id':key[2]} if kind=='measurement' else ident
            row.setdefault(kind+'s',[]).append(item)
        row['scope'] = 'linked' if edges else 'unmapped'
        yield row


class ComponentIndex:
    """Derive the immutable part inventory, never a new source of truth.

    For an equal hierarchy, diff against the immediate parent's file hashes,
    not changed_paths (which describes the change relative to its original base).
    A cold process or a missing/mismatched projection rebuilds from original bytes.
    """
    def __init__(self):
        self._cache = OrderedDict()
        self._lock = Lock()

    def build(self, session, state, hierarchy, manifest, parent=None):
        hashes = {p:info['hash'] for p,info in manifest.items()}
        previous = None
        if parent and parent['hierarchy']==hierarchy:
            with self._lock:
                hint = self._cache.get((session,parent['id']))
            if hint and hint[0]==digest([hierarchy,parent['components']]):
                previous = hint[1]
        by_path = defaultdict(set)
        for node in hierarchy:
            for path in node['paths']:
                by_path[path].add(node['id'])

        def owners(path):
            yield from by_path.get(path,())
            for i,c in enumerate(path):
                if c=='/':
                    yield from by_path.get(path[:i+1],())

        files = defaultdict(set)
        dirty = set()
        if previous is None:
            dirty.update(n['id'] for n in hierarchy)
            for path in hashes:
                for owner in owners(path):
                    files[owner].add(path)
        else:
            for path in previous.keys() | hashes.keys():
                if previous.get(path)==hashes.get(path):
                    continue
                for owner in owners(path):
                    if owner not in dirty:
                        dirty.add(owner)
                        files[owner] = set(parent['components'][owner]['files'])
                    if path in hashes:
                        files[owner].add(path)
                    else:
                        files[owner].discard(path)
        result = {}
        for node in hierarchy:
            ident = node['id']
            if ident not in dirty:
                old = parent['components'][ident]
                result[ident] = {**old,'files':list(old['files'])}
                continue
            paths = sorted(files[ident])
            storage = ('bytes_saved' if paths else 'external_reference_only' if node.get('external_uri')
                       else 'structure_only' if not node['paths'] else 'not_acquired')
            result[ident] = dict(version=digest({p:hashes[p] for p in paths}),files=paths,
                                 storage=storage,editable=node['editable'])
        if len(hashes)<=25000:
            hint = (digest([hierarchy,result]),MappingProxyType(hashes))
            with self._lock:
                self._cache[session,state] = hint
                if len(self._cache)>8:
                    self._cache.popitem(last=False)
        return result
