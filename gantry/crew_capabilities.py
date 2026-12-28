"""Validate a private Worker definition and report preflight facts, never commands."""
import json
from pathlib import Path

from . import project_sandbox
from .adapters import artifact_file_parts
from .bot_auto_recovery import policy
from .development import in_scope
from .model import Fault, require
from .physical_evidence import evaluate, measurement_check
from .store import Store


def validate_command(command):
    require(isinstance(command, dict) and set(command) == {'argv', 'timeout_seconds'}
            and isinstance(command['argv'], list) and command['argv']
            and all(isinstance(x, str) and '\x00' not in x for x in command['argv'])
            and Path(command['argv'][0]).is_absolute()
            and type(command['timeout_seconds']) is int and 1 <= command['timeout_seconds'] <= 7200,
            'invalid_input', 'Invalid installed tool declaration')


def validate_runtime(config):
    recovery = policy(config)
    if 'work_assist' in config:
        from .crew_progress import validate_policy
        validate_policy(config)
    tools = config.get('local_tools', {})
    mapping = config.get('tool_evidence', {})
    require(isinstance(tools, dict) and isinstance(mapping, dict)
            and set(mapping) <= set(tools), 'invalid_input', 'Map evidence only to configured local tools')
    for name, command in tools.items():
        require(isinstance(name, str) and name.strip(), 'invalid_input', 'Tool name required')
        validate_command(command)
    for item in mapping.values():
        require(config.get('agent_loop') and isinstance(item, dict) and set(item) == {'plan_path'},
                'invalid_input', 'Evidence requires an action loop and a single frozen plan path')
        Store.safe_name(item['plan_path'])
    return recovery


def _reports(client, state, path):
    manifest = state['manifest']
    if path not in manifest or manifest[path]['size'] > 1024**2:
        return []
    raw = b''.join(artifact_file_parts(client, state['state']['snapshot'], path, manifest[path]))
    try:
        plan = json.loads(raw)
        if not isinstance(plan, dict) or set(plan) != {'version','checks','components'}:
            return []
        reports = []
        for item in plan['checks']:
            check = measurement_check(plan, item['id'], path)
            evaluate(check, None, {p:manifest[p]['hash'] for p in check['inputs']})
            reports.append(check['report'])
        return reports
    except (ValueError, TypeError, KeyError, RecursionError, Fault):
        return []


def describe(client, state_id, config, scope, cache):
    """Read only the frozen plan. No test tool or model runs during review."""
    recovery = validate_runtime(config)
    runnable = publish = False
    for name, command in config.get('local_tools', {}).items():
        try:
            project_sandbox.invocation(command, Path.cwd(), config.get('tool_runtime'), config.get('sandbox'))
        except (Fault, OSError):
            continue
        runnable = True
        mapping = config.get('tool_evidence', {}).get(name)
        if not mapping:
            continue
        if 'state' not in cache:
            cache['state'] = client.call('get_development_state', {'state_id':state_id})
        path = mapping['plan_path']
        reports = cache.setdefault('reports', {})
        if path not in reports:
            reports[path] = _reports(client, cache['state'], path)
        if reports[path] and all(in_scope(p, scope) for p in reports[path]):
            publish = True
    return dict(can_read=True, can_edit=bool(scope), can_run_tools=runnable,
                can_record_evidence=publish, recovery_enabled=bool(recovery))
