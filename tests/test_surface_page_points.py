"""Per-page closest points stay bound to the candidate positions and ordered inputs."""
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


class SurfacePagePointsTests(unittest.TestCase):
    def setUp(self):
        f = self.f = fixtures.SurfacePageTests()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.ctx = dict(document_id=f.entry.document_id, expected_update_stamp=12)
        self.points = [[5, 0, 0], [6, 0, 0], [3, 0, 0], [5, 0, 0]]
        self.bind = f.start_patch("windows_closest_points.bind_closest_point",
                                  side_effect=lambda face, *args: face)
        self.layout(5, 4)

    def layout(self, *counts):
        self.f.large(*counts)
        for b, body in enumerate(self.f.bodies):
            for i, face in enumerate(body.faces):
                face.GetClosestPointOn = mock.Mock(return_value=((6*b+i)/1000, 0., 0., -.25, 1.25))

    def page(self, **params):
        result = self.f.read(**params)
        self.assertTrue(result["ok"], result)
        return result

    def test_region_checks_before_sampling_and_client_binding(self):
        region = dict(center_mm=[2, 0, 0], radius_mm=1)
        params = dict(region_mm=region, page_size=6, points_mm=[[9, 0, 0]])
        result = self.page(**params)
        self.assertEqual([r["distance_mm"] for r in result["region_checks"]], [2, 1, 0, 1, 2, 4])
        self.assertEqual([r["face_index"] for r in result["faces"]], [1, 2, 3])
        self.assertEqual(result["page_samples"][0]["face_index"], 3)
        self.assertEqual(self.f.bodies[0].faces[0].GetClosestPointOn.call_count, 1)
        self.assertEqual(self.f.bodies[0].faces[2].GetClosestPointOn.call_count, 2)
        self.check_clients(params, result, accepted=True)
        self.check_clients(dict(params, region_mm=dict(region, radius_mm=2)), result, accepted=False)
        self.check_clients(dict(points_mm=params["points_mm"], page_size=6), result, accepted=False)
        for key in ("region_checks", "region_mm"):
            bad = deepcopy(result)
            del bad[key]
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, bad)
        for change in (dict(distance_mm=0), dict(point_mm=[2, 0, 0]), dict(offset=1)):
            bad = deepcopy(result)
            bad["region_checks"][0].update(change)
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, bad)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, dict(result, region_checks=result["region_checks"][:-1]))

    def test_region_binds_cursor_and_allows_empty_filtered_pages(self):
        region = dict(center_mm=[8, 0, 0], radius_mm=.1)
        opts = dict(points_mm=self.points, samples_only=True)
        for other in (None, dict(region, radius_mm=1), dict(region, center_mm=[7, 0, 0])):
            page = self.page(page_size=5, surface_kind="cylinder", region_mm=region, **opts)
            self.assertEqual(page["matched_offsets"], [])
            self.assertEqual(page["page_samples"], [])
            self.assertEqual([c["offset"] for c in page["region_checks"]], [2])
            self.f.reject(cursor=page["next_cursor"], **opts, **({"region_mm": other} if other else {}))
        page = self.page(page_size=5, surface_kind="cylinder", region_mm=region, **opts)
        final = self.page(cursor=page["next_cursor"], region_mm=region, **opts)
        self.assertEqual(final["matched_offsets"], [2])
        self.assertEqual(final["page_samples"][0]["body_index"], 1)

    def test_bad_region_or_native_failure_cannot_yield_partial_results(self):
        base = dict(center_mm=[0, 0, 0], radius_mm=1)
        for region in ({}, dict(base, center_mm=[1]), dict(base, radius_mm=0), dict(base, radius_mm=True),
                       dict(base, radius_mm=float("nan")), dict(base, extraneous=True)):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, dict(region_mm=region), **self.ctx)
        self.f.bodies[0].faces[1].GetClosestPointOn.side_effect = RuntimeError("native failure")
        result = self.f.read(region_mm=base)
        self.assertFalse(result["ok"])
        self.assertIn("native failure", result["error"]["message"])
        self.assertFalse({"region_mm", "region_checks", "faces", "next_cursor"} & result.keys())

    def test_filtered_cross_body_page_samples_only_its_candidates(self):
        first = self.page(page_size=3, surface_kind="plane", points_mm=self.points)
        self.assertEqual([s["face_index"] for s in first["page_samples"]], [1]*4)
        self.assertEqual(self.bind.call_count, 2)
        second = self.page(cursor=first["next_cursor"], points_mm=deepcopy(self.points))
        rows = second["page_samples"]
        self.assertEqual([s["input_mm"] for s in rows], self.points)
        self.assertEqual([(s["body_index"], s["face_index"]) for s in rows],
                         [(0, 4), (1, 0), (0, 3), (0, 4)])
        self.assertEqual([s["distance_mm"] for s in rows], [1, 0, 0, 1])
        self.assertEqual([s["tied_faces"] for s in rows], [2, 1, 1, 2])
        self.assertEqual(rows[0]["point_mm"], [4, 0, 0])
        self.assertEqual(rows[0]["uv_native"], [-.25, 1.25])
        self.assertEqual(set(rows[0]), {"input_mm", "point_mm", "distance_mm", "uv_native",
                                        "body_index", "face_index", "tied_faces"})
        self.assertEqual(self.bind.call_count, 5)
        self.f.bodies[0].faces[2].GetClosestPointOn.assert_not_called()
        self.f.bodies[1].faces[0].GetClosestPointOn.assert_has_calls(
            [mock.call(x, 0., 0.) for x in (.005, .006, .003)])
        last = self.page(cursor=second["next_cursor"], points_mm=self.points)
        self.assertFalse(last["has_more"])
        self.assertEqual([(s["body_index"], s["face_index"]) for s in last["page_samples"]], [(1, 1)]*4)
        self.assertEqual(self.bind.call_count, 7)
        for body in self.f.bodies:
            body.GetFaces.assert_not_called()
            for i, face in enumerate(body.faces):
                self.assertEqual(face.GetClosestPointOn.call_count, 0 if i == 2 else 3)
        self.f.app.ActivateDoc3.assert_not_called()

    def test_filtered_empty_page_and_no_points_are_distinct(self):
        params = dict(page_size=2, surface_kind="cylinder")
        plain = self.page(**params)
        self.assertNotIn("page_samples", plain)
        first = self.page(**params, points_mm=self.points)
        self.assertEqual(first["faces"], [])
        self.assertEqual(first["page_samples"], [])
        self.bind.assert_not_called()
        second = self.page(cursor=first["next_cursor"], points_mm=self.points)
        self.assertEqual([s["face_index"] for s in second["page_samples"]], [2]*4)
        self.assertEqual(self.bind.call_count, 1)

    def test_cursor_binds_points_even_if_previous_page_was_empty(self):
        supplied = dict(points_mm=self.points)
        for start, resume in (({}, supplied), (supplied, {}), (supplied, dict(points_mm=self.points[:-1])),
                              (supplied, dict(points_mm=self.points[::-1])),
                              (supplied, dict(points_mm=[[0, 0, 0], *self.points[1:]]))):
            with self.subTest(start=start, resume=resume):
                token = self.page(page_size=2, surface_kind="cylinder", **start)["next_cursor"]
                result = self.f.read(cursor=token, **resume)
                self.assertFalse(result["ok"], result)
                self.assertIn("points_mm", result["error"]["message"])
                self.assertTrue({"page_samples", "faces", "next_cursor"}.isdisjoint(result))
                self.assertNotIn(token, self.f.entry.surface_cursors)
        self.bind.assert_not_called()

    def test_point_bounds_and_absolute_index_beyond_page_size(self):
        for value in (None, [], [[True, 0, 0]], [[1, 2]], [[0, 0, 1000001]], [[1, 2, 3]]*33):
            with self.subTest(points=value), self.assertRaises(ValueError):
                validate_operation_request(OP, dict(points_mm=value), **self.ctx)
        for key in ("normals", "tie_details"):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, dict(points_mm=self.points, **{key: True}), **self.ctx)
        self.layout(65)
        points = [[64, 0, 0]]*32
        first = self.page(page_size=64, points_mm=points)
        last = self.page(cursor=first["next_cursor"], points_mm=points)
        self.assertEqual([s["face_index"] for s in last["page_samples"]], [64]*32)
        self.assertEqual(self.bind.call_count, 65)
        for face in self.f.bodies[0].faces:
            self.assertEqual(face.GetClosestPointOn.call_count, 1)

    def test_exact_point_reuse_is_local_and_keeps_independent_results(self):
        points = [[5, 0, 0], [5.0, 0, 0], [5.0000000001, 0, 0], [5, -0.0, 0]]
        for compact in (False, True):
            params = {"samples_only": True} if compact else {}
            page = self.page(page_size=1, points_mm=points, **params)
            a, b, c, d = page["page_samples"]
            self.assertIs(type(a["input_mm"][0]), int)
            self.assertIs(type(b["input_mm"][0]), float)
            self.assertEqual(a, b)
            self.assertNotEqual(a["distance_mm"], c["distance_mm"])
            for key in ("point_mm", "uv_native"):
                self.assertIsNot(a[key], b[key])
        self.assertEqual(self.f.bodies[0].faces[0].GetClosestPointOn.call_count, 6)

    def test_failure_after_duplicates_uses_original_input_index(self):
        face = self.f.bodies[0].faces[0]
        face.GetClosestPointOn.side_effect = [(0., 0., 0., 0., 0.), None]
        result = self.f.read(page_size=1, points_mm=[[1, 0, 0]]*3 + [[2, 0, 0]], samples_only=True)
        self.assertFalse(result["ok"])
        self.assertIn("sample 3, body 0, face 0", result["error"]["message"])
        self.assertTrue({"page_samples", "matched_offsets", "next_cursor"}.isdisjoint(result))

    def test_single_point_and_cursor_freeze_the_original_coordinates(self):
        points = [[0, 0, 0]]
        first = self.page(page_size=2, points_mm=points)
        self.assertEqual(len(first["page_samples"]), 1)
        points[0][0] = 1
        self.f.reject(cursor=first["next_cursor"], points_mm=points)

    def test_bad_candidate_refuses_entire_page_without_leaking_cursor(self):
        self.f.bodies[0].faces[1].GetClosestPointOn.return_value = None
        result = self.f.read(page_size=3, points_mm=self.points)
        self.assertFalse(result["ok"], result)
        self.assertTrue({"faces", "next_cursor", "page_samples"}.isdisjoint(result))
        self.assertFalse(self.f.entry.surface_cursors)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, dict(result, page_samples=[]))

    def test_rejects_forged_page_sample(self):
        first = self.page(page_size=3, surface_kind="plane", points_mm=self.points)
        second = self.page(cursor=first["next_cursor"], points_mm=self.points)
        for field, value in (("body_index", 1), ("face_index", 0), ("face_index", 4.0),
                             ("distance_mm", 0), ("point_mm", [9, 0, 0]), ("uv_native", [0]),
                             ("tied_faces", 4), ("ties", []), ("outward_normal", [0, 0, 1])):
            forged = deepcopy(second)
            forged["page_samples"][0][field] = value
            with self.subTest(field=field), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, forged)
        filtered = deepcopy(first)
        filtered["page_samples"][0]["face_index"] = 2  # Visited cylinder excluded by the plane filter.
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, filtered)
        empty = self.page(page_size=2, surface_kind="cylinder", points_mm=self.points)
        for page, samples in ((empty, first["page_samples"]), (first, []), (second, first["page_samples"])):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(page, page_samples=samples))

    def check_clients(self, params, result, *, accepted):
        reply = dict(api_version=PROTOCOL_VERSION, request_id="page", duration_ms=1,
                     success=True, result=result)
        argv = ["--session", "reader", "--request-id", "page", "entity", "surface-page",
                "--document", self.ctx["document_id"], "--if-update-stamp", "12", "--json"]
        for key, value in params.items():
            argv.extend(["--" + key.replace("_", "-"), value if isinstance(value, str) else json.dumps(value)])
        with mock.patch("swcli.cli.call_daemon", return_value=deepcopy(reply)) as command, \
             redirect_stdout(StringIO()) as out:
            code = cli.main(argv)
        payload = json.loads(out.getvalue())
        if accepted:
            self.assertEqual(code, 0, payload)
            self.assertEqual(payload["page_samples"], result["page_samples"])
        else:
            self.assertEqual(code, 1, payload)
            self.assertTrue(payload["outcome_unknown"])
            self.assertNotIn("page_samples", payload)
        with mock.patch("swcli.sdk.client.call_daemon", return_value=deepcopy(reply)) as sdk:
            page = Client(session_id="reader").entity.surface_page
            if accepted:
                self.assertEqual(page(request_id="page", **self.ctx, **params).require_result(), result)
            else:
                with self.assertRaises(ProtocolError):
                    page(request_id="page", **self.ctx, **params)
        with mock.patch("swcli.mcp.call_daemon", return_value=deepcopy(reply)) as bridge:
            response = mcp.DaemonBridge(session_id="reader").call(
                "execute", dict(operation=OP, parameters=params, request_id="page", **self.ctx))
            if accepted:
                self.assertEqual(response, reply)
            else:
                self.assertFalse(response["success"])
                self.assertTrue(response["outcome_unknown"])
                self.assertNotIn("result", response)
        for wire in (command, sdk, bridge):
            wire.assert_called_once()
            self.assertEqual(wire.call_args.args, (OP, params))
            self.assertEqual(wire.call_args.kwargs["expected_update_stamp"], 12)

    def test_clients_repeat_points_on_filtered_continuation(self):
        start = dict(page_size=2, surface_kind="cylinder", points_mm=self.points)
        empty = self.page(**start)
        self.check_clients(start, empty, accepted=True)
        self.check_clients(dict(page_size=2, surface_kind="cylinder"), empty, accepted=False)
        resume = dict(cursor=empty["next_cursor"], points_mm=self.points)
        result = self.page(**resume)
        self.check_clients(resume, result, accepted=True)
        self.check_clients(dict(cursor=resume["cursor"]), result, accepted=False)
        self.check_clients(dict(resume, points_mm=self.points[::-1]), result, accepted=False)
        self.check_clients(resume, dict(result, page_samples=result["page_samples"][:-1]), accepted=False)
        for params, page in ((start, empty), (resume, result)):
            plain = {key: value for key, value in page.items() if key != "page_samples"}
            self.check_clients(params, plain, accepted=False)
