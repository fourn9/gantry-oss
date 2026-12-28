"""Analytic geometry fixtures, independent of native CAD installations."""
import json
import unittest
from gantry.model import canonical,digest,Fault
import test_measurement_scope as fixtures


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.ScopedFixture()
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        self.source = dict(units='mm',frame='base',offset=12,thickness=1)
        self.spec = dict(version=1,independent_sources=['board'],features=[
            dict(source='part.json',projection='input.txt',feature='offset',extractor='json-pointer-v1',
                 selector='/offset',unit='mm',frame='base',precision='exact')])

    def feature(self, **extra):
        def bind(plan):
            self.f.files['part.json'] = canonical(self.source)
            self.f.files['input.txt'] = canonical(dict(v=1,units='mm',frame='base',value=12))
            self.f.check.update(source_scope=self.spec,**extra)
        self.f.scoped(bind)
        return self.f.capture(width=12)

    def row(self, st):
        row, = self.f.view(st)['items']
        return row

    def test_unchanged_projection_must_be_recomputed_and_source_pinned(self):
        self.feature()
        target = self.f.change(**{'part.json':canonical(dict(self.source,thickness=5))})
        row = self.row(target)
        self.assertEqual(row['decision'],'reusable')
        self.assertNotEqual(row['source_proof']['features'][0]['source_sha256'],
                            row['target_proof']['features'][0]['source_sha256'])
        self.assertTrue(self.f.call('replay')['matched'])

    def test_stale_derived_data_wrong_frame_and_unconfirmed_extractor_hold(self):
        self.feature()
        for changes in [dict(offset=13),dict(units='m'),dict(frame='flange')]:
            row = self.row(self.f.change(**{'part.json':canonical(dict(self.source,**changes))}))
            self.assertEqual(row['decision'],'hold')
        shifted = self.f.change(**{'part.json':canonical(dict(self.source,offset=13)),
            'input.txt':canonical(dict(v=1,units='mm',frame='base',value=13))})
        self.assertEqual(self.row(shifted)['decision'],'rerun')

    def test_first_capture_is_not_trusted_when_source_mismatches(self):
        self.source['offset']=16
        e = self.feature()
        self.assertNotEqual(e['engineering_verdict'],'pass')
        self.assertEqual(self.row(self.f.base)['decision'],'hold')

    def test_only_declared_independent_source_can_change(self):
        self.feature()
        for name,expect in [('board','reusable'),('unknown','hold')]:
            from gantry.integrations.bundle import make_bundle
            parts = make_bundle('python',name,{'pin.txt':b'pin'},[],source_revision='v3')['manifest']
            prefix = 'imports/'+name+'/'
            files = {**self.f.files,prefix+'manifest.json':canonical(parts),prefix+'payload/pin.txt':'pin'}
            source = dict(provider='python',manifest_path=prefix+'manifest.json',capture_hash=digest(parts),
                          source_revision='v3',verification='unverified',requirement_refs=[],missing=[])
            context = {**self.f.base['context'],'environment':{'python':'3','external_sources':{name:source}}}
            target = self.f.checkpoint(self.f.begin(self.f.base,['imports/']),files,context=context)['state']
            self.assertEqual(self.row(target)['decision'],expect)

    def test_only_opted_in_complete_raw_values_may_be_rejudged(self):
        self.feature(raw_thresholds=True)
        target = self.f.revise_plan(lambda p:p['checks'][0]['criteria'][0].update(max=11))
        row = self.row(target)
        self.assertEqual((row['decision'],row['status'],row['reassessment']['original_status']),
                         ('reusable','fail','pass'))
        self.assertEqual(self.f.call('get_development_state',{'state_id':target['id']})['status']['verification'],'unverified')
        altered = self.f.revise_plan(lambda p:p['checks'][0]['criteria'][0].update(unit='cm'))
        self.assertNotEqual(self.row(altered)['decision'],'reusable')

    def test_return_to_old_assembly_identifier_cannot_restore_certainty(self):
        self.feature()
        mid = self.f.change(**{'fixture.json':canonical(dict(self.f.fixture,assembly='fit2'))})
        back = self.f.checkpoint(self.f.begin(mid,['fixture.json']),self.f.files)['state']
        self.assertNotEqual(self.row(back)['decision'],'reusable')


class PlanarLoops(unittest.TestCase):
    def test_keep_coordinates_and_reject_unclosed_or_ambiguous_geometry(self):
        from gantry.feature_provenance import project
        corners = [(0,0,0),(1,0,0),(1,1,0),(0,1,0)]
        nodes = corners+[(x,y,1) for x,y,z in corners]
        faces = [(0,2,1),(0,3,2),(4,5,6),(4,6,7)]
        for i in range(4):
            j = (i+1)%4
            faces.extend([(i,j,j+4),(i,j+4,i+4)])
        mesh = ''.join('vertex %d %d %d\n'%nodes[k] for f in faces for k in f).encode()
        spec = dict(source='shape.stl',projection='xy.json',feature='loop',extractor='stl-xy-loops-v1',
                    selector=[[-1,-1,2,2]],unit='mm',frame='base',precision='exact')
        self.assertEqual(project(mesh,spec)['holes'][0]['center'],[.5,.5])
        for raw,opts in ((mesh[:-30],{}),(mesh,dict(selector=spec['selector']*2)),(mesh,dict(precision='guess'))):
            with self.assertRaises(Fault):
                project(raw,{**spec,**opts})
