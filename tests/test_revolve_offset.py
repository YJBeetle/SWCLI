"""Portable regressions for the private offset rectangle and evidence route."""

import importlib.util
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest import mock

import test_revolve as base
from swcli.hosts import windows_revolves as worker
from swcli.hosts.windows_rectangle_profiles import observe_rectangle_profile
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import OperationResultInvalid, operation_result_schema, validate_operation_result
from swcli.revolve_geometry import (
    OFFSET_RECTANGLE_AXIS_MM, OFFSET_RECTANGLE_BOUNDS_MM, OFFSET_RECTANGLE_POINTS_MM,
    STANDARD_REVOLVE_FRAMES, offset_rectangle_expectation, verify_sector_metrics,
)

CI = Path(__file__).resolve().parents[1] / "scripts" / "ci"
sys.path.insert(0,str(CI))
from gate_support import revolve_offset as gate
from gate_support.revolve_direction import Evidence

spec=importlib.util.spec_from_file_location("offset_revolve_entry", CI/"verify-revolve-partial-next.py")
entry=importlib.util.module_from_spec(spec)
spec.loader.exec_module(entry)


def line(start, end, *, construction=False):
    def point(xy):
        return NS(X=xy[0]/1000,Y=xy[1]/1000,Z=0)
    return NS(ConstructionGeometry=construction,GetType=0,
              GetStartPoint2=point(start),GetEndPoint2=point(end))


def offset_sketch():
    corners=((2,-5),(12,-5),(12,15),(2,15))
    outer=[line(start,end) for start,end in zip(corners,(*corners[1:],corners[0]))]
    diagonals=[line(corners[a],corners[b],construction=True) for a,b in ((0,2),(1,3))]
    axis=line((0,-5),(0,15),construction=True)
    return NS(Is3D=False,ModelToSketchTransform=NS(ArrayData=STANDARD_REVOLVE_FRAMES["front"]),
              GetSketchSegments=[*outer,*diagonals,axis]),axis


class OffsetProfileTests(unittest.TestCase):
    def test_annular_sector_oracle_has_inner_wall_and_signed_centroid(self):
        actual = offset_rectangle_expectation()
        verify_sector_metrics(actual,gate.reference_metrics())
        self.assertAlmostEqual(actual["volume_mm3"],2932.1531433504737)
        self.assertAlmostEqual(actual["surface_area_mm2"],1279.645943005142)
        self.assertGreater(actual["centroid_mm"]["x"],3)
        self.assertLess(actual["centroid_mm"]["z"],-5)

    def test_uniquely_binds_native_centerline_over_diagonals_and_profile_edges(self):
        sketch,axis=offset_sketch()
        original=list(sketch.GetSketchSegments)
        sketch.GetSketchSegments.reverse()
        self.assertIs(worker.observe_offset_rectangle_axis(sketch,observe_rectangle_profile(sketch)),axis)
        for malformed in (original[:-1],
                          [*original[:-1],line((1,-5),(1,15),construction=True)],
                          [*original[:-1],line((0,15),(0,-5),construction=True)],
                          [*original[:-2],axis,axis],
                          [*original[:-3],original[-2],original[-2],axis],
                          [*original[:-1],line((0,-5),(0,15))]):
            sketch.GetSketchSegments=malformed
            with self.subTest(malformed=malformed),self.assertRaises((ValueError,worker._FeatureError)):
                worker.observe_offset_rectangle_axis(sketch,observe_rectangle_profile(sketch))

    def test_public_intent_accepts_only_the_frozen_offset_combination(self):
        from jsonschema import Draft202012Validator

        values=dict(base.VALUES,angle_deg=120,expected_profile_mm=list(OFFSET_RECTANGLE_BOUNDS_MM),
                    axis_mm=list(OFFSET_RECTANGLE_AXIS_MM))
        schema=Draft202012Validator(OPERATION_CATALOG['feature.revolve'].parameters)
        self.assertTrue(schema.is_valid(values))
        validate_operation_request('feature.revolve',values,document_id='d-ab12cd',expected_update_stamp=1)
        for changed in (dict(values,angle_deg=90),dict(values,angle_deg=360),
                        dict(values,expected_profile_mm=[2,-5,13,15]),
                        dict(values,axis_mm=[1,-5,1,15]),dict(values,axis_mm=[0,15,0,-5])):
            self.assertFalse(schema.is_valid(changed))
            with self.assertRaises(ValueError):
                validate_operation_request('feature.revolve',changed,document_id='d-ab12cd',expected_update_stamp=1)

    def test_success_receipt_requires_front_identity_constructed_axis_and_annular_metrics(self):
        from jsonschema import Draft202012Validator
        from test_result_schemas import DOCUMENT
        from test_windows_features import DIAGNOSTICS

        values=dict(base.VALUES,angle_deg=120,expected_profile_mm=list(OFFSET_RECTANGLE_BOUNDS_MM),
                    axis_mm=list(OFFSET_RECTANGLE_AXIS_MM))
        result=dict(ok=True,action='feature.revolve',**values,document=DOCUMENT,diagnostics=DIAGNOSTICS,
                    mutation=dict(attempted=True,creation_returned=True,may_have_changed=True),cleanup_errors=[],
                    feature=dict(name='Revolve',type='Revolution',feature_id='f-ab12cd'),
                    definition=dict(cleanup_errors=[],angle_rad=math.radians(120),reverse=False,kind=0,boss=True,
                                    thin=False,merge=True,axis_type=10,contour_count=0,axis_matches=True,
                                    axis_points_mm=[list(point) for point in OFFSET_RECTANGLE_POINTS_MM]),
                    model_to_sketch_transform=list(STANDARD_REVOLVE_FRAMES['front']),
                    metrics=gate.reference_metrics(),expected_metrics=gate.reference_metrics(),verified=True,
                    standard_front_plane_verified=True,construction_axis_verified=True)
        shape=Draft202012Validator(operation_result_schema('feature.revolve'))
        self.assertTrue(shape.is_valid(result))
        validate_operation_result('feature.revolve',result)
        missing=dict(result)
        missing.pop('construction_axis_verified')
        for scope_changed in (missing,dict(result,construction_axis_verified=False),dict(result,angle_deg=90),
                              dict(result,expected_profile_mm=[0,-5,10,15]),dict(result,axis_mm=[1,-5,1,15]),
                              dict(result,model_to_sketch_transform=list(STANDARD_REVOLVE_FRAMES['top']))):
            self.assertFalse(shape.is_valid(scope_changed),scope_changed)
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result('feature.revolve',scope_changed)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result('feature.revolve',dict(result,metrics=dict(result['metrics'],volume_mm3=2000)))


class OffsetCandidateTests(unittest.TestCase):
    setUp=base.CandidateTests.setUp

    def arguments(self):
        return dict(app=self.app,document=self.document,sketch_feature=self.sketch_feature)

    def preflight(self):
        return worker.preflight_120_revolve_windows(**self.arguments(),expected_profile_mm=OFFSET_RECTANGLE_BOUNDS_MM,
                                                    axis_mm=OFFSET_RECTANGLE_AXIS_MM,offset_centerline=True)

    def prepare(self):
        sketch,axis=offset_sketch()
        self.sketch_feature.GetSpecificFeature2=sketch
        self.profile.bounds_mm=OFFSET_RECTANGLE_BOUNDS_MM
        self.profile.native_segment_count=7
        self.profile.construction_segment_count=3
        self.definition.GetRevolutionAngle=lambda forward:math.radians(120)
        self.definition.Axis=axis
        axis.Select4=lambda append,data:self.selected.append((axis,data.Mark)) or True
        worker.measure_part_windows.return_value=dict(ok=True,metrics=gate.reference_metrics())
        return sketch,axis

    def test_exact_axis_is_selected_with_mark_and_read_back_once(self):
        _,axis=self.prepare()
        with mock.patch.object(worker,'_native_constants',return_value=base.CONSTANTS), \
             mock.patch.object(worker,'_standard_plane',return_value=object()) as plane, \
             mock.patch.object(worker,'_sketch_has_plane',return_value=True) as identity, \
             mock.patch.object(axis,'Select4',wraps=axis.Select4) as selected:
            self.assertEqual(self.preflight(),(('front',axis),None))
            result,feature=worker.create_revolve_windows_with_handle(**self.arguments(),preflight_plane='front',
                preflight_axis=axis,expected_profile_mm=OFFSET_RECTANGLE_BOUNDS_MM,axis_mm=OFFSET_RECTANGLE_AXIS_MM,angle_deg=120)
        self.assertIs(feature,self.feature)
        self.assertTrue(result['ok'],result)
        self.assertEqual(result['definition']['axis_points_mm'],[list(point) for point in OFFSET_RECTANGLE_POINTS_MM])
        self.assertIs(result['construction_axis_verified'],True)
        self.assertEqual(selected.call_args.args[1].Mark,4)
        self.assertTrue(result['definition']['axis_matches'])
        self.assertEqual(self.selected,[])
        self.assertEqual(plane.call_count,2)
        self.assertEqual(identity.call_count,2)
        self.create.assert_called_once()
        self.assertEqual(self.create.call_args.args[8],math.radians(120))

    def test_preflight_and_write_reject_wrong_reference_and_drift_without_selection(self):
        sketch,axis=self.prepare()
        with mock.patch.object(worker,'_native_constants',return_value=base.CONSTANTS), \
             mock.patch.object(worker,'_standard_plane',return_value=object()), \
             mock.patch.object(worker,'_sketch_has_plane',return_value=False) as identity, \
             mock.patch.object(self.sketch_feature,'Select2',wraps=self.sketch_feature.Select2) as selected:
            plane,result=self.preflight()
            self.assertIsNone(plane)
            self.assertEqual(result['error']['type'],'UnsupportedRevolvePlane')
            identity.return_value=True
            self.assertEqual(self.preflight(),(('front',axis),None))
            sketch.ModelToSketchTransform.ArrayData=STANDARD_REVOLVE_FRAMES['top']
            refused,feature=worker._calibrate_offset_revolve_windows_with_handle(
                **self.arguments(),preflight_plane='front',preflight_axis=axis)
            self.assertEqual(refused['error']['type'],'UnsupportedRevolvePlane')
            self.assertFalse(any(refused['mutation'].values()))
            self.assertIsNone(feature)
            sketch.ModelToSketchTransform.ArrayData=STANDARD_REVOLVE_FRAMES['front']
            sketch.GetSketchSegments[-1]=line((1,-5),(1,15),construction=True)
            refused,feature=worker._calibrate_offset_revolve_windows_with_handle(
                **self.arguments(),preflight_plane='front',preflight_axis=axis)
            self.assertEqual(refused['error']['type'],'RevolveAxisMismatch')
            self.assertFalse(any(refused['mutation'].values()))
            self.assertIsNone(feature)
            sketch.GetSketchSegments[-1]=line((0,-5),(0,15),construction=True)
            refused,feature=worker._calibrate_offset_revolve_windows_with_handle(
                **self.arguments(),preflight_plane='front',preflight_axis=axis)
            self.assertEqual(refused['error']['type'],'RevolveAxisMismatch')
            self.assertFalse(any(refused['mutation'].values()))
            self.assertIsNone(feature)
        selected.assert_not_called()
        self.create.assert_not_called()

    def test_partial_creation_preserves_exact_feature_and_first_native_error(self):
        _,axis=self.prepare()
        with mock.patch.object(worker,'_native_constants',return_value=base.CONSTANTS), \
             mock.patch.object(worker,'_standard_plane',return_value=object()), \
             mock.patch.object(worker,'_sketch_has_plane',return_value=True):
            self.definition.AccessSelections.side_effect=RuntimeError('first axis readback failure')
            self.definition.ReleaseSelectionAccess.side_effect=RuntimeError('second release failure')
            failed,feature=worker._calibrate_offset_revolve_windows_with_handle(
                **self.arguments(),preflight_plane='front',preflight_axis=axis)
        self.assertIs(feature,self.feature)
        self.assertFalse(failed['ok'])
        self.assertTrue(all(failed['mutation'].values()))
        self.assertEqual(failed['error']['message'],'first axis readback failure')
        self.create.assert_called_once()


class OffsetGateTests(unittest.TestCase):
    def test_preserves_failed_creation_and_never_saves_or_retries(self):
        backend=mock.Mock()
        backend.cleanup.return_value=[]
        backend.start.return_value={"revision":"33.5.0"}
        backend.read_contract.return_value={}
        before=dict(separate_foreground=True,bodies=0,selections=0)
        def refuse(name,row):
            row.update(before=before,after=before,receipt=dict(ok=False,cleanup_errors=[],
                       error=dict(type=gate.CONTROLS[name]),mutation=dict(attempted=False,
                       creation_returned=False,may_have_changed=False)))
        backend.refusal.side_effect=refuse
        native_error=dict(type='RevolveDefinitionMismatch',message='first native failure')
        backend.create_offset.return_value=dict(ok=False,error=native_error),True
        with TemporaryDirectory() as tmp:
            report=gate.run_offset(backend,Evidence(tmp),'a'*40)
            self.assertEqual(json.loads((Path(tmp)/"report.json").read_bytes())["failure"],native_error)
        self.assertFalse(report['success'])
        self.assertTrue(report['feature_handle_retained'])
        self.assertTrue(report['owned_cleanup_completed'])
        self.assertEqual([row['name'] for row in report['controls']],list(gate.CONTROLS))
        backend.create_offset.assert_called_once()
        backend.save_offset.assert_not_called()
        backend.reopen_offset.assert_not_called()

    def test_requires_actual_resolved_read_only_not_just_request(self):
        receipt=dict(ok=True,api_errors=0,api_warnings=0,read_only=True,
                     open_mode=dict(actual='resolved',actual_read_only=True,view_only=False))
        gate.require_resolved_read_only(receipt)
        for changed in (None,dict(receipt['open_mode'],actual_read_only=False),
                        dict(receipt['open_mode'],view_only=True),
                        dict(receipt['open_mode'],observation_error={'type':'readback'})):
            with self.subTest(changed=changed),self.assertRaises(RuntimeError):
                gate.require_resolved_read_only(dict(receipt,open_mode=changed))

    def test_trace_requires_one_native_create_and_refuses_activation_or_legacy_reopen(self):
        binding=("ISketch.GetReferenceEntity","IRefPlane.IsSame.forward","IRefPlane.IsSame.reverse")
        routine={
            **{f"{name}-preflight":binding for name in gate.CONTROLS},
            "offset-create":(*binding,*binding,"Axis.IsSame.forward","Axis.IsSame.reverse","Sketch.Select2","Axis.Select4","FeatureRevolve2","read-definition"),
            "offset-save":("IModelDocExtension.SaveAs3",),
            "offset-reopen":("SldWorks.OpenDoc7",),
        }
        rows=[dict(event="swcli.native-call",request_id=request,call=call,phase=phase)
              for request,calls in routine.items() for call in calls for phase in ("begin","end")]
        with TemporaryDirectory() as tmp:
            trace=Path(tmp)/"stderr.log"
            def write(events):
                trace.write_text("".join(json.dumps(event)+"\n" for event in events),encoding="utf-8")
            write(rows)
            gate.verify_offset_trace(trace)
            for request,call in (("missing-axis-preflight","SldWorks.ActivateDoc3"),
                                 ("coincident-plane-preflight","Sketch.Select2"),
                                 ("offset-create","FeatureRevolve2"),("offset-reopen","SldWorks.OpenDoc6")):
                write([*rows,dict(rows[0],request_id=request,call=call)])
                with self.subTest(call=call),self.assertRaises(RuntimeError):
                    gate.verify_offset_trace(trace)

    def test_local_only_exact_branch_proof_and_hosted_refusal(self):
        with TemporaryDirectory() as tmp,mock.patch.object(entry,'exact_source',return_value={}) as proof, \
             mock.patch.object(entry,'require_local_installation') as installed, \
             mock.patch.object(entry,'supervise',return_value=0) as supervisor, \
             mock.patch.object(entry.subprocess,'run'),mock.patch.object(sys,'stderr'):
            root=Path(tmp)
            head,digest='a'*40,'b'*64
            wheel=root/'offset.whl'
            installed.return_value=dict(executable='SLDWORKS.exe',libraries={
                'swconst.tlb':dict(path='swconst.tlb'),'sldworks.tlb':dict(path='sldworks.tlb')})
            args=['--expected-head',head,'--output-dir',str(root/'evidence'),'--offset-rectangle']
            with self.assertRaises(SystemExit):
                entry.main(args)
            proof.assert_not_called()
            self.assertEqual(entry.main([*args,'--local-windows','--wheel',str(wheel),'--wheel-sha256',digest]),0)
            proof.assert_called_once_with(head,local_wheel=wheel.resolve(),wheel_sha256=digest,
                                          local_ref=entry.OFFSET_RECTANGLE_REF)
            self.assertTrue(supervisor.call_args.kwargs['offset_rectangle'])
            self.assertIn('--offset-rectangle',supervisor.call_args.args[0])


class OffsetRevolveAngleEditOracleTests(unittest.TestCase):
    def test_edited_quarter_annulus(self):
        import math

        expected = offset_rectangle_expectation(90)
        self.assertAlmostEqual(expected["volume_mm3"], 700 * math.pi)
        self.assertAlmostEqual(expected["surface_area_mm2"], 400 + 210 * math.pi)
        centroid = expected["centroid_mm"]
        self.assertAlmostEqual(centroid["x"], 344 / (21 * math.pi))
        self.assertAlmostEqual(centroid["y"], 5)
        self.assertAlmostEqual(centroid["z"], -344 / (21 * math.pi))
        with self.assertRaises(ValueError):
            offset_rectangle_expectation(45)
