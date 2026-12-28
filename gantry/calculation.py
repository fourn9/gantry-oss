"""Compare target bands against one supervised calculation, never authorize a check.

Only explicitly declared deterministic scalar models are eligible. The formula
and observation are independent sources of *suggestions*, not changes or evidence
for a different input. All comparisons use exact rational arithmetic.
"""
from fractions import Fraction
import re

from . import inspection
from .engineering_brief import authority
from .model import digest, require, uid

_NUMBER = re.compile(r'[0-9]{1,16}(?:\.[0-9]{1,12})?')
_FIELDS = {'version', 'kind', 'metric', 'parameter', 'unit', 'relation', 'factor',
           'minimum', 'maximum', 'digits'}


def _number(text, *, zero=False):
    require(isinstance(text, str) and _NUMBER.fullmatch(text),
            'invalid_input', 'Use a short positive decimal in canonical units')
    value = Fraction(text)
    require(value > 0 or (zero and not value), 'invalid_input', 'Out of range')
    return value


def _format(value, spec):
    scale = 10 ** spec['digits']
    scaled = round(value * scale)
    if not (spec['minimum'] <= value <= spec['maximum'] and
            spec['minimum'] <= Fraction(scaled, scale) <= spec['maximum']):
        return None
    if not spec['digits']:
        return str(scaled)
    whole, fraction = divmod(scaled, scale)
    return f"{whole}.{fraction:0{spec['digits']}d}"


def definition(core, state, manifest, a):
    check = inspection.inventory(core, state, manifest, [a['plan_path']])[a['plan_path'], a['check_id']]
    spec = dict(check['calculation'])
    require(set(spec) == _FIELDS and type(spec['version']) is int and spec['version'] == 1
            and spec['kind'] == 'pure' and spec['relation'] in ('direct', 'inverse')
            and type(spec['digits']) is int and 0 <= spec['digits'] <= 9
            and check.get('evidence_scope') and spec['parameter'] in check['inputs']
            and isinstance(spec['unit'], str) and spec['unit'] and isinstance(spec['metric'], str)
            and sum(c['metric'] == spec['metric'] and c['unit'] == spec['unit']
                    for c in check['criteria']) == 1, 'invalid_input', 'Expected a scoped pure calculation')
    for name in ('factor', 'minimum', 'maximum'):
        spec[name] = _number(spec[name])
    info = manifest[spec['parameter']]
    require(info['size'] <= 64, 'invalid_input', 'Expected one decimal input')
    spec['input'] = _number(b''.join(core.store.verified_parts(info)).decode('ascii').strip())
    require(spec['minimum'] <= spec['input'] <= spec['maximum'], 'invalid_input', 'Input is outside domain')
    return spec


def _goal(spec, goal, strategy, value):
    require(goal['unit'] == spec['unit'], 'invalid_input', 'Target units must match the approved metric')
    y, tol = _number(goal['value']), _number(goal['tolerance'], zero=True)
    result, estimates = 'unmeasured', {}
    direct = spec['relation'] == 'direct'
    if strategy in ('combined', 'formula'):
        estimates['formula'] = _format(y / spec['factor'] if direct else spec['factor'] / y, spec)
    if value is not None:
        result = 'inside' if abs(value - y) <= tol else 'outside'
        ratio = y / value if direct else value / y
        estimates['history'] = _format(spec['input'] * ratio, spec)
    return dict(goal, result=result, suggestions={k:v for k,v in estimates.items() if v is not None})


def _observation(core, s, actor, a, spec, row, session, manifest):
    e = s['dev_executions'][row['execution_id']]
    c = s['dev_contracts'][e['contract_id']]
    principal = s['principals'][e['actor']]
    require(row['decision'] == 'reusable' and row.get('scope_evidence')
            and row['source_state_id'] == a['state_id'] == e['input_state']
            and manifest[a['plan_path']]['hash'] == row['plan_sha256']
            and row['source_snapshot'] == e['input_snapshot']
            and row['recipe'] == a['recipe'] and e['recipe_hash'] == session['recipes'][a['recipe']]
            and e.get('observation_step') and e['valid'] and e['status'] == 'completed'
            and e['exit_code'] == 0 and e['generation'] == session['generation']
            and e['policy_version'] == session['version'] and not core._external_blocks(s, c)
            and inspection.accessible(core, s, actor, e)
            and principal.get('enabled', True)
            and (principal.get('expires_at') is None or core.clock() < principal['expires_at'])
            and e.get('runner_authority') == authority(s, principal, session),
            'evidence_invalid', 'Recheck authority and execution identity')
    [obs] = [x['observation'] for x in row['comparisons'] if x['criterion']['metric'] == spec['metric']]
    require(obs['unit'] == spec['unit'], 'invalid_input', 'Mismatched units')
    return _number(str(obs['value'])), e['id']


def options(core, s, actor, a, con):
    state = core._continuity_state(s, actor, a['state_id'])
    session = core._dev_session(s, actor, state['session_id'])
    strategy = a.get('strategy', 'combined')
    result = dict(session_id=session['id'], state_id=state['id'], snapshot=state['snapshot'],
                  plan_path=a['plan_path'], check_id=a['check_id'], recipe=a['recipe'], strategy=strategy,
                  execution_id=None, verification=False, formal_adoption=False, goals=[], decision='hold')
    if a['recipe'] not in session['recipes'] or session['mode'] != 'execute' or core._tool_blocked(s, state):
        return dict(result, reason='authorization_or_basis_changed')
    try:
        manifest = core._manifest(s, state['snapshot'])
        spec = definition(core, state, manifest, a)
    except inspection.INVALID:
        return dict(result, reason='scoped_pure_calculation_required')
    plan = core._development_view(s, actor, state['id'], con, preview=False)['measurement_plan']
    if plan['partial']:
        return dict(result, reason='incomplete_coverage')
    row = next((r for r in plan['items'] if r.get('plan_path') == a['plan_path']
                and r['check_id'] == a['check_id']), None)
    value = None
    if row and row.get('execution_id') and strategy in ('history', 'combined'):
        try:
            value, result['execution_id'] = _observation(core, s, actor, a, spec, row, session, manifest)
        except inspection.INVALID:
            return dict(result, reason='prior_result_ineligible')
    require(len({g['id'] for g in a['goals']}) == len(a['goals']), 'invalid_input', 'Duplicate goal')
    result.update(decision='reuse' if value is not None else 'run', parameter=spec['parameter'],
                  metric=spec['metric'], goals=[_goal(spec, g, strategy, value) for g in a['goals']],
                  plan_sha256=manifest[a['plan_path']]['hash'], recipe_hash=session['recipes'][a['recipe']])
    result['fingerprint'] = digest([authority(s, actor, session), session['version'], session['generation'], result])
    return result


def record(core, s, actor, a, fx, con):
    core.allowed(actor, 'record')
    result = options(core, s, actor, a, con)
    require(result.get('fingerprint') == a['if_fingerprint'] and result['decision'] != 'hold',
            'stale_basis', 'Re-read the calculation options before recording')
    result.update(id=uid('comparison'), actor=actor['id'], created_seq=s['seq']+1, recorded_at=core.clock())
    return core._dev_save(s, fx, 'calculation_comparisons', result)
