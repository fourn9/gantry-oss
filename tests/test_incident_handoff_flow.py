import importlib.util
import tempfile
import unittest
from pathlib import Path


class IncidentHandoffFlowTests(unittest.TestCase):
    def test_second_member_restores_inbox_state_reproduces_and_returns_correction(self):
        entry = Path(__file__).resolve().parents[1] / "examples/incident-handoff/acceptance.py"
        spec = importlib.util.spec_from_file_location("incident_handoff_acceptance", entry)
        example = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(example)
        with tempfile.TemporaryDirectory() as temp:
            report = example.run(Path(temp) / "case", http=False)
        self.assertEqual(report["principals"], ["mechanical", "controls"])
        self.assertEqual(report["disputed_firmware"], ["fw1", "fw2"])
        self.assertEqual(report["configuration_status"], "unknown")
        self.assertEqual(report["reproduced"]["status"], "fail")
        self.assertEqual(report["corrected"]["status"], "pass")
        self.assertEqual(report["physical_validation"], "unverified")
        self.assertEqual(report["adoption"], "unadopted")
