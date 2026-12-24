"""Explicit, same-revision scalar handoffs, independent of the chosen model."""
import hashlib
import json

from .connection_policy import clean_bytes
from .contracts import S, validate
from .development import in_scope
from .evidence_extract import checked_document, scalar_at
from .model import canonical, digest, require
from .project_files import read_file, write_file

REF = {'type':'object', 'properties':{'action_id':S, 'field':S},
       'required':['action_id','field'], 'additionalProperties':False}
PUBLISH = {'type':['array','null'], 'items':REF, 'maxItems':8}
APPLY = {'type':'object', 'properties':{**REF['properties'], 'path':S,
         'pointer':{'type':'string','maxLength':512}, 'unit':S, 'frame':S, 'time_basis':S},
         'required':['action_id','field','path','pointer'], 'additionalProperties':False}
MAX_BYTES = 1024 * 1024


def _entry(action, field):
    view = action['details'].get('result')
    require(isinstance(view,dict) and view.get('extractor') == 'saved-json-pointer/v1',
            'evidence_required', 'Select an extracted JSON observation')
    selected = next((f for f in view['fields'] if f['name'] == field), None)
    require(selected and selected.get('classification') == 'declared' and selected.get('value') is not None,
            'evidence_required', 'Select one captured scalar, not a missing field')
    entry = {'action_id':action['id'], 'task_id':action['task_id'], 'attempt':action['attempt'],
        'field':field, 'view_id':view['id'], 'state_id':view['state_id'],
        'source':view['sources'][selected['source_index']],
        **{k:selected[k] for k in ('value','unit','frame','time_basis') if k in selected}}
    require(len(canonical(entry).encode()) <= 2048, 'invalid_input', 'Transfer needs a bounded scalar')
    return entry


def _check_bytes(entry, raw):
    source = entry['source']
    require(hashlib.sha256(raw).hexdigest() == source['sha256'], 'evidence_required', 'Observation source changed')
    locator = source['locator']
    actual = scalar_at(checked_document(raw, transfer=True), '' if locator == 'whole-document' else locator)
    require(canonical(actual) == canonical(entry['value']), 'evidence_required', 'Value does not match the saved source')
    return actual


def publish(core, s, actor, task, report, con):
    refs = report.get('observation_refs') or []
    if not refs:
        return
    require(report['status']=='completed' and not task.get('experience_check') and not report['integrate_changes'],
            'scope_denied', 'Share observations only in a completed public work report')
    require(len({(r['action_id'], r['field']) for r in refs}) == len(refs), 'invalid_input', 'Duplicate observation')
    state = core._continuity_state(s, actor, task.get('output_state',task['state_id']))
    manifest = core._manifest(s, state['snapshot'])
    entries = []
    for ref in refs:
        action = core._dev_get(s, 'bot_actions', ref['action_id'])
        require(action['task_id'] == task['id'] and action['kind'] == 'extract_evidence'
                and action['principal_id'] == actor['id'] and action['attempt'] == task['attempt']
                and action['input_state'] == state['id'], 'evidence_required',
                'Use observation_refs only for your own extraction on this attempt and final state. '
                'For a delegated test cite verification_task_id without observation_refs')
        result = action['details'].get('result')
        require(isinstance(result, dict) and isinstance(result.get('id'), str),
                'evidence_required', 'Expected a saved evidence view')
        view = core._dev_get(s, 'evidence_views', result['id'])
        event = con.execute("SELECT COALESCE(json_extract(body,'$.value.payload.command'),"
            "json_extract(body,'$.payload.command')), COALESCE(json_extract(body,'$.value.event_id'),"
            "json_extract(body,'$.event_id')) FROM events WHERE seq=?", (view['created_seq'],)).fetchone()
        require(event and event[0] == 'extract_json_evidence' and event[1] == result.get('event_id')
                and view['state_id'] == state['id'] and view['actor_id'] == actor['id']
                and view['created_seq'] >= task['created_seq']
                and digest({**view,'event_id':event[1],'seq':view['created_seq']}) == digest(result),
                'evidence_required', 'Observation and saved extraction differ')
        entry = _entry(action, ref['field'])
        source = entry['source']
        info = manifest.get(source['path'])
        require(source['revision_id'] == state['snapshot'] and info and info['size'] <= MAX_BYTES,
                'evidence_required', 'Use the saved task snapshot')
        _check_bytes(entry, b''.join(core.store.verified_parts(info)))
        entries.append(entry)
    task['shared_observations'] = entries


def response_report(s, question):
    if not question.get('answer_id') or question['status'] not in ('answered', 'resolved'):
        return None
    child = s['bot_tasks'][question['response_task_id']]
    answer = s['bot_task_messages'][question['answer_id']]
    if (answer['kind'] != 'answer' or answer.get('reply_to') != question['id']
            or child['session_id'] != question['session_id'] or child['status'] != 'completed'
            or child['id'] not in answer['evidence'] or not child['reports']):
        return None
    index = len(child['reports'])-1
    last = child['reports'][index]
    if last['report']['status'] != 'completed' or last['principal_id'] != answer['principal_id']:
        return None
    return {'task_id':child['id'], 'report_seq':last['seq'], 'state_id':last['state_id'],
            'evidence_id':answer['id'], 'report_sha256':digest(last),
            'request':{'task_id':child['id'], 'pointer':f'/task/reports/{index}/report'},
            'observations':child.get('shared_observations', [])}


def _available(full):
    for question in full.get('consultations', []):
        if (question['status'] == 'resolved' and question.get('answer_id')
                and question['answer_id'] in question.get('resolution', {}).get('evidence', [])):
            yield from question.get('response_report', {}).get('observations', [])
    for child in full.get('children', []):
        if child['status'] == 'completed':
            yield from child.get('shared_observations', [])


def apply(full, workspace, args):
    validate(args, APPLY)
    path = args['path']
    task = full['task']
    require(in_scope(path, task['write_scope']) and task.get('studio_mode') != 'ask',
            'scope_denied', 'Target is outside the current assignment')
    entry = next((e for e in _available(full) if e['action_id']==args['action_id'] and e['field']==args['field']),None)
    current = full['development']['state']
    require(entry and entry['state_id'] == current['id'] and entry['source']['revision_id'] == current['snapshot'],
            'evidence_required', 'Choose a completed same-state child or resolve the question citing its answer ID first')
    require(all(args.get(k)==entry.get(k) for k in ('unit','frame','time_basis')),
            'evidence_required', 'Match the recorded units, frame and time basis. No implicit conversion')
    manifest = full['development']['manifest']
    source = entry['source']['path']
    require(path in manifest and source in manifest and path != source and
            max(manifest[path]['size'], manifest[source]['size']) <= MAX_BYTES, 'invalid_input',
            'Use two distinct saved JSON files of at most 1 MiB each')
    value = _check_bytes(entry, read_file(workspace,source))
    raw = read_file(workspace,path)
    expected = manifest[path]['hash']
    require(hashlib.sha256(raw).hexdigest()==expected, 'evidence_required', 'Destination changed since the snapshot')
    document = checked_document(raw, transfer=True)
    pointer = args['pointer']
    previous = scalar_at(document,pointer)
    require(previous is not None and (type(previous) == type(value) or
            {type(previous),type(value)} <= {int,float}), 'invalid_input', 'Existing compatible scalar required')
    receipt = {'source_state_id':entry['state_id'], 'source_view_id':entry['view_id'], 'source_action_id':entry['action_id'],
               'source':entry['source'], 'field':entry['field'], 'path':path, 'pointer':pointer, 'before_hash':expected}
    if canonical(value) == canonical(previous):
        return {**receipt, 'changed':False,'hash':expected}
    if pointer:
        parent = document
        parts = [k.replace('~1','/').replace('~0','~') for k in pointer[1:].split('/')]
        for k in parts[:-1]:
            parent = parent[int(k)] if isinstance(parent,list) else parent[k]
        parent[int(parts[-1]) if isinstance(parent,list) else parts[-1]] = value
    else:
        document = value
    data = clean_bytes((json.dumps(document,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode())
    require(len(data) <= MAX_BYTES, 'invalid_input', 'Result exceeds transfer limit')
    write_file(workspace,path,data,expected)
    return {**receipt, 'changed':True,'hash':hashlib.sha256(data).hexdigest()}
