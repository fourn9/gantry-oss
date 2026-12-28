"""Compare external measurements with frozen criteria, never certify physics."""
import math
import re
from .model import canonical, require
from .store import Store


def validate_measurement_recipe(recipe):
    """Check the same approved definition at launch and in the Core ledger."""
    cfg = recipe.get('measurement') if isinstance(recipe, dict) else None
    fields = {'plan_path', 'plan_sha256', 'check_id', 'runtime_files', 'input_coverage'}
    require(isinstance(cfg, dict) and set(cfg) == fields
            and len(Store.safe_name(cfg['plan_path'])) <= 512
            and isinstance(cfg['check_id'], str) and 0 < len(cfg['check_id']) <= 160
            and isinstance(cfg['plan_sha256'], str) and re.fullmatch('[0-9a-f]{64}', cfg['plan_sha256']),
            'measurement_mapping_invalid', 'Pin one check in a versioned measurement plan')
    runtime = cfg['runtime_files']
    argv = recipe.get('argv')
    require(isinstance(argv, list) and argv and isinstance(argv[0], str)
            and isinstance(runtime, dict) and 1 <= len(runtime) <= 100 and argv[0] in runtime
            and all(isinstance(p, str) and p.startswith('/') and '\x00' not in p and len(p) <= 4096
                    and isinstance(h, str) and re.fullmatch('[0-9a-f]{64}', h) for p, h in runtime.items())
            and cfg['input_coverage'] in ('declared_complete', 'partial'), 'runtime_binding_missing',
            'Pin absolute runtime files including argv[0] and declare input coverage')
    require(len(canonical(recipe).encode()) <= 131072, 'measurement_mapping_invalid', 'Measurement recipe exceeds 128 KiB')
    return cfg


def measurement_check(plan, check_id, plan_path):
    """Select a physical-plan check and verify the declared component input scope."""
    require(isinstance(plan, dict) and type(plan.get('version')) is int and plan['version'] == 1
            and isinstance(plan.get('checks'), list) and 1 <= len(plan['checks']) <= 100,
            'measurement_plan_invalid', 'Bounded physical plan v1 required')
    selected = [c for c in plan['checks'] if isinstance(c, dict) and c.get('id') == check_id]
    require(len(selected) == 1, 'measurement_plan_invalid', 'Check ID must select one physical-plan check')
    check = selected[0]
    inputs = check.get('inputs')
    require(isinstance(inputs, list) and 1 <= len(inputs) <= 100
            and all(len(Store.safe_name(p)) <= 512 for p in inputs)
            and len(set(inputs)) == len(inputs) and plan_path not in inputs,
            'measurement_inputs_invalid', 'Declare distinct measurement inputs separate from the plan')
    report = Store.safe_name(check.get('report'))
    require(len(report) <= 512 and report not in [plan_path, *inputs], 'report_not_declared',
            'Report must be separate from measurement inputs')
    components = plan.get('components')
    require(isinstance(components, list) and 1 <= len(components) <= 100
            and all(isinstance(c, dict) and isinstance(c.get('id'), str) and c['id'] for c in components),
            'measurement_plan_invalid', 'Declare the measured components')
    paths = {c['id']: c.get('paths') for c in components}
    references = check.get('components')
    input_paths = set(inputs)
    require(len(paths) == len(components) and isinstance(references, list) and 1 <= len(references) <= 100
            and all(isinstance(ref, str) and isinstance(paths.get(ref), list) and 1 <= len(paths[ref]) <= 100
                    and all(isinstance(p, str) and p in input_paths for p in paths[ref]) for ref in references),
            'component_inputs_incomplete', 'Include every selected component file in the measurement inputs')
    return check


def scoped_measurement_plan(plan, check):
    """Materialize the entire plan visible to a single-check operation."""
    if 'runner_plan_scope' not in plan:
        return None
    require(plan['runner_plan_scope'] == 'check', 'measurement_plan_invalid', 'Unknown Runner plan scope')
    components = [component for component in plan['components'] if component['id'] in check['components']]
    return {**plan, 'checks': [check], 'components': components}


def finite(value):
    return type(value) in (float,int) and math.isfinite(value)


def evaluate(check, report, hashes):
    criteria=check.get('criteria')
    require(isinstance(criteria,list) and 1<=len(criteria)<=100,'invalid_input','Nonempty bounded criteria required')
    seen=set()
    for c in criteria:
        require(isinstance(c,dict) and set(c)<={'metric','unit','min','max'}
                and isinstance(c.get('metric'),str) and c['metric'] and c['metric'] not in seen
                and isinstance(c.get('unit'),str) and c['unit'] and ('min' in c or 'max' in c)
                and all(finite(c[k]) for k in ('min','max') if k in c)
                and (not {'min','max'}<=set(c) or c['min']<=c['max']),
                'invalid_input','Distinct metrics with finite ordered limits and units required')
        seen.add(c['metric'])
    require(isinstance(check.get('inputs'),list) and check['inputs'] and all(isinstance(p,str) for p in check['inputs']) and set(check['inputs'])<=set(hashes),
            'invalid_input','Check inputs must exist in candidate')
    for key in ('conditions','evaluator','environment'):
        require(isinstance(check.get(key),dict) and check[key],'invalid_input','Explicit '+key+' required')
    require(set(check['evaluator'])=={'name','version'} and all(isinstance(v,str) and v for v in check['evaluator'].values()),
            'invalid_input','Evaluator name and version required')
    expected={p:hashes[p] for p in check['inputs']}
    reasons=[]; rows=[]
    if not isinstance(report,dict): reasons.append('report_missing_or_invalid'); report={}
    if check.get('requirement_refs') and report.get('requirement_refs') != check['requirement_refs']:
        reasons.append('requirement_refs_mismatch')
    if report.get('status')!='completed':reasons.append('execution_not_completed')
    for key,value in [('inputs',expected),('conditions',check['conditions']),('evaluator',check['evaluator']),('environment',check['environment'])]:
        if report.get(key)!=value:reasons.append(key+'_mismatch')
    if not isinstance(report.get('limitations'),list) or not all(isinstance(v,str) for v in report.get('limitations',[])):
        reasons.append('limitations_not_declared')
    bound = not reasons
    measurements=report.get('measurements',{})
    for c in criteria:
        m=measurements.get(c['metric']) if isinstance(measurements,dict) else None
        valid=isinstance(m,dict) and finite(m.get('value')) and m.get('unit')==c['unit']
        passed=valid and ('min' not in c or m['value']>=c['min']) and ('max' not in c or m['value']<=c['max'])
        if not valid:reasons.append('missing_or_invalid_measurement:'+c['metric'])
        rows.append({'criterion':c,'observation':m if valid else None,'status':'pass' if passed else 'fail' if valid else 'unknown'})
    # A missing metric cannot cancel an observed violation. Do not attribute a
    # number to an unbound procedure, environment or set of inputs.
    status='fail' if bound and any(r['status']=='fail' for r in rows) else 'unknown' if reasons else 'pass'
    return {'status':status,'reasons':reasons,'comparisons':rows,'inputs':expected,
            'conditions':check['conditions'],'evaluator':check['evaluator'],'environment':check['environment'],
            'limitations':report.get('limitations',[]),
            'provenance':'Submitted external measurements; thresholds checked, physical model not certified'}
