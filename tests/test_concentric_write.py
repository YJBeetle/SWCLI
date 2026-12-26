"""Reversed creation, postflight identity and independent reopen controls."""
from copy import copy, deepcopy
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from swcli import cli, mcp
from swcli.assembly_mate_contracts import CREATE, OPERATION, TARGETS
from swcli.concentric_reference import validate_reply
from swcli.hosts.windows_assembly_target_observation import AssemblyTargetObservationError
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client
import test_assembly_mate_creation as fixture


class ReversedConcentricTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.AssemblyMateCreationTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.doc, self.rows = self.f.doc, self.f.mates
        self.doc.CreateMate.side_effect = self.solve
        self.context = dict(self.f.context)
        self.context.pop("session_id")
        self.values = dict(self.f.values("concentric", 1), alignment="anti-aligned")

    def solve(self, draft):
        self.assertEqual(draft.MateAlignment, 1)
        self.assertIs(draft.LockRotation, False)
        feature = self.f.create_native(draft)
        feature.GetSpecificFeature2.Alignment = 1
        for rows in self.rows.returned:
            rows[1].Alignment = 1
        self.rows.f.components[1].Transform2 = SimpleNamespace(
            ArrayData=[-1,0,0, 0,1,0, 0,0,-1, 0,0,.031, 1,0,0,0])
        return feature

    def create(self):
        result = self.f.call(CREATE, self.values)
        self.assertTrue(result["ok"], result)
        self.assertTrue(all(result["mutation"].values()))
        self.assertEqual(result["mate"]["alignment"], "anti-aligned")
        self.doc.CreateMate.assert_called_once()
        self.doc.Save3.assert_not_called()
        self.assertEqual(result["concentric_reference"]["transforms"][1][11], .031)
        return result

    def read(self, ref):
        self.doc.GetSaveFlag = False
        self.doc.IsOpenedReadOnly = True
        return self.f.call(OPERATION, {"concentric_reference":ref}, expected_update_stamp=8)

    def test_rebind_only_on_clean_readonly_and_reject_changed_identity(self):
        reference = self.create()["concentric_reference"]
        self.doc.GetSaveFlag = False
        with self.assertRaisesRegex(AssemblyTargetObservationError, "only aligned"):
            self.f.call(TARGETS, {}, expected_update_stamp=8)
        result = self.read(reference)
        self.assertEqual(result["concentric_reference"], reference)
        self.assertFalse(result["read_gate"]["write_authorized"])
        for key in ("assembly_path", "configuration", "source_path", "source_configuration", "mate_name"):
            with self.subTest(key=key), self.assertRaisesRegex(AssemblyTargetObservationError, "context"):
                self.read(dict(reference, **{key:"wrong"}))
        altered = deepcopy(reference)
        altered["transforms"][1][11] += .01
        with self.assertRaisesRegex(AssemblyTargetObservationError, "pose"):
            self.read(altered)
        refs = deepcopy(reference["references"])
        refs["fixed_face"], refs["floating_face"] = refs["floating_face"], refs["fixed_face"]
        with self.assertRaisesRegex(AssemblyTargetObservationError, "endpoint"):
            self.read(dict(reference, references=refs))
        refs["feature"] = "ZmVhdHVyZS0w"  # Native reference for the other MateGroup feature.
        with self.assertRaisesRegex(AssemblyTargetObservationError, "feature differs"):
            self.read(dict(reference, references=refs))
        self.doc.CreateMate.assert_called_once()

    def test_source_identity_and_first_mate_only(self):
        with patch.object(self.rows.f.components[1], "GetModelDoc2", lambda: copy(self.rows.part)):
            result = self.f.call(CREATE, self.values)
            self.assertFalse(result["mutation"]["attempted"])
        surface = self.rows.f.source_faces[0].GetSurface()
        surface.IsPlane, surface.IsCylinder = False, True
        result = self.f.call(CREATE, dict(self.f.values("concentric", 1), alignment="anti-aligned"))
        self.assertIn("unambiguous", result["error"]["message"])
        self.doc.CreateMateData.assert_not_called()
        self.doc.CreateMate.assert_not_called()
        surface.IsPlane, surface.IsCylinder = True, False
        self.doc.CreateMate.side_effect = self.f.create_native
        self.assertTrue(self.f.call(CREATE, self.f.values())["ok"])
        self.doc.GetSaveFlag = False
        self.f.context["expected_update_stamp"] = 8
        result = self.f.call(CREATE, dict(self.f.values("concentric", 1), alignment="anti-aligned"))
        self.assertFalse(result["mutation"]["attempted"])
        self.doc.CreateMate.assert_called_once()

    def test_wrong_signed_axis_after_create_preserves_uncertain_write(self):
        def wrong_axis(draft):
            feature = self.solve(draft)
            self.rows.f.components[1].Transform2.ArrayData[0] = 1
            self.rows.f.components[1].Transform2.ArrayData[8] = 1
            return feature
        self.doc.CreateMate.side_effect = wrong_axis
        result = self.f.call(CREATE, self.values)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["type"], "MateSolveFailed")
        self.assertTrue(all(result["mutation"].values()))
        self.assertNotIn("concentric_reference", result)
        self.doc.CreateMate.assert_called_once()
        self.doc.Save3.assert_not_called()

    def test_wrong_native_alignment_after_create(self):
        self.doc.CreateMate.side_effect = self.f.create_native
        result = self.f.call(CREATE, self.values)
        self.assertFalse(result["ok"])
        self.assertIn("alignment differs", result["error"]["message"])
        self.assertTrue(all(result["mutation"].values()))
        self.doc.CreateMate.assert_called_once()

    def test_requests_replies_and_transports(self):
        for changes in (dict(kind="coincident"), dict(alignment=True), dict(floating_face_index=0)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_operation_request(CREATE, dict(self.values, **changes), **self.context)
        created = self.create()
        reference = created["concentric_reference"]
        for bad in ({"transforms":[[0]*16]*2}, {"references":dict(reference["references"], feature="AB==")}):
            with self.assertRaises(ValueError):
                validate_operation_request(OPERATION, {"concentric_reference":dict(reference, **bad)}, **self.context)
        for key in ("mate", "concentric_reference"):
            bad = deepcopy(created)
            del bad[key]
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(CREATE, bad)
        listed = self.read(reference)
        for op, args, params, result, stamp in (
                (CREATE, ["create", "concentric", "--alignment", "anti-aligned",
                          "--fixed-face-index", "1", "--floating-face-index", "1",
                          "--snapshot-id", self.values["snapshot_id"]], self.values, created, 7),
                (OPERATION, ["list", "--concentric-reference", json.dumps(reference)],
                 {"concentric_reference":reference}, listed, 8)):
            ctx = dict(self.context, expected_update_stamp=stamp)
            argv = cli.build_parser().parse_args(["assembly", "mates", *args,
                "--document", ctx["document_id"], "--if-update-stamp", str(stamp), "--lease", ctx["lease_id"], "--json"])
            self.assertEqual(cli._typed_operation(argv), (op, params, True, ctx["document_id"], stamp, ctx["lease_id"]))
            reply = dict(api_version="swcli/v1", request_id="reverse", success=True, duration_ms=1, result=result)
            with patch("swcli.sdk.client.call_daemon", return_value=reply) as wire:
                method = getattr(Client(session_id="mates").assembly.mates, args[0])
                self.assertTrue(method(**ctx, **params, request_id="reverse").success)
                self.assertEqual(wire.call_args.args, (op, params))
            with patch.object(mcp, "call_daemon", return_value=reply) as wire:
                bridge = mcp.DaemonBridge(session_id="mates")
                self.assertTrue(bridge.call("execute", dict(operation=op, parameters=params,
                                                           request_id="reverse", **ctx))["success"])
                self.assertEqual(wire.call_args.args, (op, params))
            request = dict(session_id="mates", request_id="reverse", parameters=params, **ctx)
            with self.assertRaises(ValueError):
                validate_reply(op, reply, dict(request, parameters=dict(params, alignment="aligned")
                                               if op == CREATE else {}))


class ConcentricProofScriptTests(unittest.TestCase):
    def test_independent_pose_check_rejects_same_axis_and_radial_drift(self):
        import sys
        from pathlib import Path
        with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1]/"scripts/ci"), *sys.path]):
            import verify_concentric_130 as proof
        fixed = [1,0,0, 0,1,0, 0,0,1, .012,.01,0, 1,0,0,0]
        # Nonzero source-axis point ensures that the local translation matters.
        moving = [-1,0,0, 0,1,0, 0,0,-1, .016,.01,.029, 1,0,0,0]
        cylinder = {"axis_point_mm":[2,0,0], "axis_direction":[0,0,1]}
        result = proof.check_pose({"transforms":[fixed, moving]}, cylinder)
        self.assertEqual(result["signed_dot"], -1)
        self.assertAlmostEqual(result["offset_mm"], 0)
        moving[10] += .01
        for other in (moving, fixed):
            with self.assertRaises(ValueError):
                proof.check_pose({"transforms":[fixed, other]}, cylinder)
