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
        view = self.f.call('get_engineering_context',dict(state_id=target['id'],purpose='verify'))
        check, = view['measurements']
        self.assertIn('reassessment',check)
        self.assertNotIn('criterion',check['confirmed_unchanged'])
        self.assertEqual(view['measurement_outcome'],'failed_check')
        self.assertEqual(self.f.call('get_development_state',{'state_id':target['id']})['status']['verification'],'unverified')
        altered = self.f.revise_plan(lambda p:p['checks'][0]['criteria'][0].update(unit='cm'))
        self.assertNotEqual(self.row(altered)['decision'],'reusable')

    def test_submission_pins_recompute_source_feature_before_delivery(self):
        from gantry.measurement_scope import submission_pins
        self.feature()
        stale = self.f.change(**{'part.json':canonical(dict(self.source,offset=17))})
        with self.f.service.store.connect() as con:
            state = self.f.service.store.state(con)
            def pins(target):
                manifest = self.f.service._manifest(state,target['snapshot'])
                return submission_pins(self.f.service,self.f.check,{'scope_observation':self.f.trace},
                                       manifest,context=target['context'])
            self.assertIn('part.json',pins(self.f.base))
            with self.assertRaises(Fault) as ex:
                pins(stale)
            self.assertEqual(ex.exception.code,'evidence_required')

    def test_return_to_old_assembly_identifier_cannot_restore_certainty(self):
        self.feature()
        mid = self.f.change(**{'fixture.json':canonical(dict(self.f.fixture,assembly='fit2'))})
        back = self.f.checkpoint(self.f.begin(mid,['fixture.json']),self.f.files)['state']
        self.assertNotEqual(self.row(back)['decision'],'reusable')


class PlanarLoops(unittest.TestCase):
    spec = dict(source='shape.stl',projection='xy.json',feature='loop',extractor='stl-xy-loops-v1',
                selector=[[-1,-1,2,2]],unit='mm',frame='base',precision='exact')

    def mesh(self, *, opening=True, reverse=False):
        square = [(-3,-3),(4,-3),(4,4),(-3,4)]
        if opening:
            square += [(0,0),(1,0),(1,1),(0,1)]
        nodes = [(x,y,z) for z in (0,1) for x,y in square]
        n = len(square)
        sides, floor = [], []
        for i in range(4):
            j = (i+1)%4
            sides.extend([(i,j,j+n),(i,j+n,i+n)])
            if opening:
                sides.extend([(4+j,4+i,4+i+n),(4+j,4+i+n,4+j+n)])
                floor.extend([(i,i+4,j+4),(i,j+4,j)])
        if not opening:
            floor = [(0,2,1),(0,3,2)]
        faces = sides + floor + [(c+n,b+n,a+n) for a,b,c in floor]
        rows = ['solid plate']
        for tri in faces:
            rows.extend(['facet normal 0 0 0','outer loop'])
            rows.extend('vertex %d %d %d'%nodes[k] for k in (tri[::-1] if reverse else tri))
            rows.extend(['endloop','endfacet'])
        return ('\n'.join(rows)+'\nendsolid plate\n').encode()

    def test_keep_coordinates_and_reject_unclosed_or_ambiguous_geometry(self):
        from gantry.feature_provenance import project
        mesh = self.mesh()
        self.assertEqual(project(mesh,self.spec)['holes'][0]['center'],[.5,.5])
        for raw,opts in ((mesh[:-30],{}),(mesh,dict(selector=self.spec['selector']*2)),
                         (mesh,dict(precision='guess'))):
            with self.assertRaises(Fault):
                project(raw,{**self.spec,**opts})

    def test_solid_perimeter_is_not_a_bore_and_inverted_material_is_not_equivalent(self):
        from gantry.feature_provenance import project
        for reason,raw,box in [('solid',self.mesh(opening=False),[[-4,-4,5,5]]),
                               ('inverted',self.mesh(reverse=True),self.spec['selector']),
                               ('malformed',self.mesh().replace(b'endloop',b''),self.spec['selector'])]:
            with self.subTest(reason=reason), self.assertRaises(Fault):
                project(raw,dict(self.spec,selector=box))
