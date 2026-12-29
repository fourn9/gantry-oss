"""Exercise the documented camera handoff with the same local checks as a user."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from gantry.project_sandbox import backend


ROOT = Path(__file__).resolve().parents[1]


class CameraExample(unittest.TestCase):
    @unittest.skipIf(backend() == 'unavailable', 'sandbox missing')
    def test_design_and_control_are_checked_together_without_adoption(self):
        with tempfile.TemporaryDirectory() as scratch:
            result = subprocess.run(
                [sys.executable, '-B', 'examples/gantry_camera.py'],
                cwd=ROOT, env={**os.environ, 'PYTHONPATH': '.', 'TMPDIR': scratch},
                capture_output=True, text=True, timeout=90,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(list(Path(scratch).glob('gantry-camera-*')), [])
        report = json.loads(result.stdout)
        rows = report['stages']
        self.assertEqual(
            [(r['stage'], r['inward_mm'], r['offset_mm'], r['x_mm'],
              r['status'], r['exit_code']) for r in rows],
            [('saved', 0, 26, 20, 'completed', 0),
             ('mount-only', 2, 26, 22, 'failed', 1),
             ('paired', 2, 24, 20, 'completed', 0)],
        )
        for key in ('state_id', 'input_hash', 'receipt_id'):
            self.assertEqual(len({r[key] for r in rows}), 3, key)
        for row in rows:
            self.assertEqual(row['scope'], 'command_exit_only')
            self.assertFalse(row['verified'])
            self.assertFalse(row['formal_adoption'])
        self.assertTrue(report['stale_request_rejected'])
        self.assertEqual(report['tests_used'], 3)
