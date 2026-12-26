"""P7 product-path controls. Every native object here is a fake, not CAD evidence."""
from copy import deepcopy
import json
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swcli import reference_planes as c
from swcli.cli import build_parser, _typed_operation
from swcli.daemon import operations
from swcli.daemon.documents import FeatureNotFound, SketchNotFound
from swcli.daemon.reference_plane_operations import preserve_failure
from swcli.hosts import windows_reference_planes as h
from swcli.hosts import windows_entity_references as refs
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client
from swcli.topology_references import _b64

CONTEXT = dict(document_id="d-abcdef", expected_update_stamp=12, lease_id="l-abcdefghjkmn")
SCOPE = dict(document_path=r"c:\p7\saved.sldprt", configuration="Default", file_sha256="a" * 64)


def token(**changes):
    return c.encode_reference(dict(version=1, scope=c.SCOPE, **SCOPE, base=_b64(b"base"),
                                   plane=_b64(b"offset"), **changes))


class Feature:
    def __init__(self, document, kind, name, transform=None):
        self.doc, self.GetTypeName2, self.Name = document, kind, name
        self.GetOwnerFeature = None
        self.specific = NS(Transform=NS(ArrayData=transform))
        self.GetDefinition = None
        self.selects = []

    def GetNextFeature(self):
        index = self.doc.features.index(self) + 1
        return self.doc.features[index] if index < len(self.doc.features) else None

    def GetSpecificFeature2(self):
        return self.specific

    def Select2(self, append, mark):
        self.selects.append((append, mark))
        self.doc.selected = [self]
        return True


class Host:
    def __init__(self):
        self.features, self.selected = [], []
        self.GetType, self.GetConfigurationCount = 1, 1
        self.IsOpenedReadOnly = self.IsOpenedViewOnly = False
        self.GetUpdateStamp, self.GetSaveFlag, self.GetPathName = 12, False, SCOPE["document_path"]
        self.ConfigurationManager = NS(ActiveConfiguration=NS(Name="Default"))
        self.SketchManager = NS(ActiveSketch=None, AddToDB=False)
        self.SketchManager.InsertSketch = Mock(side_effect=self.insert_sketch)
        self.SketchManager.CreateCircleByRadius = Mock(side_effect=self.circle)
        self.SelectionManager = NS(GetSelectedObjectCount2=lambda mark: len(self.selected),
                                  GetSelectedObjectType3=lambda i, mark: 4,
                                  GetSelectedObjectMark=lambda i: 0,
                                  GetSelectedObject6=lambda i, mark: self.selected[i - 1])
        self.app = NS(RevisionNumber="33.5.0", ActiveDoc=self, IsSame=lambda a, b: int(a is b))
        self.GetBodies2 = Mock(return_value=None)
        for axis in range(3):
            transform = c.PLANE_FRAME.copy()
            transform[10] = 0
            if axis != 1:
                transform[6:9] = [1, 0, 0] if axis == 0 else [0, 0, 1]
            self.features.append(Feature(self, "RefPlane", "standard" + str(axis), transform))
        self.base = self.features[1]
        self.features.append(Feature(self, "OriginProfileFeature", "origin"))
        self.FeatureManager = NS(InsertRefPlane=Mock(side_effect=self.insert_plane))
        self.ClearSelection2 = Mock(side_effect=lambda _: self.selected.clear())
        self.EditRebuild3 = Mock(spec=[], return_value=True)
        self.references = {b"base": self.base}
        self.Extension = NS(GetPersistReference3=lambda obj: next(k for k, v in self.references.items() if obj is v))

    def FirstFeature(self):
        return self.features[0]

    def dirty(self):
        self.GetUpdateStamp += 1
        self.GetSaveFlag = True

    def insert_plane(self, *args):
        self.plane = Feature(self, "RefPlane", "Offset", c.PLANE_FRAME.copy())
        self.plane.GetDefinition = NS(AccessSelections=Mock(return_value=True),
            ReleaseSelectionAccess=Mock(spec=[]), Constraint=lambda i: [8, 0, 0][i],
            AngleOrDistance=lambda i: 0.03, ReversedReferenceDirection=lambda i: False,
            Reference=lambda i: self.base.specific if i == 0 else None)
        self.features.append(self.plane)
        self.references[b"offset"] = self.plane
        self.dirty()
        return self.plane.specific

    def insert_sketch(self, flag):
        if self.SketchManager.ActiveSketch is not None:
            self.SketchManager.ActiveSketch = None
            self.dirty()
            return
        sketch = Feature(self, "ProfileFeature", "Circle")
        sketch.specific = NS(ModelToSketchTransform=NS(ArrayData=c.SKETCH_FRAME.copy()),
                             support=self.selected[0], GetSketchSegments=[])
        self.features.append(sketch)
        self.SketchManager.ActiveSketch = sketch.specific
        self.dirty()

    def circle(self, x, y, z, radius):
        arc = NS(ConstructionGeometry=False, GetType=1, IsCircle=1, GetRadius=radius,
                 GetCenterPoint2=NS(X=x, Y=y, Z=z))
        self.SketchManager.ActiveSketch.GetSketchSegments.append(arc)
        self.dirty()
        return arc

    def document_result(self):
        return dict(title="P7", path=self.GetPathName, type=1, modified=self.GetSaveFlag,
                    update_stamp=self.GetUpdateStamp, active=True, document_id=CONTEXT["document_id"])


class NativeTests(unittest.TestCase):
    def setUp(self):
        self.host = Host()
        replacements = {"_native_windows": lambda: True, "_running_command": lambda app: {"ui_active": False},
                        "as_plane": lambda value: value, "_null_dispatch": lambda: None,
                        "_diagnose_features": lambda doc, limit: dict(healthy=True, truncated=False),
                        "_sketch_has_plane": lambda app, sketch, plane, **kw: sketch.support is plane}
        for name, value in replacements.items():
            p = patch.object(h, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(refs, "_resolve_native", lambda ext, raw: (self.host.references.get(raw), 0))
        p.start()
        self.addCleanup(p.stop)

    def run_op(self, operation=c.OFFSET, values=None, **kwargs):
        return h.run(app=self.host.app, document=self.host, operation=operation,
                     values=values or {"base_plane": "top", "distance_mm": 30},
                     expected_stamp=kwargs.pop("expected_stamp", self.host.GetUpdateStamp),
                     check_live=kwargs.pop("check_live", lambda: None), **kwargs)

    def create(self):
        result, plane, _ = self.run_op()
        self.assertTrue(result["ok"], result)
        return plane

    def result(self, name, receipt):
        receipt = deepcopy(receipt)
        receipt["document"] = self.host.document_result()
        receipt["session_id"] = "p7"
        if "plane" in receipt:
            receipt["plane"]["feature_id"] = "f-abcdef"
        if name in (c.CIRCLE, c.SUPPORT):
            receipt["sketch_id"] = "s-abcdef"
        validate_operation_result(name, receipt)
        return receipt

    def test_create_exact_single_offset_and_explicit_mutation(self):
        result, plane, sketch = self.run_op()
        self.assertTrue(result["ok"], result)
        self.assertIs(plane, self.host.plane)
        self.assertIsNone(sketch)
        self.host.FeatureManager.InsertRefPlane.assert_called_once_with(8, 0.03, 0, 0.0, 0, 0.0)
        self.assertEqual(self.host.base.selects, [(True, 0)])
        self.result(c.OFFSET, result)

    def test_selection_requires_plane_type_zero_mark_and_feature_identity(self):
        for method, value in (("GetSelectedObjectType3", 2), ("GetSelectedObjectMark", 1),
                              ("GetSelectedObjectMark", False),
                              ("GetSelectedObject6", self.host.base.specific)):
            with self.subTest(method=method, value=value), patch.object(
                    self.host.SelectionManager, method, return_value=value):
                result, _, _ = self.run_op()
                self.assertFalse(result["ok"])
                self.assertFalse(result["mutation"]["attempted"])
                self.host.FeatureManager.InsertRefPlane.assert_not_called()
                if method == "GetSelectedObjectType3":
                    self.assertEqual(self.host.selected, [])
                else:
                    self.assertEqual(self.host.selected, [self.host.base])
                    self.assertEqual(result["cleanup_errors"][0]["stage"], "ClearSelection2")
                    self.host.selected.clear()

    def test_result_mutations_and_request_binding_fail_closed(self):
        from swcli import PROTOCOL_VERSION
        receipt, _, _ = self.run_op()
        good = self.result(c.OFFSET, receipt)
        request = dict(CONTEXT, request_id="test", session_id="p7", parameters=dict(base_plane="top", distance_mm=30))
        envelope = dict(api_version=PROTOCOL_VERSION, request_id="test", duration_ms=1, success=True, result=good)
        c.validate_reply(c.OFFSET, envelope, request)
        for field, value in (("read_only", True), ("cleanup_errors", [dict(stage="release", error="failed")]),
                             ("session_id", "other"), ("mutation", dict(attempted=True, creation_returned=False, may_have_changed=True))):
            broken = deepcopy(envelope)
            broken["result"][field] = value
            with self.subTest(field=field), self.assertRaises((ValueError, OperationResultInvalid)):
                c.validate_reply(c.OFFSET, broken, request)
        for slot, value in ((10, float("nan")), (6, True), (12, 2)):
            broken = deepcopy(envelope)
            broken["result"]["plane"]["plane_to_model"][slot] = value
            with self.assertRaises((ValueError, OperationResultInvalid)): c.validate_reply(c.OFFSET, broken, request)
        broken = deepcopy(envelope)
        broken["result"]["document"]["document_id"] = "d-123456"
        with self.assertRaises((ValueError, OperationResultInvalid)): c.validate_reply(c.OFFSET, broken, request)

    def test_cli_sdk_mcp_all_reject_malformed_success_without_retry(self):
        import io
        from contextlib import redirect_stdout
        from swcli import PROTOCOL_VERSION
        from swcli.cli import main
        from swcli.sdk.runtime import ProtocolError
        reply = dict(api_version=PROTOCOL_VERSION, request_id="test", duration_ms=1, success=True, result=dict(ok=True))
        params = dict(base_plane="top", distance_mm=30)
        with patch("swcli.sdk.client.call_daemon", return_value=reply) as call:
            with self.assertRaises(ProtocolError):
                Client(session_id="p7").plane.offset(**params, request_id="test", **CONTEXT)
            call.assert_called_once()
        with patch("swcli.cli.call_daemon", return_value=reply) as call, redirect_stdout(io.StringIO()) as stream:
            status = main(["--session", "p7", "--request-id", "test", "plane", "offset", "--base-plane", "top",
                           "--distance-mm", "30", "--document", CONTEXT["document_id"], "--if-update-stamp", "12",
                           "--lease", CONTEXT["lease_id"], "--json"])
            self.assertEqual(status, 1)
            self.assertTrue(json.loads(stream.getvalue())["outcome_unknown"])
            call.assert_called_once()
        with patch("swcli.mcp.call_daemon", return_value=reply) as call, patch("swcli.mcp.DaemonManager"):
            result = DaemonBridge(session_id="p7").call("execute", dict(operation=c.OFFSET, parameters=params, request_id="test", **CONTEXT))
            self.assertFalse(result["success"])
            self.assertTrue(result["outcome_unknown"])
            call.assert_called_once()

    def test_second_offset_refuses_without_native_call(self):
        self.create()
        result, _, _ = self.run_op()
        self.assertFalse(result["ok"])
        self.assertFalse(any(result["mutation"].values()))
        self.host.FeatureManager.InsertRefPlane.assert_called_once()

    def test_preflight_matrix_zero_write_and_no_selection_cleanup(self):
        cases = (("IsOpenedReadOnly", True), ("IsOpenedViewOnly", True),
                 ("GetConfigurationCount", 2), ("GetType", 2))
        for field, value in cases:
            with self.subTest(field=field):
                old = getattr(self.host, field)
                setattr(self.host, field, value)
                result, _, _ = self.run_op()
                self.assertFalse(result["ok"])
                self.assertFalse(any(result["mutation"].values()))
                setattr(self.host, field, old)
        self.host.FeatureManager.InsertRefPlane.assert_not_called()
        self.host.ClearSelection2.assert_not_called()

    def test_stale_stamp_existing_selection_body_command_and_version_refuse(self):
        for mode in ("stamp", "selection", "body", "command", "revision", "foreground", "editing"):
            with self.subTest(mode=mode):
                self.host.selected.clear()
                self.host.GetBodies2.return_value = None
                self.host.app.RevisionNumber, self.host.app.ActiveDoc = "33.5.0", self.host
                self.host.SketchManager.ActiveSketch = None
                if mode == "selection": self.host.selected = [self.host.base]
                if mode == "body": self.host.GetBodies2.return_value = [object()]
                if mode == "revision": self.host.app.RevisionNumber = "34.0.0"
                if mode == "foreground": self.host.app.ActiveDoc = object()
                if mode == "editing": self.host.SketchManager.ActiveSketch = object()
                with patch.object(h, "_running_command", lambda app: dict(ui_active=mode == "command")):
                    result, _, _ = self.run_op(expected_stamp=13 if mode == "stamp" else 12)
                self.assertFalse(result["ok"], mode)
                self.assertFalse(any(result["mutation"].values()))
        self.host.FeatureManager.InsertRefPlane.assert_not_called()
        self.host.ClearSelection2.assert_not_called()

    def test_native_parameter_refusal_before_select(self):
        for values in ({"base_plane": "front", "distance_mm": 30}, {"base_plane": "top", "distance_mm": -30}):
            result, _, _ = self.run_op(values=values)
            self.assertFalse(result["ok"])
        self.assertEqual(self.host.base.selects, [])
        self.host.FeatureManager.InsertRefPlane.assert_not_called()

    def test_lease_recheck_after_selection_prevents_write(self):
        live = Mock(side_effect=[None, None, RuntimeError("lease expired")])
        result, _, _ = self.run_op(check_live=live)
        self.assertEqual(result["error"]["message"], "lease expired")
        self.assertFalse(any(result["mutation"].values()))
        self.host.FeatureManager.InsertRefPlane.assert_not_called()
        self.assertEqual(self.host.selected, [])

    def test_unknown_identity_status_never_coerces_bool_or_float(self):
        for status in (True, False, 1.0, "1", 2):
            self.host.app.IsSame = lambda a, b: status
            result, _, _ = self.run_op()
            self.assertFalse(result["ok"])
            self.assertFalse(result["mutation"]["attempted"])
        self.host.FeatureManager.InsertRefPlane.assert_not_called()

    def test_creation_exception_is_one_attempt_and_unknown_mutation(self):
        self.host.FeatureManager.InsertRefPlane.side_effect = RuntimeError("native first")
        self.host.ClearSelection2.side_effect = RuntimeError("cleanup second")
        result, _, _ = self.run_op()
        self.assertEqual(result["error"]["message"], "native first")
        self.assertTrue(result["mutation"]["attempted"])
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.assertFalse(result["mutation"]["creation_returned"])
        self.assertEqual(result["cleanup_errors"][0]["error"], "cleanup second")
        self.host.FeatureManager.InsertRefPlane.assert_called_once()
        self.result(c.OFFSET, result)

    def test_failed_postwrite_frame_preserves_partial_feature(self):
        original = self.host.insert_plane
        def wrong(*args):
            value = original(*args)
            self.host.plane.specific.Transform.ArrayData[10] = -0.03
            return value
        self.host.FeatureManager.InsertRefPlane.side_effect = wrong
        result, plane, _ = self.run_op()
        self.assertFalse(result["ok"])
        self.assertIs(plane, self.host.plane)
        self.assertTrue(all(result["mutation"].values()))
        self.host.FeatureManager.InsertRefPlane.assert_called_once()

    def test_definition_accepts_exact_base_feature_without_plane_cast(self):
        plane = self.create()
        data = plane.GetDefinition
        data.Reference = lambda i: self.host.base if i == 0 else None
        with patch.object(h, "as_plane", side_effect=AssertionError("feature cast")):
            h.definition(self.host.app, self.host, plane, self.host.base, lambda name, fn: fn())
        with patch.object(h, "_same", side_effect=[True, False]), self.assertRaisesRegex(
                ValueError, "asymmetric"):
            h.definition(self.host.app, self.host, plane, self.host.base, lambda name, fn: fn())
        self.assertEqual(data.AccessSelections.call_count, data.ReleaseSelectionAccess.call_count)

    def test_definition_unknown_mask_distance_direction_and_base_refuse(self):
        plane = self.create()
        data = plane.GetDefinition
        originals = {name: getattr(data, name) for name in ("Constraint", "AngleOrDistance", "ReversedReferenceDirection", "Reference")}
        cases = (("Constraint", lambda i: [264, 0, 0][i]), ("Constraint", lambda i: [8, True, 0][i]),
                 ("AngleOrDistance", lambda i: 30), ("ReversedReferenceDirection", lambda i: 0),
                 ("ReversedReferenceDirection", lambda i: True),
                 ("Reference", lambda i: self.host.features[0].specific if i == 0 else None),
                 ("Reference", lambda i: self.host.base.specific))
        for field, value in cases:
            with self.subTest(field=field):
                setattr(data, field, value)
                result, _, _ = self.run_op(c.INSPECT, {"feature_id": "f-abcdef"}, plane=plane)
                self.assertFalse(result["ok"])
                setattr(data, field, originals[field])
        self.assertEqual(data.AccessSelections.call_count, data.ReleaseSelectionAccess.call_count)

    def test_inspection_never_enters_rollback_even_for_missing_reference(self):
        plane = self.create()
        data = plane.GetDefinition
        data.AccessSelections.reset_mock()
        data.ReleaseSelectionAccess.reset_mock()
        for available in (True, False):
            if not available:
                data.Reference = lambda i: None
            result, _, _ = self.run_op(c.INSPECT, {"feature_id": "f-abcdef"}, plane=plane)
            self.assertEqual(result["ok"], available, result)
            self.assertFalse(result["mutation"]["may_have_changed"])
            data.AccessSelections.assert_not_called()
            data.ReleaseSelectionAccess.assert_not_called()

    def test_access_refusal_does_not_release_unowned_access(self):
        plane = self.create()
        data = plane.GetDefinition
        data.AccessSelections.return_value = False
        cleanup = Mock()
        with self.assertRaisesRegex(ValueError, "refused selection access"):
            h.definition(self.host.app, self.host, plane, self.host.base, cleanup, postwrite=True)
        cleanup.assert_not_called()

    def test_definition_first_error_survives_release_failure(self):
        plane = self.create()
        plane.GetDefinition.Constraint = Mock(side_effect=RuntimeError("definition first"))
        plane.GetDefinition.ReleaseSelectionAccess.side_effect = RuntimeError("release second")
        failures = []
        def cleanup(stage, fn):
            try:
                fn()
            except RuntimeError as error:
                failures.append((stage, str(error)))
        with self.assertRaisesRegex(RuntimeError, "definition first"):
            h.definition(self.host.app, self.host, plane, self.host.base, cleanup, postwrite=True)
        self.assertEqual(failures, [("ReleaseSelectionAccess", "release second")])

    def test_observation_stamp_drift_is_refusal_not_calibrated_away(self):
        plane = self.create()
        original = plane.GetDefinition.AngleOrDistance
        def dirty_read(index):
            self.host.dirty()
            return original(index)
        plane.GetDefinition.AngleOrDistance = dirty_read
        result, _, _ = self.run_op(c.INSPECT, {"feature_id": "f-abcdef"}, plane=plane)
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["may_have_changed"])

    def test_circle_reuses_exact_plane_without_creating_another(self):
        plane = self.create()
        for _ in range(2):
            result, _, sketch = self.run_op(c.CIRCLE, {"feature_id": "f-abcdef", "radius_mm": 5}, plane=plane)
            self.assertTrue(result["ok"], result)
            self.assertIs(sketch.specific.support, plane)
            self.result(c.CIRCLE, result)
            inspected, _, _ = self.run_op(c.SUPPORT, {"feature_id": "f-abcdef", "sketch_id": "s-abcdef"},
                                          plane=plane, sketch_feature=sketch)
            self.assertTrue(inspected["ok"], inspected)
            self.result(c.SUPPORT, inspected)
        self.host.FeatureManager.InsertRefPlane.assert_called_once()
        self.assertEqual(len(h.inventory(self.host)), 4)
        self.assertIsNone(self.host.SketchManager.ActiveSketch)
        self.assertFalse(self.host.SketchManager.AddToDB)

    def test_circle_wrong_support_stops_before_segment_creation(self):
        plane = self.create()
        with patch.object(h, "_sketch_has_plane", return_value=False):
            result, _, sketch = self.run_op(c.CIRCLE, {"feature_id": "f-abcdef", "radius_mm": 5}, plane=plane)
        self.assertFalse(result["ok"])
        self.assertIsNotNone(sketch)
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.host.SketchManager.CreateCircleByRadius.assert_not_called()
        self.assertIsNone(self.host.SketchManager.ActiveSketch)

    def test_same_name_geometry_replacement_and_foreign_plane_fail_membership(self):
        plane = self.create()
        other = Feature(self.host, "RefPlane", plane.Name, c.PLANE_FRAME.copy())
        for supplied in (other, NS(GetTypeName2="ProfileFeature")):
            result, _, _ = self.run_op(c.CIRCLE, {"feature_id": "f-abcdef", "radius_mm": 5}, plane=supplied)
            self.assertFalse(result["ok"])
            self.assertFalse(result["mutation"]["attempted"])
        self.host.SketchManager.InsertSketch.assert_not_called()

    def test_saved_token_resolves_in_new_registry_without_byte_recapture(self):
        plane = self.create()
        self.host.GetSaveFlag = False
        with patch.object(h, "saved_scope", return_value=SCOPE):
            captured, _, _ = self.run_op(c.CAPTURE, {"feature_id": "f-abcdef"}, plane=plane)
            self.assertTrue(captured["ok"], captured)
            self.result(c.CAPTURE, captured)
            self.host.IsOpenedReadOnly = True
            # Native byte encodings may change. Only the saved ORIGINAL references are replayed.
            self.host.Extension.GetPersistReference3 = Mock(side_effect=AssertionError("must not recapture"))
            resolved, actual, _ = self.run_op(c.RESOLVE, {"reference": captured["reference"]})
            self.assertTrue(resolved["ok"], resolved)
            self.assertIs(actual, plane)
            self.result(c.RESOLVE, resolved)
            self.host.Extension.GetPersistReference3.assert_not_called()

    def test_reference_scope_config_file_or_path_mismatch_before_native_resolution(self):
        self.create()
        self.host.GetSaveFlag, self.host.IsOpenedReadOnly = False, True
        for changes in (dict(configuration="Other"), dict(file_sha256="b" * 64), dict(document_path=r"c:\other.sldprt")):
            with self.subTest(changes=changes), patch.object(h, "saved_scope", return_value=dict(SCOPE, **changes)), \
                    patch.object(h, "resolve_verified_reference") as resolve:
                result, _, _ = self.run_op(c.RESOLVE, {"reference": token()})
                self.assertFalse(result["ok"])
                resolve.assert_not_called()

    def test_dirty_or_writable_resolve_refused(self):
        self.create()
        result, _, _ = self.run_op(c.RESOLVE, {"reference": token()})
        self.assertFalse(result["ok"])
        self.host.IsOpenedReadOnly = True
        result, _, _ = self.run_op(c.RESOLVE, {"reference": token()})
        self.assertFalse(result["ok"])

    def test_native_resolution_status_null_unknown_layer_and_deleted_refuse(self):
        self.create()
        self.host.GetSaveFlag, self.host.IsOpenedReadOnly = False, True
        for raw in ((None, 0), (self.host.plane, True), (self.host.plane, 0.0),
                    (self.host.plane, 4), (self.host.plane, 2147483647), (self.host.plane.specific, 0)):
            with self.subTest(raw=raw), patch.object(h, "saved_scope", return_value=SCOPE), \
                    patch.object(refs, "_resolve_native", return_value=raw):
                result, _, _ = self.run_op(c.RESOLVE, {"reference": token()})
                self.assertFalse(result["ok"])


class ContractTests(unittest.TestCase):
    def test_all_routes_and_context(self):
        values = {"plane.list": {}, "plane.create": dict(base_id="f-abcdef", second_id="f-ghjkmn"),
                  "plane.set-offset": dict(feature_id="f-ghjkmn", base_id="f-abcdef",
                                           expected_offset_mm=-3, signed_offset_mm=4),
                  c.OFFSET: dict(base_plane="top", distance_mm=30), c.CIRCLE: dict(feature_id="f-abcdef", radius_mm=5),
                  c.INSPECT: dict(feature_id="f-abcdef"), c.CAPTURE: dict(feature_id="f-abcdef"),
                  c.RESOLVE: dict(reference=token()), c.SUPPORT: dict(feature_id="f-abcdef", sketch_id="s-abcdef")}
        parser, client = build_parser(), Client()
        with patch("swcli.mcp.call_daemon", return_value=dict(api_version="swcli/v1", request_id="test", success=True,
                    duration_ms=0, result={"ok": True})) as transport, patch("swcli.mcp.DaemonManager") as manager:
            bridge = DaemonBridge(session_id="p7")
            for name, params in values.items():
                with self.subTest(operation=name):
                    context = CONTEXT if name in c.WRITES else dict(CONTEXT, lease_id=None)
                    validate_operation_request(name, params, **context)
                    argv = name.split(".")
                    for key, value in params.items():
                        argv += [str(value)] if key in ("feature_id", "sketch_id", "reference") else ["--" + key.replace("_", "-"), str(value)]
                    argv += ["--document", CONTEXT["document_id"], "--if-update-stamp", "12", "--json"]
                    if name in c.WRITES: argv += ["--lease", CONTEXT["lease_id"]]
                    self.assertEqual(_typed_operation(parser.parse_args(argv)),
                                     (name, params, True, context["document_id"], 12, context["lease_id"]))
                    namespace, method = name.split(".")
                    with patch.object(client, "_execute") as execute:
                        getattr(getattr(client, namespace), method.replace("-", "_"))(**params, **context)
                    execute.assert_called_once_with(name, params, request_id=None, **context)
                    transport.reset_mock()
                    bridge.call("execute", dict(operation=name, parameters=params, **{
                        key: value for key, value in context.items() if value is not None}))
                    self.assertEqual(transport.call_args.args, (name, params))
                    self.assertFalse(OPERATION_CATALOG[name].temporary_activation)
            manager.return_value.start.assert_not_called()

    def test_bad_inputs_rejected_by_contract(self):
        for key, values in (("distance_mm", [0, -30, 0.03, 30.000001, True, "30", float("nan"), float("inf")]),
                            ("base_plane", ["front", "right", "Top", None])):
            for value in values:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    validate_operation_request(c.OFFSET, dict(base_plane="top", distance_mm=30, **{}) | {key: value}, **CONTEXT)
        for value in (0, 5.01, True, "5", float("nan")):
            with self.assertRaises(ValueError):
                validate_operation_request(c.CIRCLE, dict(feature_id="f-abcdef", radius_mm=value), **CONTEXT)
        for key in CONTEXT:
            with self.assertRaises(ValueError):
                validate_operation_request(c.OFFSET, dict(base_plane="top", distance_mm=30), **dict(CONTEXT, **{key: None}))
        with self.assertRaises(ValueError):
            validate_operation_request(c.OFFSET, dict(base_plane="top", distance_mm=30, flip=True), **CONTEXT)

    def test_token_strict_decoder(self):
        self.assertEqual(c.decode_reference(token())["scope"], c.SCOPE)
        payload = c.decode_reference(token())
        for key, value in (("version", True), ("scope", "unknown"), ("file_sha256", "x"),
                           ("configuration", ""), ("plane", payload["base"]), ("plane", "!"),
                           ("document_path", "relative.sldprt")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                c.encode_reference(dict(payload, **{key: value}))
        for raw in ("{}", '{"version":1,"version":1}', '{"version":NaN}', "[]"):
            with self.assertRaises(ValueError):
                c.decode_reference("swplane1." + _b64(raw.encode("ascii")))
        for raw in ("swref1.x", token() + "=", "swplane1." + "x" * 240000):
            with self.assertRaises(ValueError): c.decode_reference(raw)

    def test_stale_write_is_rejected_before_lease_activation_or_host(self):
        for op, params in ((c.OFFSET, dict(base_plane="top", distance_mm=30)),
                           (c.CIRCLE, dict(feature_id="f-abcdef", radius_mm=5))):
            with self.subTest(operation=op), patch.object(h, "run") as host:
                registry = Mock()
                registry.describe.return_value = dict(update_stamp=11)
                result = operations.execute_operation(object(), op, params, documents=registry, **CONTEXT)
                validate_operation_result(op, result)
                self.assertFalse(result["ok"])
                self.assertEqual(result["error"]["type"], "DocumentUpdateConflict")
                self.assertEqual(result["mutation"], dict(attempted=False, creation_returned=False,
                                                        may_have_changed=False))
                self.assertEqual(result["cleanup_errors"], [])
                registry.require_lease.assert_not_called()
                registry.temporarily_activate.assert_not_called()
                registry.resolve_feature.assert_not_called()
                host.assert_not_called()

    def test_missing_postflight_evidence_stays_uncertain_even_for_conflict(self):
        result = preserve_failure(c.OFFSET, None, operations.DocumentUpdateConflict("late conflict"))
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.assertTrue(result["mutation"]["attempted"])

    def test_foreign_handle_rejected_before_activation(self):
        for name, params, resolver, error in (
            (c.INSPECT, dict(feature_id="f-abcdef"), "resolve_feature", FeatureNotFound),
            (c.CIRCLE, dict(feature_id="f-abcdef", radius_mm=5), "resolve_feature", FeatureNotFound),
            (c.SUPPORT, dict(feature_id="f-abcdef", sketch_id="s-abcdef"), "resolve_sketch", SketchNotFound),
        ):
            with self.subTest(name=name), patch.object(h, "run") as host:
                registry = Mock()
                registry.describe.return_value = dict(update_stamp=12)
                getattr(registry, resolver).side_effect = error("foreign handle")
                context = dict(CONTEXT)
                if name != c.CIRCLE:
                    context.pop("lease_id")
                result = operations.execute_operation(object(), name, params, documents=registry, **context)
                validate_operation_result(name, result)
                self.assertFalse(result["ok"])
                self.assertEqual(result["error"]["type"], error.__name__)
                self.assertEqual(result["mutation"], dict(attempted=False, creation_returned=False,
                                                         may_have_changed=False))
                self.assertEqual(result["cleanup_errors"], [])
                registry.temporarily_activate.assert_not_called()
                host.assert_not_called()
                if name == c.CIRCLE:
                    registry.require_lease.assert_called_once()

    def test_malformed_result_preserves_first_error_mutation_and_cleanup(self):
        source = dict(ok=False, action=c.OFFSET, mutation=dict(attempted=True, creation_returned=True, may_have_changed=True),
                      plane={"plane_to_model": [float("nan")]}, partial_feature_id="f-abcdef",
                      error=dict(type="FirstError", message="first", stage="native"),
                      cleanup_errors=[dict(stage="cleanup", error="second")])
        failed = preserve_failure(c.OFFSET, source, RuntimeError("third"))
        self.assertEqual(failed["error"], source["error"])
        self.assertEqual(failed["mutation"], source["mutation"])
        self.assertEqual(failed["cleanup_errors"][0], source["cleanup_errors"][0])
        self.assertEqual(failed["partial_feature_id"], "f-abcdef")
        validate_operation_result(c.OFFSET, failed)

    def test_mcp_invalid_request_never_dispatches(self):
        with patch("swcli.mcp.call_daemon") as call, patch("swcli.mcp.DaemonManager"):
            bridge = DaemonBridge(session_id="p7")
            result = bridge.call("execute", dict(operation=c.OFFSET, parameters=dict(base_plane="top", distance_mm=-30), **CONTEXT))
            self.assertFalse(result["success"])
            call.assert_not_called()


class RunnerTests(unittest.TestCase):
    def load_runner(self):
        import importlib.util
        from pathlib import Path
        path = Path(__file__).resolve().parents[1] / "scripts/ci/verify-reference-planes-public.py"
        spec = importlib.util.spec_from_file_location("p7_runner_test", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_reader_and_writer_driver_contains_no_native_lifecycle_dispatch(self):
        import inspect
        source = inspect.getsource(self.load_runner())
        for forbidden in ("DaemonManager(", "daemon.shutdown", "Dispatch(", "DispatchEx(",
                          "taskkill", "Stop-Process", "ssh ", "workflow run"):
            self.assertNotIn(forbidden, source)
        self.assertIn('manifest["reference"]', source)
        self.assertIn('manifest["writer_runtime"]["daemon_sw_pid"]', source)

    def test_native_runner_never_accepts_unknown_transport_as_negative(self):
        import tempfile
        from pathlib import Path
        from swcli.sdk.runtime import ProtocolError, TransportError
        module = self.load_runner()
        with tempfile.TemporaryDirectory() as root:
            args = NS(endpoint="127.0.0.1:18495", output_dir=str(Path(root) / "receipt"), route="sdk", phase="writer", candidate_sha="candidate")
            runner = module.Runner(args)
            for error in (ProtocolError(c.OFFSET, "test", {}, ValueError("bad")),
                          TransportError(c.OFFSET, "test", TimeoutError("unknown"))):
                with patch.object(runner.client.plane, "offset", side_effect=error):
                    with self.assertRaises(type(error)):
                        runner.invoke(c.OFFSET, dict(base_plane="top", distance_mm=30), negative=True, **CONTEXT)
            with patch.object(runner.client.plane, "offset", side_effect=ValueError("local invalid distance")):
                self.assertEqual(runner.invoke(c.OFFSET, dict(base_plane="top", distance_mm=-30), negative=True, **CONTEXT), {})
            self.assertEqual(len(list(Path(args.output_dir).glob("*.json"))), 3)

    def test_malformed_receipt_fallback_is_still_schema_valid_and_conservative(self):
        for original in ({"error": None, "cleanup_errors": None},
                         {"mutation": dict(attempted=False, creation_returned=True, may_have_changed=False)}):
            repaired = preserve_failure(c.OFFSET, original, ValueError("cannot serialize"))
            self.assertTrue(repaired["mutation"]["may_have_changed"])
            validate_operation_result(c.OFFSET, repaired)


if __name__ == "__main__":
    unittest.main()
