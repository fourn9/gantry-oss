"""v0.11 contracts: all surfaces share these exact schemas."""
from .contracts import register, S, I, O, A
from .candidate_guard import INPUTS, PATH

MODE = {'enum': ['record', 'suggest', 'execute']}
CAPTURE = {'type': 'object', 'properties': {'scope': S, 'missing': A},
           'required': ['scope', 'missing'], 'additionalProperties': False}
REF = {'session_id': S}
POLICY = {'mode': MODE, 'actors': A, 'write_scope': A, 'recipes': O,
          'max_executions': {'type': ['integer', 'null'], 'minimum': 0},
          'timeout_seconds': {'type': 'integer', 'minimum': 1, 'maximum': 7200},
          'max_parallel': {'type': 'integer', 'minimum': 1, 'maximum': 16}}
register('connect_development', {'title': S, 'zone': S, 'snapshot': S, 'requirements': A,
    'constraints': A, 'capture': CAPTURE, 'unverified': A, **POLICY},
    ['title', 'snapshot', 'capture', 'unverified', *POLICY])
CANDIDATE = {'type': ['object', 'null'], 'additionalProperties': False,
    'properties': {'recipe': S, 'inputs': INPUTS, 'verdict_file': PATH, 'progress_path': PATH},
    'required': ['recipe', 'inputs', 'verdict_file']}
register('configure_development', {**REF, 'version': I, 'reason': S, **POLICY, 'candidate_check': CANDIDATE},
    ['session_id', 'version', 'reason', *POLICY])
register('advance_development', {**REF, 'version': I, 'snapshot': S, 'reason': S,
    'capture': CAPTURE, 'unverified': A}, ['session_id', 'version', 'snapshot', 'reason', 'capture', 'unverified'])
register('development_state', REF)
register('mentor_context', {**REF, 'milestone_id': S}, ['session_id'])
register('signal_development', {**REF, 'kind': {'enum': ['submission', 'failure', 'dependency_changed']},
    'summary': S, 'references': A}, ['session_id', 'kind', 'summary', 'references'])
MEASUREMENT = {'type':'object', 'properties':{'plan_path':{'type':'string','minLength':1,'maxLength':512},
    'check_id':{'type':'string','minLength':1,'maxLength':160}}, 'required':['plan_path','check_id'], 'additionalProperties':False}
CONTRACT = {'title': S, 'input_snapshot': S, 'write_scope': A, 'recipe': S, 'recipe_hash': S,
    'expected_outputs': A, 'completion': {'type': 'object', 'properties': {
        'description': S, 'require_exit_zero': {'type': 'boolean'}, 'required_files': A,
        'verdict_file': S, 'measurement': MEASUREMENT}, 'required': ['description', 'require_exit_zero', 'required_files'],
        'additionalProperties': False}, 'dependencies': A, 'hypothesis': S, 'rationale': S}
from .requirement_traceability import REFS
register('mentor_propose', {'requirement_refs': REFS, **REF, 'milestone_id': S, 'input_state': S, 'evidence': A,
    'alternatives': A, 'selection_reason': S, 'contract': {'type': 'object',
    'properties': CONTRACT, 'required': list(CONTRACT), 'additionalProperties': False}},
    ['session_id', 'milestone_id', 'contract'])
register('check_execution', {'contract_id': S}, ['contract_id'])
register('start_execution', {'contract_id': S, 'version': I}, ['contract_id', 'version'])
register('observe_execution', {**REF, 'input_snapshot': S, 'tool': S, 'conditions': O,
    'hypothesis': S, 'rationale': S, 'capture': CAPTURE},
    ['session_id', 'input_snapshot', 'tool', 'conditions', 'hypothesis', 'rationale', 'capture'])
register('record_execution_step', {'execution_id': S, 'kind': {'enum': ['edit', 'tool', 'diagnosis', 'failure', 'checkpoint', 'measurement']},
    'summary': S, 'snapshot': S, 'capture': CAPTURE, 'hypothesis': S, 'rationale': S},
    ['execution_id', 'kind', 'summary', 'capture', 'hypothesis', 'rationale'])
register('finish_execution', {'execution_id': S,
    'output_snapshot': {'type':['string','object'], 'minLength':1,'additionalProperties':False,
        'properties':{'kind':{'enum':['observation','unchanged']},'step_id':S}, 'required':['kind']},
    'exit_code': {'type': 'integer'},
    'capture': CAPTURE, 'unverified': A, 'summary': S, 'hypothesis': S, 'rationale': S,
    'execution_status': {'enum': ['completed', 'failed', 'cancelled']}, 'logs_snapshot': S,
    'timing_ms': {'type':'object', 'additionalProperties':False, 'properties':{
        k:{'type':'integer','minimum':0,'maximum':2**53-1} for k in
        ('acquire','inspect','report','register','deliver')}},
    'report_retries':{'type':'integer','minimum':0,'maximum':2**31-1},
    'measurement_capture': {'type': 'object', 'properties': {
        'plan_path': {'type':'string','minLength':1,'maxLength':512},
        'check_id': {'type':'string','minLength':1,'maxLength':160}},
        'required':['plan_path','check_id'], 'additionalProperties':False}},
    ['execution_id', 'output_snapshot', 'exit_code', 'capture', 'unverified', 'summary', 'hypothesis',
     'rationale', 'execution_status'])
register('cancel_execution', {'execution_id': S, 'reason': S}, ['execution_id', 'reason'])
register('retry_contract', {'contract_id': S, 'version': I, 'reason': S}, ['contract_id', 'version', 'reason'])
register('reuse_contract', {'contract_id': S, 'version': I}, ['contract_id', 'version'])
register('invalidate_submission', {'contract_id': S, 'version': I, 'reason': S}, ['contract_id', 'version', 'reason'])
