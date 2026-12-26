"""Display triangle traversal, omissions and transport correlation."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import unittest
from unittest import mock

import test_surface_page as fixtures
from swcli import PROTOCOL_VERSION, cli, mcp
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client, ProtocolError
from swcli.surface_page import OP
from swcli.surface_tessellation import TRIANGLE_LIMIT


TRIANGLE = (0., 0., 0., .002, 0., 0., 0., .001, 0.)


class SurfaceTessellationTests(unittest.TestCase):
    def setUp(self):
        f = self.f = fixtures.SurfacePageTests()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.ctx = dict(document_id=f.entry.document_id, expected_update_stamp=12)
        self.raw = []
        for body in f.bodies:
            for face in body.faces:
                raw = mock.Mock()
                raw.GetIDsOfNames.side_effect = {"GetTessTriangleCount": 7, "GetTessTriangles": 8}.__getitem__
                raw.InvokeTypes.side_effect = lambda member, *args: 1 if member == 7 else TRIANGLE
                self.raw.append(raw)
                face._oleobj_ = raw

    def page(self, **kw):
        result = self.f.read(tessellation=True, **kw)
        self.assertTrue(result["ok"], result)
        validate_operation_result(OP, result)
        return result

    def test_mapping_true_no_conversion_and_part_model_area(self):
        a = self.page(page_size=2)
        mesh = a["tessellation"]
        self.assertTrue(mesh["page_complete"])
        self.assertEqual(mesh["triangle_count"], 2)
        self.assertEqual(mesh["unit"], "mm")
        self.assertEqual(mesh["coordinate_system"], "part-model")
        self.assertEqual(mesh["accuracy"], "display-no-error-bound")
        self.assertEqual(mesh["faces"][0]["triangles_mm"], [[[0, 0, 0], [2, 0, 0], [0, 1, 0]]])
        self.assertEqual([f["area_delta_mm2"] for f in mesh["faces"]], [0, -1])
        self.assertEqual(self.raw[0].InvokeTypes.call_args_list,
                         [mock.call(7, 0, 1, (3, 0), ()), mock.call(8, 0, 1, (12, 0), ((11, 1),), True)])
        b = self.page(cursor=a["next_cursor"])
        self.assertEqual([(f["body_index"], f["face_index"]) for f in b["tessellation"]["faces"]],
                         [(0, 2), (1, 0)])
        self.f.app.ActivateDoc3.assert_not_called()

    def test_fragment_empty_malformed_and_native_error_are_not_dropped(self):
        self.f.bodies[0].faces[0].GetArea = lambda: 5.84e-9
        self.raw[0].InvokeTypes.side_effect = [0]
        self.raw[1].InvokeTypes.side_effect = [2, TRIANGLE]
        self.raw[2].InvokeTypes.side_effect = [1, RuntimeError("missing mesh")]
        self.raw[3].InvokeTypes.side_effect = [1, [float("nan")] * 9]
        self.raw[4].InvokeTypes.side_effect = [2, TRIANGLE + (0.,)*9]
        result = self.page()
        mesh = result["tessellation"]
        self.assertAlmostEqual(result["faces"][0]["face"]["area_mm2"], .00584)
        self.assertEqual([f["status"] for f in mesh["faces"]],
                         ["empty", "count-mismatch", "triangles-unavailable", "invalid-coordinate", "degenerate"])
        self.assertEqual(mesh["faces"][2]["detail"], "RuntimeError: missing mesh")
        self.assertEqual(mesh["faces"][1]["native_value_count"], 9)
        self.assertFalse(mesh["page_complete"])
        self.assertEqual((mesh["omitted_face_count"], mesh["triangle_count"]), (5, 0))
        self.assertTrue(all(not f["triangles_mm"] for f in mesh["faces"]))

    def test_budget_before_array_read_and_later_faces_still_reported(self):
        self.raw[1].InvokeTypes.side_effect = [TRIANGLE_LIMIT]
        self.raw[3].InvokeTypes.side_effect = [True]
        self.raw[4].InvokeTypes.side_effect = [1, None]
        mesh = self.page()["tessellation"]
        self.assertEqual([f["status"] for f in mesh["faces"]],
                         ["complete", "page-limit", "complete", "count-unavailable", "triangles-unavailable"])
        self.assertEqual(mesh["triangle_count"], 2)
        self.raw[1].InvokeTypes.assert_called_once()
        self.assertNotIn("native_triangle_count", mesh["faces"][3])

    def test_filter_continuation_and_unsupported_combinations(self):
        result = self.page(page_size=2, surface_kind="cylinder")
        self.assertEqual(result["tessellation"]["faces"], [])
        self.assertTrue(result["has_more"])
        self.f.reject(cursor=result["next_cursor"])
        self.f.reject(cursor=self.f.read(page_size=1)["next_cursor"], tessellation=True)
        for raw in self.raw:
            raw.InvokeTypes.assert_not_called()
        for params in (dict(tessellation=1), dict(tessellation=False),
                       dict(tessellation=True, points_mm=[[0, 0, 0]]), dict(tessellation=True, samples_only=True)):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, params, **self.ctx)

    def test_result_rejects_false_coverage_positions_and_metrics(self):
        self.raw[1].InvokeTypes.side_effect = [0]
        result = self.page(page_size=2)
        for key, value in (("page_complete", True), ("omitted_face_count", 0), ("triangle_count", 2),
                           ("unit", "m"), ("faces", result["tessellation"]["faces"][:1])):
            changed = deepcopy(result)
            changed["tessellation"][key] = value
            with self.subTest(key=key), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, changed)
        for key, value in (("face_index", 1), ("mesh_area_mm2", 2), ("area_delta_mm2", 1),
                           ("triangles_mm", [[[0, 0, 0]]*3]), ("status", "empty"), ("native_triangle_count", 2)):
            changed = deepcopy(result)
            changed["tessellation"]["faces"][0][key] = value
            with self.subTest(key=key), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, changed)

    def test_clients_request_and_bind_mode(self):
        params = dict(tessellation=True)
        for requested in (True, False):
            reply = dict(api_version=PROTOCOL_VERSION, request_id="mesh", duration_ms=1,
                         success=True, result=self.page() if requested else self.f.read())
            argv = ["--session", "reader", "--request-id", "mesh", "entity", "surface-page",
                    "--document", self.ctx["document_id"], "--if-update-stamp", "12", "--tessellation", "--json"]
            with mock.patch("swcli.cli.call_daemon", return_value=deepcopy(reply)) as command, \
                    redirect_stdout(StringIO()) as out:
                code = cli.main(argv)
            self.assertEqual(code, 0 if requested else 1, out.getvalue())
            self.assertEqual("tessellation" in json.loads(out.getvalue()), requested)
            with mock.patch("swcli.sdk.client.call_daemon", return_value=deepcopy(reply)) as sdk:
                page = Client(session_id="reader").entity.surface_page
                if requested:
                    self.assertEqual(page(request_id="mesh", **self.ctx, **params).require_result(), reply["result"])
                else:
                    with self.assertRaises(ProtocolError):
                        page(request_id="mesh", **self.ctx, **params)
            with mock.patch("swcli.mcp.call_daemon", return_value=deepcopy(reply)) as bridge:
                response = mcp.DaemonBridge(session_id="reader").call(
                    "execute", dict(operation=OP, parameters=params, request_id="mesh", **self.ctx))
                self.assertEqual(response["success"], requested)
                self.assertEqual("result" in response, requested)
            for wire in (command, sdk, bridge):
                wire.assert_called_once()
                self.assertEqual(wire.call_args.args, (OP, params))

    def test_configuration_drift_during_mesh_read_discards_the_page(self):
        def drift(member, *args):
            if member == 7:
                return 1
            self.f.doc.ConfigurationManager.ActiveConfiguration.Name = "Other"
            return TRIANGLE
        self.raw[0].InvokeTypes.side_effect = drift
        result = self.f.read(tessellation=True, page_size=1)
        self.assertFalse(result["ok"])
        self.assertNotIn("tessellation", result)
        self.assertNotIn("next_cursor", result)
        self.assertFalse(self.f.entry.surface_cursors)

    def test_native_gate_checks_shifted_fragment_extents_and_mapping(self):
        from scripts.ci.verify_mesh_130 import check_faces
        bounds = ((1.94, 2.06), (-1.025, -.975), (0., 1.25))
        pairs = []
        for axis, ends in enumerate(bounds):
            for side, position in enumerate(ends):
                normal, point = [0]*3, [0.]*3
                normal[axis] = 2*side-1
                point[axis] = position
                plane = dict(outward_normal=normal, point_mm=point)
                i, j = (axis+1)%3, (axis+2)%3
                area = (bounds[i][1]-bounds[i][0])*(bounds[j][1]-bounds[j][0])
                face = dict(surface_kind="plane", surface_geometry=dict(plane=plane), area_mm2=area)
                corners = []
                for a, b in ((0, 0), (0, 1), (1, 1), (1, 0)):
                    vertex = point.copy()
                    vertex[i], vertex[j] = bounds[i][a], bounds[j][b]
                    corners.append(vertex)
                identity = dict(body_index=0, face_index=len(pairs))
                pairs.append((dict(identity, face=face), dict(identity, status="complete",
                    native_triangle_count=2, triangles_mm=[corners[:3], [corners[0], *corners[2:]]],
                    mesh_area_mm2=area)))
        check_faces(pairs)
        pairs[-1][1]["triangles_mm"][0][0][2] = 0
        with self.assertRaisesRegex(ValueError, "wrong source face"):
            check_faces(pairs)


class SurfaceAreaMeshTests(unittest.TestCase):
    def setUp(self):
        self.fx = SurfaceTessellationTests()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        self.params = dict(tessellation=True, small_face_mm2=1.)

    def test_sparse_offsets_and_missing_mesh_do_not_hide_small_faces(self):
        self.fx.raw[3].InvokeTypes.side_effect = [0]
        page = self.fx.f.read(page_size=4, surface_kind="plane", **self.params)
        self.assertTrue(page["ok"], page)
        self.assertEqual(page["small_face_offsets"], [0, 3])
        self.assertEqual([(r["body_index"], r["face_index"], r["status"]) for r in page["tessellation"]["faces"]],
                         [(0, 0, "complete"), (0, 1, "complete"), (1, 0, "empty")])
        self.assertEqual(page["tessellation"]["omitted_face_count"], 1)
        self.assertFalse(page["tessellation"]["page_complete"])
        self.fx.raw[2].InvokeTypes.assert_not_called()
        last = self.fx.f.read(cursor=page["next_cursor"], **self.params)
        self.assertFalse(last["has_more"])
        self.assertEqual(last["small_face_offsets"], [])
        self.assertTrue(last["tessellation"]["page_complete"])
        # Both meshes have area 1. The native face area, 2, governs the threshold.
        self.assertEqual(last["tessellation"]["faces"][0]["mesh_area_mm2"], 1.)
        self.assertEqual(last["faces"][0]["face"]["area_mm2"], 2.)
        for hits in ([0], [0, 2], [0, 1, 3]):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(page, small_face_offsets=hits))

    def test_cursor_freezes_both_modes_across_empty_filtered_pages(self):
        for changed in (dict(tessellation=True), dict(small_face_mm2=1.), dict(self.params, small_face_mm2=2.)):
            page = self.fx.f.read(page_size=2, surface_kind="cylinder", **self.params)
            self.assertEqual(page["small_face_offsets"], [])
            self.assertEqual(page["tessellation"]["faces"], [])
            token = page["next_cursor"]
            self.fx.f.reject(cursor=token, **changed)
            self.assertNotIn(token, self.fx.f.entry.surface_cursors)
        for raw in self.fx.raw:
            raw.InvokeTypes.assert_not_called()

    def test_dual_request_and_response_binding_on_all_transports(self):
        ctx = self.fx.ctx
        argv = ["--session", "reader", "--request-id", "dual", "entity", "surface-page",
                "--document", ctx["document_id"], "--if-update-stamp", "12", "--tessellation",
                "--small-face-mm2", "1", "--json"]
        for returned in (self.params, dict(tessellation=True), dict(small_face_mm2=1.),
                         dict(self.params, small_face_mm2=2.)):
            accepted = returned == self.params
            reply = dict(api_version=PROTOCOL_VERSION, request_id="dual", duration_ms=1,
                         success=True, result=self.fx.f.read(**returned))
            with mock.patch("swcli.cli.call_daemon", return_value=deepcopy(reply)) as command, \
                    redirect_stdout(StringIO()) as out:
                code = cli.main(argv)
            self.assertEqual(code, 0 if accepted else 1, out.getvalue())
            if accepted:
                self.assertEqual(json.loads(out.getvalue())["small_face_offsets"], [0, 3])
            with mock.patch("swcli.sdk.client.call_daemon", return_value=deepcopy(reply)) as sdk:
                page = Client(session_id="reader").entity.surface_page
                if accepted:
                    self.assertEqual(page(request_id="dual", **ctx, **self.params).require_result(), reply["result"])
                else:
                    with self.assertRaises(ProtocolError):
                        page(request_id="dual", **ctx, **self.params)
            with mock.patch("swcli.mcp.call_daemon", return_value=deepcopy(reply)) as bridge:
                result = mcp.DaemonBridge(session_id="reader").call(
                    "execute", dict(operation=OP, parameters=self.params, request_id="dual", **ctx))
                self.assertEqual(result["success"], accepted)
                self.assertEqual("result" in result, accepted)
            for wire in (command, sdk, bridge):
                self.assertEqual(wire.call_args.args, (OP, self.params))
