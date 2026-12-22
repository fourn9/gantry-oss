"""Pure projection of station observations onto a declared inspection policy."""
from .incident import UNKNOWN
from .model import identifier, require

MISSING = UNKNOWN | {'na', 'n.a.', 'none', 'null', 'unset', 'missing', 'unspecified', 'tbd', 'unavailable', 'unknown'}


def observed(value):
    if value is None or identifier(value).lower() in MISSING:
        return None
    return value


def unique(values):
    require(len(set(values)) == len(values), 'invalid_input', 'Duplicate identifiers')
    return {identifier(v) for v in values}


def validate_policy(policy):
    target = policy['target']
    require(1 <= len(target) <= 64, 'invalid_input', 'Declare 1 to 64 configuration slots')
    for key, value in target.items():
        identifier(key)
        require(key != 'state_id' and (value is None or observed(value)), 'invalid_input',
                'Use null for unconstrained targets; state_id belongs to the design')
    unique([item['id'] for item in policy['stations']])
    for item in policy['stations']:
        unique(item['stages'])
        mapping = item.get('fields', {})
        require(mapping.keys() <= target.keys(), 'invalid_input', 'Undeclared station mapping')
        unique([mapping.get(k,k) for k in target])
    unique([check['id'] for check in policy['checks']])
    prior = set()
    for check in policy['checks']:
        identifier(check['stage'])
        require(unique(check['inputs']) <= target.keys(), 'invalid_input', 'Undefined check input')
        # A topological order makes both upstream invalidation and batch processing unambiguous.
        require(unique(check.get('requires', [])) <= prior, 'invalid_input', 'Declare prerequisites first')
        prior.add(check['id'])


def normalize(policy, station, data):
    mapping = {k:station.get('fields', {}).get(k,k) for k in policy['target']}
    require(data['configuration'].keys() <= set(mapping.values()), 'invalid_input',
            'Unexpected configuration fields; review station mapping')
    require(unique(data['touched']) <= policy['target'].keys(), 'invalid_input', 'Unknown touched component')
    if data['stage'] == 'rework':
        require(data['touched'], 'invalid_input', 'Report touched components even when versions did not change')
    unique([check['id'] for check in data['results']])
    by_id = {c['id']:c for c in policy['checks']}
    for result in data['results']:
        require(by_id.get(result['id'], {}).get('stage') == data['stage'], 'invalid_input',
                'Check is not defined at this stage')
        require(('code' in result) == (result['status'] == 'fail'), 'invalid_input', 'Name the failure code only on failure')
        if 'code' in result:
            identifier(result['code'])
    return {k:observed(data['configuration'].get(native)) for k,native in mapping.items()}


def differences(left, right):
    return {key: {'before':left.get(key), 'after':right.get(key)}
            for key in sorted(left.keys() | right.keys()) if left.get(key) != right.get(key)}


def project_checks(policy, previous, event):
    """Retain invalidation until a fresh, applicable measurement supersedes it."""
    cfg, env = event['configuration'], event['conditions']
    touched = set(event['touched']) | differences(previous.get('configuration', {}), cfg).keys()
    conditions = differences(previous.get('conditions', {}), env)
    changed_policy = previous.get('policy_id') != policy['id']
    changed_process = event['process_revision'] != previous.get('process_revision')
    measured = {r['id']:r for r in event['results']}
    failed = any(m['status'] == 'fail' for m in measured.values())
    checks = {}
    for spec in policy['checks']:
        key = spec['id']
        old = previous.get('checks', {}).get(key, {})
        result = measured.get(key)
        reasons = []
        if not result:
            reasons.extend(old.get('reasons', ['no_result']))
            if old and changed_policy:
                reasons.append('policy_changed')
            if old and changed_process:
                reasons.append('process_changed')
            if spec['reuse'] == 'never' and (touched or conditions or failed):
                reasons.append('mandatory')
            reasons.extend('input:' + k for k in sorted(touched.intersection(spec['inputs'])))
            reasons.extend('condition:' + k for k in conditions)
        elif result['status'] != 'pass':
            reasons.append(result['status'])
        for parent in spec.get('requires', []):
            if checks[parent]['decision'] == 'rerun' or (not result and parent in measured):
                reasons.append('upstream:' + parent)
        reasons.extend('missing:' + k for k in spec['inputs'] if not cfg.get(k))
        reasons.extend('missing:' + k for k,v in env.items() if not v)
        if not event.get('process_revision'):
            reasons.append('missing:process_revision')
        if result:
            receipt = {'observation_id':event['id'], 'status':result['status'], 'code':result.get('code'),
                       'measured_at':event['occurred_at']}
        else:
            receipt = old.get('receipt')
        if reasons:
            decision = 'rerun'
        elif result:
            decision = 'measured'
        elif touched:
            decision = 'reuse_candidate'
        else:
            decision = old['decision']
        checks[key] = {'receipt':receipt, 'decision':decision, 'reasons':sorted(set(reasons)),
                       'inputs':spec['inputs'], 'requires':spec.get('requires', []), 'stage':spec['stage']}
    return checks


def unit_view(policy, unit):
    checks = unit['checks']
    if policy['id'] != unit['policy_id']:
        checks = {c['id']: {**unit['checks'].get(c['id'], {}), 'stage':c['stage'], 'decision':'rerun',
                  'inputs':c['inputs'], 'requires':c.get('requires', []), 'reasons':['policy_changed']}
                  for c in policy['checks']}
    cfg = unit['configuration']
    target = {k:v for k,v in policy['target'].items() if v is not None}
    return {**unit, 'checks':checks, 'current_policy_id':policy['id'], 'current_version':policy['version'],
            'target_state_id':policy.get('state_id'), 'shipping_authorized':False,
            'missing':[k for k in policy['target'] if not cfg.get(k)],
            'target_differences':differences(target, {k:cfg.get(k) for k in target}),
            'rerun':[k for k,c in checks.items() if c['decision'] == 'rerun'],
            'reuse_candidates':[k for k,c in checks.items() if c['decision'] == 'reuse_candidate']}
