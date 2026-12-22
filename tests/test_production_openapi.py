"""Generated client input contracts stay aligned with authenticated HTTP operations."""
import json
import unittest

from gantry.contracts import CONTRACTS
from gantry.interfaces import APP, STATION, RUNNER, SURFACES, resolve_operation
from gantry.service import Service


class OpenAPITests(unittest.TestCase):
    def test_exported_requests_match_both_surfaces_and_roles(self):
        from examples.export_openapi import describe
        for surface, allowed in SURFACES.items():
            spec = json.loads(json.dumps(describe(surface)))
            self.assertEqual(spec['openapi'],'3.1.0')
            self.assertEqual(spec['security'],[{'bearerAuth':[]}])
            self.assertEqual(len(spec['paths']),len(allowed))
            for path, item in spec['paths'].items():
                name = resolve_operation(path)
                self.assertIn(name,allowed)
                op = item['post']
                self.assertEqual(op['requestBody']['content']['application/json']['schema'],CONTRACTS[name]['schema'])
                self.assertEqual(op['parameters'][0]['required'],name not in Service.READS)
                self.assertIn('200',op['responses'])
                if surface=='platform':
                    for role, commands in [('service-platform', APP), ('service-station', STATION), ('service-runner', RUNNER)]:
                        self.assertEqual(role in op['x-service-roles'], name in commands)
        with self.assertRaises(ValueError):
            describe('commands')
