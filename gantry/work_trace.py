"""Causal timing without prompts or free-form logs. Ledger and worker clocks stay separate."""
from .indexed import records_for
from .model import require, uid
from .inspection import accessible

PHASES = ('edit','decide','consult','acquire','inspect','report','handoff','wait','recover')
ACTIONS = {'running':{'pause','finish','abort'},'paused':{'resume','abort'}}
STATUS = {'start':'running','resume':'running','pause':'paused','finish':'completed','abort':'aborted'}


def union(intervals):
    total = 0
    end = None
    for a,b in sorted(intervals):
        total += max(0,b-max(a,end if end is not None else a))
        end = max(end if end is not None else b,b)
    return total


def times(spans):
    active, waiting, by_phase, instants = [],[],{},[]
    opened = False
    for span in spans:
        opened |= span['status'] in ACTIONS
        for item in span['events']:
            instants.append(item['at'])
        for a,b in zip(span['events'],span['events'][1:]):
            if a['action'] not in ('start','resume'):
                continue
            interval = (a['at'],b['at'])
            (waiting if span['phase']=='wait' else active).append(interval)
            by_phase.setdefault(span['phase'],[]).append(interval)
    measured = active+waiting
    wall = max(instants)-min(instants) if measured else None
    return dict(observed_wall_ms=wall,active_union_ms=union(active) if measured else None,
                wait_only_ms=union(measured)-union(active) if measured else None,
                unknown_ms=wall-union(measured) if measured else None, open=opened,
                by_phase_ms={k:union(v) for k,v in by_phase.items()},
                scope='Explicit spans only. Open tails, time outside recorded spans and local clocks are not inferred.')


def record(core,s,actor,a,fx):
    core.allowed(actor,'record')
    state = core._continuity_state(s,actor,a['state_id'])
    change = core._dev_get(s,'dev_changes',a['change_id'])
    require(change['session_id']==state['session_id'] and (state['id']==change['base_state']
            or state.get('change_id')==change['id']),'scope_denied','Phase is outside this change')
    key = dict(state_id=state['id'],session_id=state['session_id'],subject_id=change['id'])
    action, now = a['action'],core.clock()
    def lookup(field):
        item = core._dev_get(s,'dev_work_spans',a.get(field))
        require(all(item[k]==v for k,v in key.items()),'scope_denied','Unrelated phase')
        return item
    if action=='start':
        require('phase' in a and 'span_id' not in a,'invalid_input','Name a new phase')
        if 'parent_id' in a:
            parent = lookup('parent_id')
            require(parent['status'] in ACTIONS and now>=parent['events'][0]['at'],
                    'invalid_state','The parent is closed or its start is in the future')
        span = dict(key,id=uid('span'),parent_id=a.get('parent_id'),phase=a['phase'],
                    actor=actor['id'],events=[],created_seq=s['seq']+1)
    else:
        require('span_id' in a and not {'parent_id','phase'} & a.keys(),'invalid_input','Resume by ID')
        span = lookup('span_id')
        require(actor['id']==span['actor'],'unauthorized','Only the original actor may update a phase')
        require(action in ACTIONS.get(span['status'],set()) and now>=span['events'][-1]['at'],
                'invalid_state','Invalid phase transition or clock reversal')
        if action in {'finish','abort'}:
            children = records_for(s.get('dev_work_spans',{}),'subject_id',change['id'])
            require(all(c['status'] not in ACTIONS and c['events'][-1]['at']<=now
                        for c in children if c['parent_id']==span['id']),
                    'invalid_state','Close child phases before closing their parent')
    require(len(span['events'])<255 or action in {'finish','abort'},'invalid_state','Finish and start a new span')
    span['status'] = STATUS[action]
    span['events'].append(dict(action=action,at=now))
    return core._dev_save(s,fx,'dev_work_spans',span)


def view(core,s,actor,a):
    require(('change_id' in a)!=('state_id' in a),'invalid_input','Specify one change or one candidate')
    if 'change_id' in a:
        change = core._dev_get(s,'dev_changes',a['change_id'])
        session = core._dev_session(s,actor,change['session_id'])
        states = change['checkpoints']
        spans = list(records_for(s.get('dev_work_spans',{}),'subject_id',change['id']))
    else:
        states = [a['state_id']]
        state = core._continuity_state(s,actor,states[0])
        session = core._dev_session(s,actor,state['session_id'])
        spans = list(records_for(s.get('dev_work_spans',{}),'state_id',state['id']))
    for sid in set(states) | {item['state_id'] for item in spans}:
        core._continuity_state(s,actor,sid)
    from .tool_attempts import trace
    imports, external = [],[]
    for sid in states:
        current = s['dev_states'][sid]
        external.extend(trace(core,s,actor,current))
        sources = current['context']['environment'].get('external_sources',{})
        if not isinstance(sources,dict):
            continue
        previous = {}
        if current['parents'] and 'change_id' in a:
            parent = core._continuity_state(s,actor,current['parents'][0])
            previous = parent['context']['environment'].get('external_sources',{})
        for key, row in sorted(sources.items()):
            if not isinstance(row,dict) or (isinstance(previous,dict) and previous.get(key)==row):
                continue
            imports.append(dict(state_id=sid,object_id=key, **{k:row[k] for k in
                ('provider','source_revision','job_id','native_source_id','capture_hash') if k in row}))
    ids, attempts = set(states),[]
    for e in records_for(s.get('dev_executions',{}),'session_id',session['id']):
        if e.get('input_state') not in ids:
            continue
        require(accessible(core,s,actor,e),'scope_denied','Cannot read the full change evidence')
        item = {k:e[k] for k in ('id','input_state','input_snapshot','status','attempt_id','actor','contract_id',
                'started_at','finished_at','recipe_hash','engineering_verdict','observation_step','measurement_id',
                'output_snapshot','logs_snapshot','inspection','timing_ms','report_retries') if k in e}
        step = s.get('dev_steps',{}).get(e.get('observation_step'),{})
        if step:
            core.zone_write(actor,core._dev_artifact(s,step['snapshot'])['zone'])
            row = step['observation']
            item['observation_snapshot'] = step['snapshot']
            item.update({k:row[k] for k in ('job_id','plan_path','check_id','report_sha256','plan_sha256')})
        attempts.append(item)
    calculations = [r for r in records_for(s.get('calculation_comparisons',{}),'session_id',session['id'])
                    if r['state_id'] in ids]
    calculations.sort(key=lambda r:r['created_seq'])
    spans.sort(key=lambda x:x['created_seq'])
    attempts.sort(key=lambda x:(x['started_at'],x['id']))
    offset,limit = a.get('offset',0),a.get('limit',20)
    return dict(session_id=session['id'],times=times(spans),
                attempts=attempts[offset:offset+limit],spans=spans[offset:offset+limit],
                states=states[offset:offset+limit],as_of_seq=s['seq'],
                imports=imports[offset:offset+limit],calculations=calculations[offset:offset+limit],
                external_attempts=external[offset:offset+limit],
                next_offset=offset+limit if offset+limit<max(map(len,(states,attempts,spans,imports,calculations,external))) else None,
                timing_scope='Per-attempt durations are worker-reported. They overlap Ledger spans and must not be added.')
