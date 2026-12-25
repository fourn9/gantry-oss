"""Bound mechanical steps to an owner policy and a Bot's explicit decision."""
import hashlib
import json
import re

from .model import Fault, canonical, digest, require
from .project_files import read_file


def validate_policy(config):
    policy = config['work_assist']
    require(config.get('agent_loop') is True and config.get('workflow') == 'bot_development'
            and isinstance(policy, dict) and set(policy) <= {'auto_check'}, 'invalid_input',
            'Work assistance requires an explicit development action loop policy')
    if 'auto_check' in policy:
        spec = policy['auto_check']
        mapping = config.get('tool_evidence')
        require(isinstance(spec, dict) and set(spec) == {'tool', 'plan_sha256'}
                and isinstance(mapping, dict) and isinstance(spec['tool'], str) and spec['tool'] in mapping
                and isinstance(spec['plan_sha256'], str) and re.fullmatch('[0-9a-f]{64}', spec['plan_sha256']),
                'invalid_input', 'Pin a single mapped verification tool and an exact saved plan hash')


def _blocked(full):
    task = full['task']
    return (task.get('studio_mode') == 'ask' or task.get('reply_request_id') or full.get('production')
            or full.get('replan_required') or task.get('experience_check')
            or any(m['blocking'] and m['status'] != 'resolved' for m in full['messages'])
            or any(q['status'] == 'open' for q in full.get('consultations', [])))


def _receipt(action, args, reason, source):
    return {'provider': {'kind': 'guarded_progress', 'reason': reason, 'intent_hash': digest(source)},
            'output': {'action': action, 'arguments_json': canonical(args), 'rationale': reason}}


def measurement(full, config, workspace, number):
    """Issue only a first, fully mapped measurement. The verifier interprets the result."""
    policy = config.get('work_assist', {}).get('auto_check')
    task = full['task']
    request = task.get('measurement_request')
    if (not policy or number or not request or task['attempt'] != 1 or task['discussion_version']
            or task.get('output_state') or _blocked(full)):
        return None
    mapping = config['tool_evidence'][policy['tool']]
    path = mapping['plan_path']
    manifest = full['development']['manifest']
    if (request['plan'] != {'path': path, 'sha256': policy['plan_sha256']}
            or manifest.get(path, {}).get('hash') != policy['plan_sha256']
            or request['state_id'] != full['development']['state']['id']):
        return None
    # A mapped tool publishes the entire plan. Never expand a partial request.
    try:
        raw = read_file(workspace, path)
        if hashlib.sha256(raw).hexdigest() != policy['plan_sha256']:
            return None
        checks = json.loads(raw)['checks']
        if len(checks) != len(request['check_ids']) or {x['id'] for x in checks} != set(request['check_ids']):
            return None
    except (ValueError, TypeError, KeyError, RecursionError, OSError, Fault):
        return None
    return _receipt('tool', {'name': policy['tool']}, 'delegated_measurement', [task['id'], request, policy])


def guard_workspace(full, workspace):
    from .bot_execution import safe_fingerprint
    expected = digest({p: info['hash'] for p, info in full['development']['manifest'].items()})
    require(safe_fingerprint(workspace) == expected, 'stale_basis', 'Refresh the exact saved workspace')
