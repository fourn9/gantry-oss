"""Shared JSON contracts for direct engineering and embedded applications."""
from .development_contracts import MEASUREMENT
from .contracts import CONTRACTS, register, ENGINEERING_BASIS, ENGINEERING_PURPOSE
from .production_contracts import ID, NULL_ID, TEXT, PROJECT, PAGE, fields, items
from .candidate_guard import BASIS, EDITS
from .tool_attempts import ATTEMPTS

register('describe_api', {'surface':{'enum':['engineering','platform']},'operation':ID}, ['surface'],
         'List operations within the credential ceiling or retrieve a single input contract. Object access is checked separately.')
register('search_engineering_knowledge', {'state_id':ID,'task_id':ID,'query':ID,'text':{'type':'boolean'},
         'after_path':TEXT,'after_share':ID},['state_id','query'],
         'Search original paths or small UTF-8 files. A task permits separately labelled shared advice, never verification.')
register('get_engineering_context', {'state_id':ID,'baseline_state_id':ID,'purpose':ENGINEERING_PURPOSE,
         'progress_path':TEXT,'page':{'type':'string','minLength':1,'maxLength':1024},
         'with_cursor':{'type':'boolean'},'since':{'type':'string','maxLength':32768}}, ['state_id'],
         'Set purpose to plan, verify or handoff for per-measurement evidence and waits. Use next_page as page with the same purpose to continue. For full plan reads, progress_path adds bounded conditional planning advice.')
CHECK = {'state_id':ID,'recipe':ID,'recipe_hash':ID,'verdict_file':TEXT,'title':TEXT,'acceptance':TEXT,'rationale':TEXT}
register('get_engineering_work', {'state_id':ID, 'if_work_basis':BASIS}, ['state_id'],
         'Read editable inputs, exact basis and draft actions. With a pinned plan, compute common steps, conditional designs, least-cost coverage, sizing and consultation value. Requires an owner-approved candidate check.')
DRAFT = {'state_id': ID, 'work_basis': BASIS, 'rationale': TEXT}
register('prepare_engineering_candidate', {**DRAFT, 'edits': EDITS}, [*DRAFT, 'edits'],
         'Save 1–4 complete text replacements from get_engineering_work and request one offline check on the result. Never selects or approves the change.')
register('request_saved_engineering_check', DRAFT, DRAFT,
         'Ask the independent Runner to check this saved change head using its exact get_engineering_work basis. No edits.')
register('get_engineering_check_result', {'contract_id': ID, 'if_result_basis': BASIS}, ['contract_id'],
         'Read the exact proposed, pending, failed, invalid, stale or completed draft check with its evidence. Submission remains separate.')
register('request_engineering_check', {**CHECK,'engineering_basis':ENGINEERING_BASIS,'measurement':MEASUREMENT}, CHECK,
         'Propose a delegated check on an exact active state with a new verdict output. Does not launch a process.')
register('project_events', {**PROJECT, **PAGE}, PROJECT,
         'Read committed project changes in ledger order. Persist the cursor only after consumption.')
TOOL = {**PROJECT, 'source':ID, 'object_id':ID}
upload = CONTRACTS['upload_project_files']['schema']['properties']
REVISION = {**TOOL,'revision':ID,'expected_revision':NULL_ID,'summary':TEXT,
            'category':upload['category'],'files':upload['files']}
register('submit_tool_revision', {**REVISION,'job_id':ID,'attempts':ATTEMPTS}, REVISION,
         'Import a full saved source revision with expected predecessor and exact file bytes. No automatic selection.')
register('get_tool_revision', {**TOOL,'revision':ID,'job_id':ID}, TOOL,
         'Resolve an immutable customer-tool revision or its latest imported version to a project snapshot.')
INPUTS = {**PROJECT, 'inputs':items(fields({'mount':ID,'revision_id':ID,'job_id':ID},['mount','revision_id']),1,32),
          'summary':TEXT, 'freshness':{'enum':['require_latest','pinned']}}
register('compose_tool_inputs', INPUTS, INPUTS,
         'Compose saved project sources under distinct directories. Choose latest-import checking or pinned history.')
register('get_tool_inputs', {**PROJECT,'snapshot':ID}, [*PROJECT,'snapshot'],
         'Inspect the original source selection and compare it with the latest revisions imported here.')

from .work_trace import PHASES, STATUS
register('record_work_phase', {'change_id':ID,'state_id':ID,'action':{'enum':list(STATUS)},
         'phase':{'enum':list(PHASES)},'span_id':ID,'parent_id':ID},['state_id','change_id','action'],
         'Start a phase with optional parent or use its span_id to pause, resume, finish or abort.')
register('get_change_trace', {'state_id':ID,'change_id':ID,'limit':PAGE['limit'],'offset':PAGE['after']},[],
         'Read recorded intervals and observation references for exactly one change or one state.')

GOAL = fields({'id':ID,'value':ID,'unit':ID,'tolerance':ID})
CALCULATION = {'state_id':ID,'plan_path':TEXT,'check_id':ID,'recipe':ID,'goals':items(GOAL,1,16)}
OPTIONS = {**CALCULATION,'strategy':{'enum':['combined','history','formula','fresh']}}
register('get_calculation_options', OPTIONS, CALCULATION,
         'Compare goals for one declared pure calculation. Estimates are unverified and do not replace a required check.')
register('record_calculation_comparison', {**OPTIONS,'if_fingerprint':ID}, [*CALCULATION,'if_fingerprint'],
         'Recheck the exact calculation basis and save target comparisons without approval, adoption or execution.')
