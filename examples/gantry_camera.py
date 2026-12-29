"""Check a camera mount and control offset in a disposable Gantry project.

The edits are scripted. The project MCP handlers, sandbox and receipts are real.
This one-axis arithmetic example uses no model, CAD engine or robot.
"""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from gantry.model import Fault
from gantry.project_connect import Project, connect
from gantry.project_mcp import dispatch
from gantry.project_sandbox import backend


EDITABLE = ['control.json', 'mount.json']
PROBE = """import json
from pathlib import Path

shift = json.loads(Path('mount.json').read_text())['inward_mm']
offset = json.loads(Path('control.json').read_text())['offset_mm']
actual_camera_x = 26 - shift
target_x = 20
estimated_x = target_x - actual_camera_x + offset
print(json.dumps({'inward_mm': shift, 'offset_mm': offset, 'x_mm': estimated_x}))
raise SystemExit(0 if estimated_x == target_x else 1)
"""


def run():
    if backend() == 'unavailable':
        raise RuntimeError('This example needs a supported Gantry command sandbox.')
    with TemporaryDirectory(prefix='gantry-camera-') as scratch:
        root = Path(scratch).resolve()
        (root / 'mount.json').write_text('{"inward_mm": 0}\n', encoding='utf-8')
        (root / 'control.json').write_text('{"offset_mm": 26}\n', encoding='utf-8')
        (root / 'probe.py').write_text(PROBE, encoding='utf-8')

        # Only confirm this temporary fixture. The test itself stays read-only.
        command = {'probe': {'argv': [str(Path(sys.executable).resolve()), '-I', '-B', 'probe.py'],
                             'timeout_seconds': 15}}

        def fixture_only(plan):
            return (Path(plan['project']) == root and plan['client'] == 'generic'
                    and plan['commands'] == command and plan['write_paths'] == EDITABLE
                    and set(plan['read_paths']) == {*EDITABLE, 'probe.py'})

        connect(root, client='generic', paths=[*EDITABLE, 'probe.py'], write_paths=EDITABLE,
                commands=command, confirm=fixture_only)
        return replay(Project(root))


def replay(project):
    def request(key):
        current = dispatch(project, 'project_work', {'paths': EDITABLE})
        return {'paths': EDITABLE, 'work_basis': current['work_basis'], 'command': 'probe',
                'rationale': 'Keep the reference point at X = 20 mm', 'request_id': key}

    def check(stage, args, edits=None):
        if edits:
            result = dispatch(project, 'project_prepare_candidate', {**args, 'edits': edits})
        else:
            result = dispatch(project, 'project_check_saved', args)
        receipt = result['check']
        if receipt['status'] == 'incomplete' or receipt['truncated']:
            raise RuntimeError('The sandbox did not return a complete observation.')
        return {'stage': stage, **json.loads(receipt['output']),
                **{k: result[k] for k in ('state_id', 'verified', 'formal_adoption')},
                **{k: receipt[k] for k in ('receipt_id', 'status', 'exit_code', 'scope',
                                          'sandbox', 'input_hash', 'output_hash')}}

    saved = check('saved', request('original'))
    before_move = request('move')
    moved = check('mount-only', before_move, [
        {'path': 'mount.json', 'content': '{"inward_mm": 2}\n'},
    ])

    # A second agent still working on the original revision must refresh first.
    try:
        dispatch(project, 'project_check_saved', {**before_move, 'request_id': 'stale-check'})
    except Fault as error:
        if error.code != 'stale_basis':
            raise
    else:
        raise RuntimeError('The stale request was unexpectedly accepted.')

    paired = check('paired', request('correct-offset'), [
        {'path': 'control.json', 'content': '{"offset_mm": 24}\n'},
    ])
    return {'stages': [saved, moved, paired], 'stale_request_rejected': True,
            'tests_used': project.context()['connection']['tests_used']}


if __name__ == '__main__':
    print(json.dumps(run(), indent=2))
