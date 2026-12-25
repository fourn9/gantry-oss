"""Authorized source search and optional shared advice, never a verification input."""
from .bot_learning_basis import conditions
from .bot_learning_recall import context_basis
from .measurement_evidence import _artifact_access
from .model import canonical, digest, Fault, require
from .requirement_traceability import stale_refs


def _originals(core, actor, manifest, query, args):
    """Search paths and, only on request, small verified UTF-8 originals."""
    text = args.get('text',False)
    if text:
        require('read_artifact_batch' in actor.get('allowed_commands',['read_artifact_batch']),
                'unauthorized','Text search requires artifact read rights')
    after = args.get('after_path','')
    paths = sorted(k for k in manifest if k>after)
    matches, skipped, budget, last = [], 0, 512*1024, None
    for path in paths[:200]:
        info = manifest[path]
        item = dict(path=path,sha256=info['hash'],size=info['size'])
        if query in path.casefold():
            matches.append({**item,'match':'path'})
        elif text:
            if info['size']>65536:
                skipped += 1
            elif info['size']>budget:
                break
            else:
                budget -= info['size']
                try:
                    body = b''.join(core.store.verified_parts(info)).decode()
                except (UnicodeError,OSError,Fault):
                    skipped += 1
                else:
                    if '\0' in body:
                        skipped += 1
                    else:
                        for number,line in enumerate(body.splitlines(),1):
                            if query in line.casefold():
                                matches.append({**item,'match':'text','line':number})
                                break
        last = path
        if len(matches)>=20: break
    return matches, skipped, last if paths and last!=paths[-1] else None


def _lessons(core,s,actor,state,task,manifest,query,after,con):
    require(task['session_id']==state['session_id'] and task.get('output_state',task['state_id'])==state['id'],
            'scope_denied','Use a task on the exact selected state')
    project, _ = core._bd_project(s,actor,task['session_id'])
    bot, org = core._persistent_access(s,actor,task['bot_id'],con)
    binding = core._bd_binding(s,task['session_id'],bot['id'])
    require(org['id']==project['organization_id'] and bot['enabled'] and core._binding_access(s,actor,binding),
            'unauthorized','Only the task owner or its authorized Bot may consult organizational experience')
    basis = context_basis(s,task)
    env = s['bot_runtimes'][bot['id']]['environment_hash']
    rows = con.execute('SELECT id FROM records WHERE collection=? AND subject_id=? AND id>? ORDER BY id LIMIT 101',
                       ('organization_memories',org['id'],after)).fetchall()
    cache, found = {}, []
    budget, omitted = 48000, False
    for i,(share,) in enumerate(rows):
        if i==100 or len(found)==10:
            return org['id'],found,rows[i-1][0],omitted
        mid = s['organization_memories'][share]['memory_id']
        try:
            memory = core._learning_source(s,actor,task,mid)
            if memory.get('source')!='experience_reflection' or not memory.get('lesson'):
                continue
            source = core._continuity_state(s,actor,memory['state_id'])
            if source['session_id']!=memory['session_id'] or not _artifact_access(core,actor,con,source['snapshot']):
                continue
        except Fault:
            continue
        lesson = memory['lesson']
        if not any(query in str(x).casefold() for x in (
                memory['observation'],memory['applicability'],*memory.get('paths',[]),
                lesson.get('strategy',''),lesson.get('when_to_use',''),*lesson.get('when_not_to_use',[]),
                *lesson.get('tags',[]))):
            continue
        flags, links, _ = conditions(core,s,actor,task,memory,con,manifest,basis,env,cache)
        if stale_refs(s,memory.get('requirement_refs') or []):
            flags.append('requirement_changed_or_retracted')
        version = digest(memory)
        info = dict(id=mid,revision=version,share_id=share,kind='derived_advice',
                    use='recheck' if flags else 'consider',invalidation=flags,updates=links,
                    observation=memory['observation'],strategy=lesson.get('strategy'),
                    when_to_use=lesson.get('when_to_use'),when_not_to_use=lesson.get('when_not_to_use',[]),
                    source=dict(bot_id=memory['bot_id'],reflection_id=memory['reflection_id'],
                                created_seq=memory['created_seq'],state_id=source['id'],snapshot=source['snapshot'],
                                evidence=lesson.get('evidence',[]),inputs=memory.get('input_hashes',{}),
                                requirements=memory.get('requirement_refs',[])))
        size = len(canonical(info).encode())
        if size>48000:
            omitted = True
            continue
        if size>budget:
            return org['id'],found,rows[i-1][0],omitted
        found.append(info)
        budget -= size
    return org['id'],found,None,omitted


def search(core,s,actor,args,con):
    query = args['query'].strip().casefold()
    require(query and ('task_id' in args or 'after_share' not in args),'invalid_input','Enter a query and a valid scope')
    state = core._continuity_state(s,actor,args['state_id'])
    core._dev_session(s,actor,state['session_id'])
    require(actor.get('service_role')!='service-runner' and _artifact_access(core,actor,con,state['snapshot']),
            'unauthorized','Read an authorized engineering source')
    manifest = core._manifest(s,state['snapshot'])
    originals, skipped, path = _originals(core,actor,manifest,query,args)
    org, lessons, share, omitted = 'not_requested', [], None, False
    if 'task_id' in args:
        task = core._dev_get(s,'bot_tasks',args['task_id'])
        org, lessons, share, omitted = _lessons(core,s,actor,state,task,manifest,query,args.get('after_share',''),con)
    return dict(schema='engineering-knowledge-v1',state_id=state['id'],snapshot=state['snapshot'],
                originals=originals,lessons=lessons,organization=org,independent_verification=False,
                next_path=path,next_share=share,skipped_text=skipped,partial=bool(path or share or skipped or omitted),
                scope='Authorized path matches, optional small text and explicitly shared reflections only. '
                      'Absence is not evidence. Recheck conditions and sources on use.')
