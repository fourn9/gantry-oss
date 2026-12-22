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
OBSERVATION = {**UNIT, 'policy_version':I, 'station':ID, 'source_event_id':ID, 'stage':ID,
               'expected_head':NULL_ID, 'occurred_at':ID, 'process_revision':NULL_ID,
               'configuration':VALUES, 'conditions':CONDITIONS, 'touched':items(ID), 'results':items(RESULT)}
register('record_production_event', {**OBSERVATION,'note':TEXT, 'artifact_revisions':items(ID,0,10)},
         OBSERVATION, 'Append one authenticated observation with a full configuration and any check receipts.')
register('get_production_unit', UNIT, UNIT, 'Inspect a serial, its actual configuration and per-check reuse evidence.')
register('production_timeline', {**UNIT,**PAGE}, UNIT, 'Read the serial history in ledger order from a cursor.')
