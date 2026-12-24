"""Join a Bot's choice to its exact outputs without granting any new rights."""
from .model import require
from .requirement_traceability import stale_refs


def bind(core, s, task, decision, fx):
    if decision['verdict'] != 'select':
        return
    targets = [s['bot_tasks'][ident] for ident in decision['targets']]
    # A report, research direction or the Bot's own task is not a change set.
    candidates = [t for t in targets if t['id'] != task['id'] and t.get('change_id')]
    if not candidates:
        require(not task.get('selection_id'), 'conflict', 'Reselect explicit candidate outputs')
        return
    require(not task.get('output_state'), 'conflict',
            'Choose before integration or editing. Start another branch to compare a new choice')
    changes = []
    for target in candidates:
        change = s['dev_changes'][target['change_id']]
        require(target['status'] == 'completed' and not target.get('successor_task_id')
                and target.get('output_state') == change['head']
                and change['sharing'] in {'shared', 'integrated'}, 'conflict',
                'Select a completed task with a current shared output', task_id=target['id'])
        require(not stale_refs(s, target.get('requirement_refs', [])), 'stale_basis',
                'Selected requirements changed. Reassess the candidate')
        changes.append(dict(id=change['id'], version=change['version'], state_id=change['head']))
    require(len({c['id'] for c in changes}) == len(changes), 'invalid_input', 'Duplicate selected change')
    if task.get('selection_id'):
        decision['supersedes'] = task['selection_id']
    decision['selected_changes'] = changes
    task.update(selection_id=decision['id'], version=task['version'] + 1)
    core._dev_save(s, fx, 'bot_tasks', task)


def check(s, task, changes):
    if not task.get('selection_id'):
        return
    selection = s['bot_decisions'][task['selection_id']]
    expected = selection['selected_changes']
    requested = {item['id']: item['version'] for item in changes}
    require(len(changes) == len(expected)
            and all(requested.get(item['id']) == item['version']
                    and s['dev_changes'][item['id']]['head'] == item['state_id']
                    and s['dev_changes'][item['id']]['version'] == item['version'] for item in expected),
            'conflict', 'Integrate the selected revisions or record a new selection first',
            decision_id=selection['id'], selected_changes=expected)
    for target in selection['target_versions']:
        peer = s['bot_tasks'][target['id']]
        if peer.get('change_id') in requested:
            require(peer['version'] == target['version'] and peer.get('output_state') == target['state_id']
                    and not stale_refs(s, peer.get('requirement_refs', [])),
                    'conflict', 'Selected task changed. Reassess the candidate')


def check_submission(core, s, task):
    if not task.get('selection_id'):
        return
    if not task.get('output_state'):
        require(task['kind'] in {'plan', 'report'} and not task.get('submission_checks')
                and task.get('studio_mode') != 'assign', 'conflict',
                'The selected change has not been integrated. Integrate it before returning a delivery')
        return  # A planning or reporting task may return just a recommendation.
    receipt = task.get('integration', {})
    require(receipt.get('decision_id') == task['selection_id'], 'conflict',
            'Return the selected integration. Submit other design edits in a separate task')
    selected = s['dev_states'][receipt['state_id']]
    final = s['dev_states'][task['output_state']]
    # Evidence and unrelated files can be added after integration. Replacing
    # a selected edit (including a deletion) needs its own reviewed branch.
    overwritten = set(selected['changed_paths']).intersection(
        core._changed(s, selected['snapshot'], final['snapshot']))
    require(not overwritten, 'conflict', 'Submission replaced a selected change', paths=sorted(overwritten))
