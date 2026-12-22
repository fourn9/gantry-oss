"""Factory records, shared by the API surfaces, CLI and MCP."""
from .contracts import register, S, I

ID = {**S, 'maxLength': 160}
NULL_ID = {**ID, 'type': ['string', 'null']}
TEXT = {**S, 'maxLength': 2000}
COUNT = {'type': 'integer', 'minimum': 0, 'maximum': 2**63 - 1}
PAGE = {'after': COUNT, 'limit': {'type':'integer', 'minimum':1, 'maximum':100}}
PROJECT = {'project_id': ID}
UNIT = {**PROJECT, 'unit': ID}


def fields(properties, required=None):
    return {'type': 'object', 'properties': properties, 'additionalProperties': False,
            'required': list(properties if required is None else required)}


def items(schema, minimum=0, maximum=64):
    return {'type':'array', 'items':schema, 'minItems':minimum, 'maxItems':maximum}


VALUES = {'type':'object', 'additionalProperties':NULL_ID}
STATION = fields({'id':ID, 'member_id':ID, 'stages':items(ID, 1),
                  'fields':{'type':'object', 'additionalProperties':ID}}, ['id','member_id','stages'])
CHECK = fields({'id':ID, 'stage':ID, 'inputs':items(ID, 1), 'requires':items(ID),
                'reuse':{'enum':['never','if_unchanged']}}, ['id','stage','inputs','reuse'])
CONDITIONS = fields({'fixture':NULL_ID, 'program':NULL_ID, 'environment':NULL_ID})
RESULT = fields({'id':ID, 'status':{'enum':['pass','fail','unknown']}, 'code':ID, 'detail':TEXT},
                ['id','status'])
register('configure_production', {**PROJECT, 'integration_id':ID, 'expected_version':COUNT,
         'target':VALUES, 'state_id':ID, 'checks':items(CHECK, 1), 'stations':items(STATION, 1),
         'threshold':{'type':'integer','minimum':2,'maximum':10000}},
         ['project_id','integration_id','expected_version','target','checks','stations'],
         'Administer versioned factory inputs, authorized equipment and required inspection checks.')
register('get_production_policy', {**PROJECT,'version':I}, PROJECT,
         'Read the declared design target and ordered inspection dependencies.')
register('get_station_work', {**UNIT,'station':ID}, [*UNIT,'station'],
         'Read the current head and outstanding requests for this authenticated station and serial.')
register('list_station_requests', {**PROJECT,'station':ID,**PAGE}, [*PROJECT,'station'],
         'Discover actionable requests for this station only. Continue past empty pages while has_more is true.')
OBSERVATION = {**UNIT, 'policy_version':I, 'station':ID, 'source_event_id':ID, 'stage':ID,
               'expected_head':NULL_ID, 'occurred_at':ID, 'process_revision':NULL_ID,
               'configuration':VALUES, 'conditions':CONDITIONS, 'touched':items(ID), 'results':items(RESULT)}
register('record_production_event', {**OBSERVATION,'note':TEXT, 'artifact_revisions':items(ID,0,10),'request_id':ID},
         OBSERVATION, 'Append one authenticated observation with a full configuration and any check receipts.')
register('get_production_unit', UNIT, UNIT, 'Inspect a serial, its actual configuration and per-check reuse evidence.')
register('production_timeline', {**UNIT,**PAGE}, UNIT, 'Read the serial history in ledger order from a cursor.')

CASE = {**UNIT,'check_id':ID}
PIN = {**CASE,'failure_id':ID,'expected_head':ID}
TASK = {'task_id':ID, 'fence':ID}
register('get_unit_investigation', {**CASE,'failure_id':ID,'reference_unit':ID}, CASE,
         'Compare an observed failure with a passing peer. Review compatible and excluded findings as leads.')
register('find_production_units', {**PROJECT,'match':VALUES, **PAGE}, [*PROJECT,'match'],
         'Filter a page of current, reported configurations. Continue until has_more is false.')
register('preview_unit_rework', {**UNIT,'expected_head':ID,'policy_version':I,'changes':VALUES,'touched':items(ID)},
         [*UNIT,'expected_head','policy_version','changes','touched'],
         'Simulate reinspection scope against one pinned serial without changing evidence.')
register('propose_unit_action', {**PIN, **TASK,'hypothesis':TEXT,'action':TEXT,'avoid':TEXT,'lesson_id':ID},
         [*PIN,'hypothesis','action'], 'Submit an investigation plan. No hardware command or confirmed cause.')
register('get_unit_action', {'action_id':ID}, ['action_id'], 'Inspect the plan, reinspection requests and confirmation.')
register('request_unit_checks', {'action_id':ID,'expected_head':ID,'stage':ID,'station':ID, **TASK},
         ['action_id','expected_head','stage','station'],
         'Ask a delegated station for currently outstanding checks at one stage. Never powers equipment.')
register('confirm_unit_resolution', {'action_id':ID,'expected_head':ID,'cause':TEXT,'resolution':TEXT,'reason':TEXT},
         ['action_id','expected_head','cause','resolution','reason'],
         'Confirm a specific repaired symptom using a later same-unit measurement. No release authority.')

PROCESS = {'process_change_id':ID}
register('propose_process_change', {**PIN, **TASK, 'state_id':ID, 'paths':items(S,1), 'recipe':ID,
         'title':TEXT,'rationale':TEXT,'acceptance':TEXT},
         [*PIN,'state_id','paths','recipe','title','rationale','acceptance'],
         'Propose prevention in the linked development session for a recurring symptom on distinct units.')
register('request_process_regression', {**PROCESS,'state_id':ID,'verdict_file':S},
         [*PROCESS,'state_id','verdict_file'], 'Create a Runner contract for the selected, shared change and approved recipe.')
register('record_process_rollout', {**PROCESS,'state_id':ID,'evaluation_id':ID,'process_revision':ID,
         'applied_at':ID,'artifact_revision':ID,'reason':TEXT},
         [*PROCESS,'state_id','evaluation_id','process_revision','applied_at','artifact_revision','reason'],
         'Human attestation of an external process update after an applicable regression. Does not deploy.')
register('get_process_change', PROCESS, PROCESS, 'Read evidence and descriptive before/after counts by actual process revision.')

register('get_production_observation', {**PROJECT,'observation_id':ID}, [*PROJECT,'observation_id'],
         'Read one original station report, its normalized configuration and any failure reference.')
