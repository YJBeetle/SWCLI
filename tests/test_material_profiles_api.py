"""Material profiles use the live sketch-local groups across all three clients."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import math
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from swcli import cli
from swcli.daemon import operations
from swcli.hosts.windows_sketch_inspection import inspect_sketch_windows
from swcli.mcp import DaemonBridge
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client, ProtocolError
from test_sdk import document, envelope
from test_windows_sketch_loops import populate

OP = "sketch.inspect"
OWNER = "material-client"
SKETCH = "s-ab12cd"
DOC = "d-ab12cd"
REF = (OWNER, DOC, SKETCH, 12)
PARAMS = dict(sketch_id=SKETCH, material_profiles=True, max_segments=256)
CONTEXT = dict(document_id=DOC, expected_update_stamp=12, request_id="test-profiles")


def fixture():
    sketch = populate(NS(GetConstrainedStatus=2, ModelToSketchTransform=NS(
        ArrayData=[1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0])))
    for c in sketch.GetSketchContours:
        c.Sketch = sketch
    feature = NS(Name="Profile", GetID=1, GetTypeName2="ProfileFeature",
                 GetSpecificFeature2=sketch, GetOwnerFeature=None, GetNextFeature=None,
                 GetFirstSubFeature=None, GetNextSubFeature=None)
    doc = NS(GetType=1, FirstFeature=feature, SketchManager=NS(ActiveSketch=None), GetUpdateStamp=12)
    return NS(app=NS(IsSame=lambda a, b: int(a is b)), document=doc, sketch_feature=feature)


def inspect(host, scope=REF, **kw):
    return inspect_sketch_windows(**vars(host), reference_scope=scope, material_profiles=True, **kw)


def receipt():
    result = inspect(fixture())
    assert result["ok"], result
    result["sketch"]["sketch_id"] = SKETCH
    result.update(document=document(12), session_id=OWNER)
    return result


class ProfileTests(unittest.TestCase):
    def test_saved_fixture_checker_catches_swapped_holes_and_area(self):
        from swcli.material_profile_replies import describe_profiles, profile_index
        from test_verify_loops_sdk import geometry, inspection
        with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
            from verify_material_profiles import verify_groups

        edges = geometry()[1]
        for reverse in (True, False):
            info = inspection(True, reverse=reverse)
            for row in info["segments"]:
                i = int(row["references"]["segment"][3:], 16) - 1010
                if i < 8:
                    row.update({k: v for k, v in edges[i].items() if k in ("length_mm", "rotation")})
            info["material_profiles"] = describe_profiles(
                profile_index(info["segments"], info["model_to_sketch_transform"], REF))
            a, b = verify_groups(info, info["sketch"])
            a["hole_contour_ids"], b["hole_contour_ids"] = b["hole_contour_ids"], a["hole_contour_ids"]
            with self.assertRaises(ValueError):
                verify_groups(info, info["sketch"])
            a["hole_contour_ids"], b["hole_contour_ids"] = b["hole_contour_ids"], a["hole_contour_ids"]
            a["net_area_mm2"] += .001
            with self.assertRaises(ValueError):
                verify_groups(info, info["sketch"])

    def test_groups_use_native_members_and_are_independent_of_enumeration(self):
        host = fixture()
        sketch = host.sketch_feature.GetSpecificFeature2
        retained = {}
        info = inspect(host, profile_bindings=retained)
        self.assertTrue(info["ok"], info)
        groups = sorted(info["material_profiles"], key=lambda p: len(p["hole_contour_ids"]))
        self.assertEqual([len(p["hole_contour_ids"]) for p in groups], [1, 2])
        self.assertAlmostEqual(groups[0]["net_area_mm2"], 64 - 4 * math.pi)
        self.assertAlmostEqual(groups[0]["perimeter_mm"], 32 + 4 * math.pi)
        self.assertAlmostEqual(groups[1]["net_area_mm2"], 16 * math.pi)
        self.assertAlmostEqual(groups[1]["perimeter_mm"], 12 + 10 * math.pi)
        self.assertEqual(len(retained["contours"]), 5)
        self.assertEqual(len(retained["members"]), 9)
        self.assertEqual(set(retained["profiles"]), {p["profile_id"] for p in groups})
        sketch.GetSketchSegments.reverse()
        sketch.GetSketchContours.reverse()
        for contour in sketch.GetSketchContours:
            contour.GetSketchSegments.reverse()
        observed = inspect(host)
        self.assertEqual(info["material_profiles"], observed["material_profiles"])
        usual = inspect_sketch_windows(**vars(host), reference_scope=REF)
        self.assertNotIn("material_profiles", usual)
        for a, b in zip(observed["segments"], usual["segments"]):
            self.assertEqual(a["references"], b["references"])
            self.assertNotIn("length_mm", b)
            self.assertNotIn("rotation", b)

    def test_scope_change_never_reuses_material_profile(self):
        original = {p["profile_id"] for p in receipt()["material_profiles"]}
        for i, replacement in enumerate(("other", "d-aaaaaa", "s-123456", 13)):
            host = fixture()
            scope = list(REF)
            scope[i] = replacement
            host.document.GetUpdateStamp = scope[-1]
            updated = inspect(host, scope)["material_profiles"]
            self.assertFalse(original.intersection(p["profile_id"] for p in updated))

    def test_unknown_or_changed_context_does_not_publish_ids_or_handles(self):
        for field, value in (("stamp", 13), ("active", object()), ("owner", object()),
                             ("rotation", True), ("length", float("nan")), ("z", .01),
                             ("construction", 0), ("is3d", True), ("constraint", 4),
                             ("coordinate", False), ("matrix", True)):
            host = fixture()
            sk = host.sketch_feature.GetSpecificFeature2
            arc = next(s for s in sk.GetSketchSegments if hasattr(s, "GetRotationDir"))
            if field == "stamp":
                host.document.GetUpdateStamp = value
            elif field == "active":
                host.document.SketchManager.ActiveSketch = value
            elif field == "owner":
                sk.GetSketchContours[-1].Sketch = value
            elif field == "rotation":
                arc.GetRotationDir = value
            elif field == "length":
                arc.GetLength = value
            elif field == "z":
                arc.GetCenterPoint2.Z = value
            elif field == "coordinate":
                arc.GetCenterPoint2.X = value
            elif field == "matrix":
                sk.ModelToSketchTransform.ArrayData[0] = value
            elif field == "construction":
                arc.ConstructionGeometry = value
            elif field == "is3d":
                sk.Is3D = value
            else:
                sk.GetConstrainedStatus = value
            bindings = {}
            with self.subTest(field=field):
                result = inspect(host, profile_bindings=bindings)
                self.assertFalse(result["ok"], result)
                self.assertNotIn("material_profiles", result)
                self.assertEqual(bindings, {})

    def test_recompute_before_trusting_a_group(self):
        original = receipt()
        validate_operation_result(OP, original)
        for change in ("stamp", "duplicate", "foreign", "area", "length", "forgotten", "direction", "stale"):
            r = deepcopy(original)
            one, two = r["material_profiles"]
            if change == "stamp":
                r["document"]["update_stamp"] += 1
            elif change == "duplicate":
                two.update(one)
            elif change == "foreign":
                two["hole_contour_ids"][0] = one["hole_contour_ids"][0]
            elif change == "area":
                one["net_area_mm2"] += .1
            elif change == "length":
                next(row for row in r["segments"] if row["type_code"] == 0)["length_mm"] += 1
            elif change == "direction":
                next(row for row in r["segments"] if "rotation" in row)["rotation"] *= -1
            elif change == "stale":
                r["sketch"]["sketch_id"] = "s-cccccc"
            else:
                del r["material_profiles"]
            with self.subTest(change=change), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, r)

    def test_daemon_binds_result_and_guards_stamp_after_descriptor(self):
        host = fixture()
        registry = NS(resolve_sketch=lambda entry, sk: host.sketch_feature,
                      describe=lambda entry, session_id: document(12))
        context = NS(app=host.app, documents=registry, session_id=OWNER,
                     entry=NS(document_id=DOC, document=host.document))
        self.assertEqual(operations.sketch_inspect(context, PARAMS), receipt())
        registry.describe = lambda entry, session_id: document(13)
        with self.assertRaises(operations.DocumentUpdateConflict):
            operations.sketch_inspect(context, PARAMS)


class ProfileTransports(unittest.TestCase):
    def setUp(self):
        env = patch.dict("os.environ", {}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.client = Client(session_id=OWNER)
        self.bridge = DaemonBridge(session_id=OWNER)
        self.args = ["--session", OWNER, "--request-id", "test-profiles", "sketch", "inspect", SKETCH,
                     "--material-profiles", "--max-segments", "256", "--document", DOC,
                     "--if-update-stamp", "12", "--json"]

    def test_clients_request_same_selection_free_inspection(self):
        result = receipt()
        raw = envelope(result, request_id=CONTEXT["request_id"])
        with patch("swcli.cli.call_daemon", return_value=deepcopy(raw)) as command, redirect_stdout(StringIO()) as out:
            self.assertEqual(cli.main(self.args), 0, out.getvalue())
            self.assertEqual(json.loads(out.getvalue()), dict(result, request_id=CONTEXT["request_id"]))
        with patch("swcli.sdk.client.call_daemon", return_value=deepcopy(raw)) as sdk:
            self.assertEqual(self.client.sketch.inspect(**PARAMS, **CONTEXT).require_result(), result)
        with patch("swcli.mcp.call_daemon", return_value=deepcopy(raw)) as mcp:
            self.assertEqual(self.bridge.call("execute", dict(operation=OP, parameters=PARAMS, **CONTEXT)), raw)
        for transport in (command, sdk, mcp):
            transport.assert_called_once()
            self.assertEqual(transport.call_args.args, (OP, PARAMS))
            for key, value in dict(CONTEXT, session_id=OWNER).items():
                self.assertEqual(transport.call_args.kwargs[key], value)
            self.assertIsNone(transport.call_args.kwargs.get("lease_id"))

    def test_clients_reject_silently_ignored_option(self):
        result = receipt()
        del result["material_profiles"]
        for row in result["segments"]:
            row.pop("length_mm", None)
            row.pop("rotation", None)
        validate_operation_result(OP, result)
        raw = envelope(result, request_id=CONTEXT["request_id"])
        with patch("swcli.cli.call_daemon", return_value=deepcopy(raw)), redirect_stdout(StringIO()):
            self.assertEqual(cli.main(self.args), 1)
        with patch("swcli.sdk.client.call_daemon", return_value=deepcopy(raw)), self.assertRaises(ProtocolError):
            self.client.sketch.inspect(**PARAMS, **CONTEXT)
        with patch("swcli.mcp.call_daemon", return_value=deepcopy(raw)):
            self.assertFalse(self.bridge.call("execute", dict(operation=OP, parameters=PARAMS, **CONTEXT))["success"])

    def test_reject_unrequested_or_wrong_document_profiles(self):
        raw = envelope(receipt(), request_id=CONTEXT["request_id"])
        for options in (dict(PARAMS, material_profiles=False), dict(PARAMS, sketch_id="s-xxxxx1"),
                        dict(PARAMS, max_segments=8), dict(PARAMS, circle_relations=True)):
            with patch("swcli.sdk.client.call_daemon", return_value=deepcopy(raw)), self.assertRaises(ProtocolError):
                self.client.sketch.inspect(**options, **CONTEXT)
        for changes in (dict(document_id="d-abc123"), dict(expected_update_stamp=11)):
            with patch("swcli.sdk.client.call_daemon", return_value=deepcopy(raw)), self.assertRaises(ProtocolError):
                self.client.sketch.inspect(**PARAMS, **dict(CONTEXT, **changes))
