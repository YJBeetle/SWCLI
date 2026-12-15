"""R13 product contract and single-write negative controls; no CAD execution."""

from copy import deepcopy
import math
from types import SimpleNamespace as NS
import unittest
from unittest import mock

from jsonschema import Draft202012Validator
from swcli import revcut
from swcli.cli import build_parser, _typed_operation
from swcli.daemon import operations
from swcli.hosts import windows_revcut as worker
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client

VALUES = dict(sketch_id="s-ab12cd", expected_profile_mm=list(revcut.BOUNDS), axis_mm=list(revcut.AXIS), angle_deg=90)
CONTEXT = dict(document_id="d-ab12cd", expected_update_stamp=12, lease_id="l-abcdefghjkmn")
CONSTANTS = dict(swEndCondBlind=0, swThinWallOneDirection=0, swRevolveTypeOneDirection=0, swSelSKETCHSEGS=10)
FRAME = [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0]


def line(a, b, construction=False):
    return NS(ConstructionGeometry=construction, GetType=0,
              GetStartPoint2=NS(X=a[0]/1000, Y=a[1]/1000, Z=0),
              GetEndPoint2=NS(X=b[0]/1000, Y=b[1]/1000, Z=0))


def sketch_fixture():
    corners = [(2,-5), (12,-5), (12,15), (2,15)]
    segments = [line(corners[i], corners[(i+1)%4]) for i in range(4)]
    segments += [line(corners[0], corners[2], True), line(corners[1], corners[3], True), line((0,-5), (0,15), True)]
    return NS(Is3D=False, ModelToSketchTransform=NS(ArrayData=FRAME[:]), GetSketchSegments=segments)


class ContractTests(unittest.TestCase):
    def test_strict_input_schema_and_runtime_agree(self):
        spec = OPERATION_CATALOG[revcut.OPERATION]
        self.assertTrue(spec.lease_guarded)
        self.assertFalse(spec.temporary_activation)
        schema = Draft202012Validator(spec.parameters)
        self.assertTrue(schema.is_valid(VALUES))
        validate_operation_request(revcut.OPERATION, VALUES, **CONTEXT)
        for key, bad in (("angle_deg", True), ("angle_deg", 120), ("angle_deg", math.pi/2),
                         ("angle_deg", float("nan")), ("angle_deg", float("inf")),
                         ("axis_mm", [0,15,0,-5]), ("axis_mm", [False,-5,0,15]),
                         ("expected_profile_mm", [0,-5,12,15]), ("expected_profile_mm", [-2,-5,12,15]),
                         ("force", True), ("calibrated", True), ("reverse", True)):
            changed = dict(VALUES, **{key: bad})
            with self.subTest(key=key, bad=bad):
                self.assertFalse(schema.is_valid(changed))
                with self.assertRaises(ValueError): validate_operation_request(revcut.OPERATION, changed, **CONTEXT)
        for key in (*VALUES,):
            changed = dict(VALUES); changed.pop(key)
            with self.assertRaises(ValueError): validate_operation_request(revcut.OPERATION, changed, **CONTEXT)
        for key, bad in (("document_id", "active"), ("document_id", None), ("lease_id", None),
                         ("lease_id", "other"), ("expected_update_stamp", True),
                         ("expected_update_stamp", -1), ("expected_update_stamp", None)):
            with self.subTest(context=key), self.assertRaises(ValueError):
                validate_operation_request(revcut.OPERATION, VALUES, **dict(CONTEXT, **{key: bad}))

    def test_public_adapter_has_no_native_side_effect_or_unlock(self):
        class NoTouch:
            def __getattribute__(self, name): raise AssertionError(name)
        target = NoTouch()
        result, feature = worker.create_revcut_windows_with_handle(app=target, document=target, sketch_feature=target,
            **{k:v for k,v in VALUES.items() if k != "sketch_id"})
        result["sketch_id"] = VALUES["sketch_id"]
        validate_operation_result(revcut.OPERATION, result)
        self.assertIsNone(feature)
        for key, value in (("ok", True), ("native_execution_verified", True), ("full_acceptance_eligible", True),
                           ("axis_mm", [0,15,0,-5]), ("expected_profile_mm", [0,-5,12,15])):
            with self.subTest(key=key), self.assertRaises(OperationResultInvalid):
                validate_operation_result(revcut.OPERATION, dict(result, **{key:value}))
        for key in result["mutation"]:
            altered = deepcopy(result); altered["mutation"][key] = True
            with self.assertRaises(OperationResultInvalid): validate_operation_result(revcut.OPERATION, altered)

    def test_cli_sdk_mcp_all_forward_the_same_guarded_operation(self):
        args = build_parser().parse_args(["feature", "revolve-cut", VALUES["sketch_id"],
            "--expected-profile-mm", "2", "-5", "12", "15", "--axis-mm", "0", "-5", "0", "15",
            "--angle-deg", "90", "--document", CONTEXT["document_id"], "--if-update-stamp", "12",
            "--lease", CONTEXT["lease_id"], "--json"])
        self.assertEqual(_typed_operation(args), (revcut.OPERATION, VALUES, True, *CONTEXT.values()))
        client = Client(endpoint="127.0.0.1:18495", session_id="r13-test")
        with mock.patch.object(client, "_execute", return_value={"ok":False}) as execute:
            client.feature.revolve_cut(**VALUES, **CONTEXT)
        self.assertEqual(execute.call_args.args, (revcut.OPERATION, VALUES))
        for key, value in CONTEXT.items(): self.assertEqual(execute.call_args.kwargs[key], value)
        from swcli.mcp import DaemonBridge
        with mock.patch("swcli.mcp.call_daemon", return_value={"success":False}) as execute:
            DaemonBridge(session_id="r13-test").call("execute", dict(operation=revcut.OPERATION, parameters=VALUES, **CONTEXT))
        self.assertEqual(execute.call_args.args, (revcut.OPERATION, VALUES))
        for key, value in CONTEXT.items(): self.assertEqual(execute.call_args.kwargs[key], value)

    def test_dispatch_preserves_stamp_lease_and_sketch_guards_without_activation(self):
        registry = mock.Mock()
        entry = NS(document=object(), entities=mock.Mock())
        registry.resolve.return_value = entry
        registry.describe.return_value = {"update_stamp":12}
        result = operations.execute_operation(object(), revcut.OPERATION, VALUES, documents=registry, **CONTEXT)
        self.assertEqual(result["error"]["type"], "RevCutNotCalibrated")
        registry.temporarily_activate.assert_not_called()
        entry.entities.retire_scope.assert_not_called()
        for method, exception in (("resolve", RuntimeError("cross-document")),
                                  ("require_lease", RuntimeError("expired lease")),
                                  ("resolve_sketch", RuntimeError("foreign sketch"))):
            getattr(registry, method).side_effect = exception
            with self.assertRaisesRegex(RuntimeError, str(exception)):
                operations.execute_operation(object(), revcut.OPERATION, VALUES, documents=registry, **CONTEXT)
            getattr(registry, method).side_effect = None
        registry.describe.return_value = {"update_stamp":13}
        with self.assertRaises(operations.DocumentUpdateConflict):
            operations.execute_operation(object(), revcut.OPERATION, VALUES, documents=registry, **CONTEXT)
        registry.temporarily_activate.assert_not_called()


class GeometryTests(unittest.TestCase):
    def test_analytic_geometry_independent_direction_and_numeric_negative_controls(self):
        before, after = revcut.reference_metrics(), revcut.reference_metrics(True)
        self.assertAlmostEqual(revcut.verify_removal(before, after), 2199.114857512855)
        self.assertAlmostEqual(after["centroid_mm"]["x"], -0.603298076293245)
        self.assertGreater(after["surface_area_mm2"], before["surface_area_mm2"])
        # Independent midpoint angular/radial integration of removed first moments.
        n = 200
        area = mx = mz = 0.0
        dr, dt = 10/n, math.pi/(2*n)
        for i in range(n):
            r = 2+(i+.5)*dr
            for j in range(n):
                t = (j+.5)*dt
                dv = r*dr*dt*20
                area += dv; mx += dv*r*math.cos(t); mz -= dv*r*math.sin(t)
        self.assertAlmostEqual(area, 700*math.pi, places=6)
        self.assertAlmostEqual(-mx/after["volume_mm3"], after["centroid_mm"]["x"], places=5)
        self.assertAlmostEqual(-mz/after["volume_mm3"], after["centroid_mm"]["z"], places=5)
        for key, value in (("solid_body_count", True), ("solid_body_count", 2), ("volume_mm3", True),
                           ("volume_mm3", math.nan), ("surface_area_mm2", math.inf),
                           ("centroid_mm", dict(x=.603298076293245,y=5,z=-.603298076293245)),
                           ("centroid_mm", dict(x=-.603298076293245,y=6,z=.603298076293245))):
            with self.subTest(key=key), self.assertRaises(ValueError):
                revcut.verify_removal(before, dict(after, **{key:value}))


class NativeCandidateTests(unittest.TestCase):
    def setUp(self):
        self.selected = []
        self.sketch = sketch_fixture()
        self.axis = self.sketch.GetSketchSegments[-1]
        self.axis.Select4 = lambda append,data: self.selected.append((self.axis,data.Mark)) or True
        self.profile = NS(GetSpecificFeature2=self.sketch)
        self.profile.Select2 = lambda append,mark: self.selected.append((self.profile,mark)) or True
        self.definition = NS(AccessSelections=mock.Mock(return_value=True), ReleaseSelectionAccess=mock.Mock(spec=lambda: None),
            GetRevolutionAngle=lambda forward: math.pi/2 if forward else 0., ReverseDirection=False,
            Type=0, IsBossFeature=False, IsThinFeature=False, GetAxisType=10, GetContoursCount=0,
            FeatureScope=False, Merge=False, Axis=self.axis)
        self.feature = NS(Name="RevCut1", GetTypeName2="RevCut", GetDefinition=self.definition)
        self.create = mock.Mock(return_value=self.feature)
        self.body = NS(GetType=0)
        self.document = NS(GetType=1, IsOpenedReadOnly=False, IsOpenedViewOnly=False,
            GetConfigurationCount=1, GetConfigurationNames=["Default"], GetBodies2=mock.Mock(return_value=[self.body]),
            FeatureManager=NS(FeatureRevolve2=self.create), EditRebuild3=True,
            ClearSelection2=lambda all_: self.selected.clear(),
            SelectionManager=NS(GetSelectedObjectCount2=lambda mark: len(self.selected), CreateSelectData=NS(Mark=0),
                                GetSelectedObject6=lambda index,mark: next(obj for obj,m in self.selected if m==mark)))
        self.state = dict(configuration="Default", update_stamp=12, modified=True, editing=False)
        self.app = object()
        for name, value in (("_native_constants", CONSTANTS), ("_state", (self.state,None,self.document)),
                            ("_running_command", {"ui_active":False}), ("_unabsorbed_profile", self.profile),
                            ("_require_standard_origin_plane", "front"), ("_null_dispatch", None),
                            ("_diagnose_features", {"healthy":True,"truncated":False})):
            patch = mock.patch.object(worker, name, return_value=value); patch.start(); self.addCleanup(patch.stop)
        patch = mock.patch.object(worker, "_same", side_effect=lambda app,a,b:a is b)
        patch.start(); self.addCleanup(patch.stop)
        patch = mock.patch.object(worker, "measure_part_windows", side_effect=[
            dict(ok=True,metrics=revcut.reference_metrics()), dict(ok=True,metrics=revcut.reference_metrics(True))])
        patch.start(); self.addCleanup(patch.stop)

    def run_probe(self, **extra):
        return worker._probe_revcut_windows_with_handle(app=self.app, document=self.document, sketch_feature=self.profile,
            **dict(expected_update_stamp=12,constants=CONSTANTS,**extra))

    def configure_single_body(self):
        dispatch = mock.patch.object(worker, "_dispatch", side_effect=lambda obj: obj)
        dispatch.start()
        self.addCleanup(dispatch.stop)
        self.app = NS(IsSame=lambda x, y: int(x is y))
        self.definition.FeatureScope = self.definition.Merge = True
        self.definition.AutoSelect = False
        self.definition.GetFeatureScopeBodiesCount = 1
        self.definition.FeatureScopeBodies = [self.body]
        manager = self.document.SelectionManager
        manager.GetSelectedObject6 = lambda i, m: [x for x, mark in self.selected if m in (-1, mark)][i-1]
        manager.GetSelectedObjectCount2 = lambda m: sum(m in (-1, mark) for x, mark in self.selected)
        manager.GetSelectedObjectMark = lambda i: self.selected[i-1][1]
        manager.GetSelectedObjectType3 = lambda i, m: (9, 24)[i-1]

    def test_explicit_single_body(self):
        self.configure_single_body()
        result, feature = self.run_probe(single_body=True)
        self.assertTrue(result["probe_passed"], result)
        self.assertFalse(result["ok"])
        self.assertIs(feature, self.feature)
        self.assertEqual(self.create.call_args.args[-3:], (True, False, True))
        self.assertEqual(result["definition"]["scope"]["same"], [1, 1])
        self.definition.ReleaseSelectionAccess.assert_called_once()

    def test_foreign_scope_after_creation_cannot_pass(self):
        self.configure_single_body()
        self.definition.FeatureScopeBodies = [object()]
        result, feature = self.run_probe(single_body=True)
        self.assertFalse(result["probe_passed"])
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.assertEqual(result["error"]["type"], "RevCutBodyScopeMismatch")
        self.assertIs(feature, self.feature)
        self.create.assert_called_once()
        self.definition.ReleaseSelectionAccess.assert_called_once()

    def test_wrong_selection_kind_before_creation(self):
        self.configure_single_body()
        self.document.SelectionManager.GetSelectedObjectType3 = lambda i, m: (9, 10)[i-1]
        result, _ = self.run_probe(single_body=True)
        self.assertFalse(result["mutation"]["attempted"])
        self.create.assert_not_called()

    def test_exact_native_cut_single_write_never_claims_full_acceptance(self):
        result, feature = self.run_probe()
        self.assertTrue(result["probe_passed"], result)
        self.assertFalse(result["ok"])
        self.assertFalse(result["full_acceptance_eligible"])
        self.assertFalse(result["native_execution_verified"])
        self.assertEqual(result["error"]["type"], "RevCutEvidenceIncomplete")
        self.assertIs(feature, self.feature)
        self.create.assert_called_once_with(True,True,False,True,False,False,0,0,math.pi/2,0.,False,False,0.,0.,0,0.,0.,False,False,False)
        self.definition.ReleaseSelectionAccess.assert_called_once()
        self.assertEqual(self.selected, [])
        self.assertNotIn("boolean_audit", result)  # Unknown is absent, never invented zero.

    def test_first_definition_error_and_secondary_release_error_keep_exact_handle(self):
        self.definition.IsBossFeature = True
        self.definition.ReleaseSelectionAccess.side_effect = RuntimeError("secondary release")
        result, feature = self.run_probe()
        self.assertIs(feature, self.feature)
        self.assertEqual(result["error"]["type"], "RevCutDefinitionMismatch")
        self.assertEqual(result["definition"]["cleanup_errors"][0]["error"], "secondary release")
        self.assertTrue(all(result["mutation"].values()))
        self.create.assert_called_once()

    def test_null_or_throwing_creation_never_retries_and_reports_uncertain_mutation(self):
        for error in (None, RuntimeError("native first failure")):
            with self.subTest(error=error):
                self.create.reset_mock(); self.create.side_effect=error; self.create.return_value=None
                worker.measure_part_windows.side_effect=None
                worker.measure_part_windows.return_value=dict(ok=True,metrics=revcut.reference_metrics())
                result, feature = self.run_probe()
                self.assertIsNone(feature)
                self.assertEqual(result["mutation"], dict(attempted=True,creation_returned=False,may_have_changed=True))
                self.assertFalse(result["probe_passed"])
                self.create.assert_called_once()

    def test_definition_native_unknowns_are_strictly_rejected(self):
        changes = dict(Type=True, IsBossFeature=True, IsThinFeature=True, ReverseDirection=True,
                       FeatureScope=True, Merge=None, GetAxisType=True, GetContoursCount=True,
                       GetRevolutionAngle=lambda direction: math.pi/2)
        for key, value in changes.items():
            with self.subTest(key=key):
                original = getattr(self.definition,key); setattr(self.definition,key,value)
                self.create.reset_mock()
                worker.measure_part_windows.side_effect=None
                worker.measure_part_windows.return_value=dict(ok=True,metrics=revcut.reference_metrics())
                result, feature = self.run_probe()
                setattr(self.definition,key,original)
                self.assertEqual(result["error"]["type"], "RevCutDefinitionMismatch")
                self.assertIs(feature,self.feature); self.create.assert_called_once()

    def test_wrong_feature_kind_is_not_cut_success(self):
        self.feature.GetTypeName2="Revolution"
        result, feature=self.run_probe()
        self.assertIs(feature,self.feature)
        self.assertEqual(result["error"]["type"],"RevCutDefinitionMismatch")
        self.definition.AccessSelections.assert_not_called()

    def test_write_preconditions_refuse_before_selection(self):
        variants = [
            (self.document,"IsOpenedReadOnly",True), (self.document,"IsOpenedViewOnly",True),
            (self.document,"GetConfigurationCount",2), (self.document,"GetType",2),
            (self.sketch,"Is3D",True), (self.body,"GetType",1),
        ]
        for obj, key, value in variants:
            with self.subTest(key=key):
                original=getattr(obj,key); setattr(obj,key,value)
                result, feature=self.run_probe(); setattr(obj,key,original)
                self.assertIsNone(feature); self.assertFalse(any(result["mutation"].values()))
                self.assertEqual(self.selected,[]); self.create.assert_not_called()
        self.state["update_stamp"]=13
        result,_=self.run_probe()
        self.assertEqual(result["error"]["type"],"DocumentUpdateConflict")
        self.create.assert_not_called()

    def test_bad_profile_and_axis_refuse_zero_writes(self):
        original=list(self.sketch.GetSketchSegments)
        variants = [original[:-1], [*original[:-1],line((0,15),(0,-5),True)],
                    [*original[:-1],line((1,-5),(1,15),True)], [*original[:-2],self.axis,self.axis],
                    [original[0],original[0],*original[2:]],
                    [line((2,-5),(12,15)),line((12,15),(12,-5)),line((12,-5),(2,15)),line((2,15),(2,-5)),*original[4:]]]
        for bad in variants:
            self.sketch.GetSketchSegments=bad
            result,feature=self.run_probe()
            self.assertIsNone(feature); self.assertFalse(any(result["mutation"].values()))
            self.create.assert_not_called(); self.assertEqual(self.selected,[])

    def test_hidden_extra_body_and_preexisting_selection_refuse(self):
        self.document.GetBodies2.return_value=[self.body,NS(GetType=1)]
        result,_=self.run_probe()
        self.assertEqual(result["error"]["type"],"RevCutBodyScopeMismatch")
        self.document.GetBodies2.return_value=[self.body]
        self.selected.append((object(),0))
        result,_=self.run_probe()
        self.assertEqual(result["error"]["type"],"SelectionNotEmpty")
        self.assertEqual(len(self.selected),1); self.create.assert_not_called()

    def test_unknown_platform_and_constants_close_before_document_read(self):
        worker._native_constants.return_value=None
        result,_=self.run_probe()
        self.assertEqual(result["error"]["type"],"RevCutNotCalibrated")
        worker._state.assert_not_called(); self.create.assert_not_called()

    def test_foreground_plane_and_target_drift_cannot_reach_creation(self):
        worker._require_standard_origin_plane.side_effect=ValueError("wrong Front identity")
        result,_=self.run_probe()
        self.assertEqual(result["error"]["message"],"wrong Front identity")
        self.create.assert_not_called()

    def test_axis_identity_is_not_replaced_by_equal_coordinates(self):
        self.definition.Axis = line((0,-5),(0,15),True)
        result,feature=self.run_probe()
        self.assertIs(feature,self.feature)
        self.assertEqual(result["error"]["type"],"RevCutAxisMismatch")
        self.create.assert_called_once()

    def test_signed_post_geometry_rejects_same_volume_mirrored_cut(self):
        after=revcut.reference_metrics(True)
        after["centroid_mm"]["z"] *= -1
        worker.measure_part_windows.side_effect=[dict(ok=True,metrics=revcut.reference_metrics()),dict(ok=True,metrics=after)]
        result,feature=self.run_probe()
        self.assertIs(feature,self.feature)
        self.assertFalse(result["probe_passed"])
        self.assertIn("signed centroid mismatch",result["error"]["message"])
        self.create.assert_called_once()

    def test_cleanup_failure_does_not_replace_creation_first_error(self):
        self.create.side_effect=RuntimeError("first create failure")
        self.document.ClearSelection2=mock.Mock(side_effect=RuntimeError("second clear failure"))
        result,_=self.run_probe()
        self.assertEqual(result["error"]["message"],"first create failure")
        self.assertEqual(result["cleanup_errors"][0]["error"],"second clear failure")
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.create.assert_called_once()

    def test_target_identity_drift_and_truncated_diagnostics_refuse_before_creation(self):
        self.document.GetBodies2.side_effect=[[self.body],[NS(GetType=0)]]
        result,_=self.run_probe()
        self.assertEqual(result["error"]["type"],"DocumentUpdateConflict")
        self.create.assert_not_called()
        self.document.GetBodies2.side_effect=None
        worker._diagnose_features.return_value={"healthy":True,"truncated":True}
        worker.measure_part_windows.side_effect=None
        worker.measure_part_windows.return_value=dict(ok=True,metrics=revcut.reference_metrics())
        result,_=self.run_probe()
        self.assertEqual(result["error"]["type"],"ModelInvalid")
        self.create.assert_not_called()

    def test_boolean_native_enum_is_not_installed_constant(self):
        constants=dict(CONSTANTS,swEndCondBlind=False)
        result,_=worker._probe_revcut_windows_with_handle(app=self.app,document=self.document,
            sketch_feature=self.profile,expected_update_stamp=12,constants=constants)
        self.assertEqual(result["error"]["type"],"RevCutNotCalibrated")
        self.create.assert_not_called()
        worker._state.assert_not_called()

    def test_post_write_rebuild_failure_is_not_rolled_back(self):
        self.document.EditRebuild3=False
        result,feature=self.run_probe()
        self.assertIs(feature,self.feature)
        self.assertEqual(result["error"]["type"],"ModelInvalid")
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.create.assert_called_once()


if __name__ == "__main__":
    unittest.main()
