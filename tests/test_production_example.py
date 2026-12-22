"""Exercise the same public SDK paths used by the documented example."""
import unittest


class Demo(unittest.TestCase):
    def test_preview_prints_path_only_and_cleanup_removes_disposable_credential(self):
        from pathlib import Path
        import tempfile
        from examples.production_loop import preview_details
        with tempfile.TemporaryDirectory() as tmp:
            details = preview_details(Path(tmp),'http://127.0.0.1:8888','example-only-secret','project_demo')
            self.assertEqual(details['studio'],'http://127.0.0.1:8888/#production/project_demo')
            token = Path(details['token_file'])
            self.assertNotIn('example-only-secret',str(details))
            self.assertEqual(token.read_text().strip(),'example-only-secret')
            self.assertEqual(token.stat().st_mode & 0o777,0o600)
            with self.assertRaises(FileExistsError):
                preview_details(Path(tmp),'http://127.0.0.1:8888','other','project_demo')
        self.assertFalse(token.exists())

    def test_manufacturing_loop(self):
        from examples.production_loop import exercise
        result = exercise()
        self.assertEqual(result['prior_unit'],'012')
        self.assertEqual(result['peer_differences'],{'configuration':{'before':'1.5','after':'1.4'}})
        self.assertEqual(set(result['reuse_candidates']),{'dimensions','power','optics'})
        self.assertEqual(set(result['rerun']),{'detect','image','fusion','outgoing'})
        self.assertEqual(result['matching_units'],['037'])
        self.assertEqual(result['affected_units'],3)
        self.assertEqual(result['regression'],'pass')
        self.assertEqual(result['baseline_regression'],'fail')
        self.assertEqual(result['runner'],'test-runner')
        self.assertEqual(result['input_versions'],{'mechanical':'m12','electrical':'e3','software':'r1'})
        self.assertTrue(result['inputs_current'])
        self.assertFalse(result['deployed_by_gantry'])
        self.assertEqual(result['after']['observed_units'],3)
        self.assertEqual(result['after']['unknown_units'],1)
        self.assertEqual(result['after']['recurring_units'],1)
        self.assertEqual(result['adoption'],'unadopted')
        self.assertTrue(result['replay'])
