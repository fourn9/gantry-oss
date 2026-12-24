"""Reference delivery must not silently round a calibration or a neighbouring value."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from gantry.crew_transfer import apply
from gantry.model import Fault


class DecimalHandoff(unittest.TestCase):
    def transfer(self, src, target, refused):
        with TemporaryDirectory() as root:
            data = {'source.json':src, 'target.json':target}
            manifest = {}
            for path, value in data.items():
                (Path(root)/path).write_bytes(value)
                manifest[path] = {'size':len(value), 'hash':hashlib.sha256(value).hexdigest()}
            source = {'path':'source.json', 'locator':'/calibration', 'revision_id':'rev1',
                      'sha256':manifest['source.json']['hash']}
            link = {'action_id':'act', 'field':'x', 'unit':'mm'}
            entry = {**link, 'value':json.loads(src)['calibration'], 'source':source,
                     'view_id':'view', 'state_id':'s1'}
            full = {'task':{'write_scope':['target.json']},'children':[
                {'status':'completed','shared_observations':[entry]}],
                'development':{'state':{'id':'s1', 'snapshot':'rev1'}, 'manifest':manifest}}
            args = {**link, 'pointer':'/sensor/0/x', 'path':'target.json'}
            if refused:
                with self.assertRaises(Fault) as err:
                    apply(full, root, args)
                self.assertEqual(err.exception.code, 'invalid_input')
                self.assertEqual((Path(root)/'target.json').read_bytes(), target)
            else:
                self.assertTrue(apply(full, root, args)['changed'])
                self.assertEqual(json.loads((Path(root)/'target.json').read_bytes()),
                                 {'sensor':[{'x':-12.807145}], 'gain':0.015})
            self.assertEqual((Path(root)/'source.json').read_bytes(), src)

    def test_unrepresentable_readings_cannot_turn_into_different_measurements(self):
        for val in [b'0.10000000000000000001', b'1e-600', b'9007199254740993.0', b'-0']:
            with self.subTest(value=val):
                self.transfer(b'{"calibration":'+val+b'}', b'{"sensor":[{"x":3}]}', True)

    def test_avoid_rewriting_unrelated_numbers_or_unpaired_unicode(self):
        for val in [b'0.0000000000000001234567890123456789', b'1e500', b'"\\ud800"']:
            with self.subTest(value=val):
                self.transfer(b'{"calibration":1}', b'{"sensor":[{"x":3}],"gain":'+val+b'}', True)

    def test_exact_scientific_notation_survives_delivery(self):
        self.transfer(b'{"calibration":-1.28071450e1}', b'{"sensor":[{"x":0}],"gain":1.5e-2}', False)
