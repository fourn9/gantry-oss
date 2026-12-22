"""Evidence selection for a reported fault. These leads never establish causality."""
from .model import digest, require
from .production_checks import differences
from .production_records import group_key, unit_key


def fault_result(event, check_id):
    result = next((r for r in event['results'] if r['id']==check_id and r['status']=='fail'), None)
    require(result, 'invalid_input', 'The referenced observation did not fail that check')
    return result


def fault_scope(policy, event, check_id):
    """Use both the failed check's inputs and the declared transitive prerequisites."""
    specs = {c['id']:c for c in policy['checks']}
    required, inputs = set(), set()
    stack = [check_id]
    while stack:
        k = stack.pop()
        inputs.update(specs[k]['inputs'])
        for parent in specs[k].get('requires',[]):
            if parent not in required:
                required.add(parent)
                stack.append(parent)
    return {'inputs':{k:event['configuration'].get(k) for k in sorted(inputs)},
            'upstream':{k:event['check_basis'][k]['decision'] != 'rerun' for k in sorted(required)},
            'conditions':event['conditions'], 'process_revision':event['process_revision']}


def exclusions(before, now):
    reasons = []
    for field, label in [('inputs','input'), ('conditions','condition')]:
        reasons.extend(label+':'+k for k,v in now[field].items() if not v or v != before[field].get(k))
    if not now['process_revision'] or now['process_revision'] != before['process_revision']:
        reasons.append('process_changed')
    reasons.extend('upstream:'+k for k,v in now['upstream'].items() if not v or not before['upstream'].get(k))
    return reasons


def recent_ids(con, collection, subject, limit):
    return [r[0] for r in con.execute('SELECT id FROM records WHERE collection=? AND subject_id=? '
        'ORDER BY created_seq DESC,id DESC LIMIT ?', (collection, subject, limit))]


def recalled(s, con, group, scope, failure):
    accepted, excluded = [], []
    # Filter by the actual input combination before applying the display limit.
    # Recent near misses stay visible with reasons. Always recheck the full scope.
    compatible = [key for key, in con.execute(
        "SELECT id FROM records WHERE collection='production_lessons' AND subject_id=? AND profile=? "
        "ORDER BY created_seq DESC,id DESC LIMIT 12",(group,digest(scope)))]
    recent = recent_ids(con,'production_lessons',group,12)
    for key in dict.fromkeys(compatible + recent):
        lesson = s['production_lessons'][key]
        if lesson['failure_id'] == failure['id']:
            continue
        reasons = exclusions(lesson['scope'], scope)
        if reasons:
            excluded.append({'id':key, 'unit':lesson['unit'], 'reasons':reasons})
        else:
            # Offline stations can deliver a report after the physical failure.
            accepted.append({**lesson,'available_at_report':lesson['created_seq']<failure['created_seq']})
    return {'matched_lessons':accepted[:10], 'excluded_lessons':excluded[:10],
            'lessons_truncated':len(recent)>10 or len(accepted)>10 or len(excluded)>10}


def recurring(con, policy, group):
    size = con.execute("SELECT COUNT(*) FROM records WHERE collection='production_faults' AND subject_id=?",
                       (group,)).fetchone()[0]
    return {'group_id':group, 'distinct_units':size, 'threshold':policy['threshold'],
            'recurring':size >= policy['threshold']}


def comparison(s, con, failure, check_id, reference):
    """Select a nearby valid measurement, never a transferable pass."""
    pid = failure['project_id']
    ids = ([unit_key(pid, reference)] if reference else recent_ids(con,'production_units',pid,201))
    best, rank = None, None
    for uid in ids[:200]:
        unit = s.get('production_units',{}).get(uid)
        if (not unit or unit['unit'] == failure['unit'] or unit['policy_id'] != failure['policy_id']
            or unit['conditions'] != failure['conditions'] or unit['process_revision'] != failure['process_revision']
            or unit['checks'][check_id]['decision'] != 'measured' or not all(unit['configuration'].values())):
            continue
        diff = differences(unit['configuration'], failure['configuration'])
        score = (len(diff), -unit['created_seq'])
        if rank is None or score < rank:
            rank = score
            best = {'unit':unit['unit'], 'head':unit['head'], 'differences':diff,
                    'check_id':check_id, 'receipt':unit['checks'][check_id]['receipt']}
    require(best or not reference, 'invalid_input', 'Select another unit with a comparable current pass')
    return {'comparison':best, 'peer_scan_truncated':len(ids)>200}
