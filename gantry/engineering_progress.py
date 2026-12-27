"""Bounded planning on a declared finite scenario family. No execution or approval."""
import json
import re

from .contracts import validate
from .measurement_evidence import _artifact_access
from .model import Fault, canonical, require
from .requirement_traceability import REFS, stale_refs
from .store import Store

LIMIT = 65536
MAX_RESULT = 20000
LABEL = {'type': 'string', 'minLength': 1, 'maxLength': 48}
MILLIS = {'type': 'integer', 'minimum': 0, 'maximum': 10**9}


def _object(fields, optional=()):
    return {'type': 'object', 'properties': fields, 'additionalProperties': False,
            'required': [k for k in fields if k not in optional]}


def _list(item, cap, minimum=1):
    return {'type': 'array', 'items': item, 'minItems': minimum, 'maxItems': cap}


SOURCE = _object({'path': {'type': 'string', 'minLength': 1, 'maxLength': 512},
                  'sha256': {'type': 'string', 'minLength': 64, 'maxLength': 64}})
SCENARIO = _object({'id': LABEL, 'signals': _list(LABEL, 8)})
DESIGN = _object({'id': LABEL, 'steps': _list(LABEL, 12, 0),
                  'responses': {'type': 'object', 'additionalProperties': _list(LABEL, 16, 0)}})


def _mapping(value):
    return {'type': 'object', 'additionalProperties': value}


QUESTION = _object({'id': LABEL, 'to': LABEL, 'mandatory': {'type': 'boolean'},
                    'wait_ms': MILLIS, 'overlap_ms': MILLIS,
                    'responses': _mapping(_mapping({'type': 'integer', 'minimum': 0, 'maximum': 1000}))})
CONSULTATION = _object({'weights': _mapping({'type': 'integer', 'minimum': 1, 'maximum': 10**6}),
                        'rework_ms': _mapping(_mapping(MILLIS)), 'questions': _list(QUESTION, 8)})
CATEGORIES = ('changes', 'checks', 'handoffs')
BURDEN = _object({'setup_ms': MILLIS, **{k: _list(LABEL, 24, 0) for k in CATEGORIES}})
PORTFOLIO = _object({'existing': _list(LABEL, 12, 0), 'burden': _mapping(BURDEN),
                     'unit_ms': _object({k: MILLIS for k in ('variants', *CATEGORIES)})})
COORD = {'type': 'integer', 'minimum': -10**9, 'maximum': 10**9}
SIZING = _object({'unit': LABEL, 'origin': COORD, 'pitch': {**COORD, 'minimum': 1},
                  'margin': {**COORD, 'minimum': 0}, 'ranges': _mapping(_list(COORD, 2, 2))})
TIMING = _object({'available_ms': MILLIS, 'after_ms': MILLIS, 'expected_reply_ms': MILLIS,
                  'steps_ms': _mapping(MILLIS)})
SCHEMA = _object({'version': {'type': 'integer', 'enum': [1]}, 'complete': {'type': 'boolean'},
                  'sources': _list(SOURCE, 64), 'requirement_refs': REFS,
                  'scenarios': _list(SCENARIO, 16), 'designs': _list(DESIGN, 12),
                  'consultation': CONSULTATION, 'portfolio': PORTFOLIO, 'sizing': SIZING, 'timing': TIMING},
                 optional=('consultation', 'portfolio', 'sizing', 'timing'))


def _distinct(values):
    names = list(values)
    require(len(names) == len(set(names)) and all(s and s.strip() == s and s.isprintable() for s in names),
            'invalid_input', 'Use unique, printable, nonempty names')
    return names


def _validate(data):
    validate(data, SCHEMA)
    _distinct(s['path'] for s in data['sources'])
    _distinct(r['requirement_id'] for r in data['requirement_refs'])
    for item in data['sources']:
        Store.safe_name(item['path'])
        require(re.fullmatch('[a-f0-9]{64}', item['sha256']), 'invalid_input', 'Use SHA-256 content digests')
    scenarios = set(_distinct(s['id'] for s in data['scenarios']))
    designs = set(_distinct(d['id'] for d in data['designs']))
    if 'timing' in data:
        steps = {k for d in data['designs'] for k in d['steps']}
        require(data['timing']['steps_ms'].keys() <= steps, 'invalid_input', 'Unknown step time')
    if 'portfolio' in data:
        p = data['portfolio']
        require(set(_distinct(p['existing'])) <= designs and p['burden'].keys() <= designs,
                'invalid_input', 'Unknown portfolio design')
        for row in p['burden'].values():
            for k in CATEGORIES:
                _distinct(row[k])
    if 'sizing' in data:
        axis = data['sizing']
        _distinct([axis['unit']])
        require(axis['ranges'].keys() <= scenarios and all(l <= r for l, r in axis['ranges'].values()),
                'invalid_input', 'Specify ordered ranges for declared scenarios')
    groups = {}
    for s in data['scenarios']:
        for key in _distinct(s['signals']):
            groups.setdefault(key, set()).add(s['id'])
    require(len(groups) <= 32, 'invalid_input', 'Reduce observation groups')
    complete = data['complete']
    for d in data['designs']:
        require(d['responses'].keys() <= scenarios, 'invalid_input', 'Unknown scenario')
        complete &= d['responses'].keys() == scenarios
        _distinct(d['steps'])
        for choices in d['responses'].values():
            _distinct(choices)
    return groups, complete


def _common(d, scenarios):
    return sorted(set.intersection(*(set(d['responses'][s]) for s in scenarios)))


def _conflict(designs, group):
    # Removing a scenario only relaxes the problem. Keep one inclusion-minimal
    # counterexample, which may take more than a pair of scenarios.
    keep = set(group)
    for scenario in sorted(group):
        rest = keep - {scenario}
        if rest and not any(_common(d, rest) for d in designs):
            keep = rest
    return sorted(keep)


def _prefixes(designs, policies, signals):
    # An early sequence is feasible iff each future signal has at least one
    # compatible full extension sharing that sequence. Output maximal ones.
    support = {}
    for design in designs:
        feasible = {k for k, v in policies[design['id']].items() if v}
        for i in range(1, len(design['steps']) + 1):
            support.setdefault(tuple(design['steps'][:i]), set()).update(feasible)
    valid = {k for k, possible in support.items() if possible == signals}
    parents = {k[:-1] for k in valid}
    return [list(prefix) for prefix in sorted(valid - parents)]


def _questions(data, complete):
    from .engineering_consultation import price
    consultation = data['consultation']
    _distinct(q['id'] for q in consultation['questions'])
    for q in consultation['questions']:
        _distinct([q['to']])
        replies = set()
        for conditional in q['responses'].values():
            labels = _distinct(conditional)
            require(sum(conditional.values()) == 1000 and all(len(k) <= 48 for k in labels),
                    'invalid_input', 'Reply probabilities use thousandths and sum to 1000 per scenario')
            replies.update(labels)
        require(len(replies) <= 16, 'invalid_input', 'Reduce distinct replies')
    return price(consultation, {s['id'] for s in data['scenarios']},
                 {d['id'] for d in data['designs']}, complete)


def analyze(data):
    return _analyze(data, *_validate(data))


def _analyze(data, groups, complete):
    from .engineering_future import coverage, settings, timing
    result = {'status': 'incomplete', 'verified': False, 'formal_adoption': False,
              'scope': 'Declared possibilities only. No measurement, permission or accepted design.'}
    if 'consultation' in data:
        result['consultation'] = _questions(data, complete)
    if 'sizing' in data:
        result['sizing'] = settings(data['sizing'], groups, complete)
    if not complete:
        for key in ('portfolio', 'timing'):
            if key in data:
                result[key] = {'status': 'incomplete'}
        return result
    designs = data['designs']
    policies = {d['id']: {k: _common(d, members) for k, members in groups.items()} for d in designs}
    blocked = sorted(k for k in groups if not any(p[k] for p in policies.values()))
    if 'portfolio' in data:
        result['portfolio'] = coverage(data['portfolio'], policies, sorted(groups), CATEGORIES)
    impossible = sorted(s['id'] for s in data['scenarios']
                        if not any(d['responses'][s['id']] for d in designs))
    # One early choice must work across observations. At the later stage
    # a single response must work in every world producing the same signal.
    commitments = [{'design': d['id'], 'by_signal': policies[d['id']],
                    'without_observation': _common(d, d['responses'])}
                   for d in designs if all(policies[d['id']].values())]
    frontier = _prefixes(designs, policies, set(groups))
    if impossible:
        status = 'infeasible'
    elif blocked:
        status = 'observation_insufficient'
    elif any(c['without_observation'] for c in commitments):
        status = 'common'
    elif commitments:
        status = 'conditional'
    else:
        status = 'prefix_only' if frontier else 'wait'
    result.update(status=status, commitments=commitments, frontier=frontier,
                  conflicts=[{'signal': k, 'scenarios': _conflict(designs, groups[k])} for k in blocked],
                  blocked_signals=blocked, infeasible_scenarios=impossible)
    if 'timing' in data:
        result['timing'] = timing(data['timing'], status, frontier)
    return result


def _unique_fields(items):
    obj = dict(items)
    require(len(obj) == len(items), 'invalid_input', 'Duplicate planning field')
    return obj


def premises(raw):
    """The caller must not edit a premise while acting on the old forecast."""
    require(0 < len(raw) <= LIMIT, 'invalid_input', 'Use a bounded plan')
    try:
        data = json.loads(raw.decode(), object_pairs_hook=_unique_fields)
        _validate(data)
        return {row['path'] for row in data['sources']}
    except (ValueError, RecursionError):
        raise Fault('invalid_input', 'Use valid planning data') from None


def project(core, s, actor, detail, con, path):
    """Read only a bounded plan in the caller's visible snapshot. No effective rights from data."""
    state = detail['state']
    manifest = detail['manifest']
    Store.safe_name(path)
    require(actor.get('service_role') != 'service-runner'
            and 'read_artifact_batch' in actor.get('allowed_commands', ['read_artifact_batch'])
            and _artifact_access(core, actor, con, state['snapshot']),
            'unauthorized', 'Progress requires artifact read access to the selected state')
    info = manifest.get(path)
    raw = (b''.join(core.store.verified_parts(info)) if info and 0 < info['size'] <= LIMIT else None)
    refs = state['context'].get('requirement_refs', [])
    return project_saved(raw, detail, path, lambda: stale_refs(s, refs))


def project_saved(raw, detail, path, stale):
    """Project a previously authorized and hash-checked snapshot, without opening any paths."""
    state, manifest = detail['state'], detail['manifest']
    info = manifest.get(path)
    source = {'state_id': state['id'], 'snapshot': state['snapshot'], 'path': path,
              'sha256': info['hash'] if info else None}

    def hold(reason):
        return {'status': reason, 'source': source, 'verified': False, 'formal_adoption': False}

    if not info or not raw or not 0 < len(raw) <= LIMIT:
        return hold('source_unavailable')
    try:
        data = json.loads(raw.decode(), object_pairs_hook=_unique_fields)
        groups, complete = _validate(data)
        if (any(src['path'] == path or manifest.get(src['path'], {}).get('hash') != src['sha256']
                for src in data['sources']) or (detail.get('tool_inputs') or {}).get('blocked')):
            return hold('stale_inputs')
        refs = state['context'].get('requirement_refs', [])
        if sorted(data['requirement_refs'], key=canonical) != sorted(refs, key=canonical) or stale():
            return hold('stale_requirements')
        result = {**_analyze(data, groups, complete), 'source': source, 'requirements_linked': bool(refs)}
        if len(canonical(result).encode()) > MAX_RESULT:
            return hold('scope_too_large')
        return result
    except (ValueError, UnicodeError, RecursionError):
        return hold('invalid_plan')
    except Fault as exc:
        if exc.code == 'invalid_input':
            return hold('invalid_plan')
        raise
