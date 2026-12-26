from copy import deepcopy
import json
from unittest import mock

from swcli.cli import build_parser, _typed_operation
from swcli.daemon.operations import DocumentUpdateConflict
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client

from test_multibody_references import MultibodyFixture

OP = "entity.closest-points"
PARAMS = {"points_mm": [[2., 0., 0.], [9., 0., 0.], [5., 0., 0.], [2., 0., 0.]]}


class ClosestPointsTests(MultibodyFixture):
    def setUp(self):
        super().setUp()
        self.bind = self.start_patch("windows_closest_points.bind_closest_point",
                                     side_effect=lambda face, *args: face)
        for body, x in zip(self.bodies, (0., .01)):
            for face, y in zip(body.faces, (0., .02)):
                face.GetClosestPointOn = mock.Mock(return_value=(x, y, 0., -.25, 1.25))

    def test_one_binding_per_face_and_ordered_samples(self):
        result = self.call(OP, PARAMS)
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.bind.call_count, 4)
        self.assertEqual([r["input_mm"] for r in result["samples"]], PARAMS["points_mm"])
        self.assertEqual([r["body_index"] for r in result["samples"]], [0, 1, 0, 0])
        self.assertEqual([r["distance_mm"] for r in result["samples"]], [2, 1, 5, 2])
        self.assertEqual([r["tied_faces"] for r in result["samples"]], [1, 1, 2, 1])
        self.assertEqual(result["samples"][0]["uv_native"], [-.25, 1.25])
        self.bodies[1].faces[1].GetClosestPointOn.assert_called_with(.002, 0., 0.)
        self.app.ActivateDoc3.assert_not_called()

    def test_all_nearest_faces_reuse_queries_and_include_body(self):
        result = self.call(OP, dict(PARAMS, tie_details=True))
        rows = result["samples"]
        self.assertEqual([len(r["ties"]) for r in rows], [1, 1, 2, 1])
        self.assertEqual([(t["body_index"], t["face_index"], t["point_mm"][0])
                          for t in rows[2]["ties"]], [(0, 0, 0.), (1, 0, 10.)])
        self.assertEqual(self.bind.call_count, 4)
        for body in self.bodies:
            for face in body.faces:
                self.assertEqual(face.GetClosestPointOn.call_count, 4)
        for key, value in (("body_index", 0), ("face_index", 2), ("distance_mm", 5.1),
                           ("point_mm", [8, 0, 0]), ("uv_native", [0, float("inf")])):
            bad = deepcopy(result)
            bad["samples"][2]["ties"][1][key] = value
            with self.subTest(key=key), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, bad)
        for index in (0, 1):
            bad = deepcopy(result)
            bad["samples"][2]["ties"].pop(index)
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, bad)

    def test_tie_window_orders_by_distance_before_index(self):
        result = self.call(OP, dict(points_mm=[[5.00000004, 0, 0], [5.00000006, 0, 0]], tie_details=True))
        self.assertEqual([[t["body_index"] for t in row["ties"]] for row in result["samples"]], [[1, 0], [1]])

    def test_reply_bound_to_tie_option_and_point_order(self):
        from swcli.sdk import ProtocolError

        response = dict(api_version="swcli/v1", request_id="read", duration_ms=5, success=True,
                        result=self.call(OP, PARAMS))
        for params in (dict(PARAMS, tie_details=True), dict(points_mm=PARAMS["points_mm"][1:])):
            with mock.patch("swcli.sdk.client.call_daemon", return_value=response), self.assertRaises(ProtocolError):
                Client(session_id="reader").entity.closest_points(**params, request_id="read")

    def test_one_bad_candidate_invalidates_entire_batch(self):
        for invalid in (None, (0., 0., 0.), (1, 2, 3, True, 0), (1, 2, 3, 4, float("nan"))):
            self.bodies[-1].faces[-1].GetClosestPointOn.side_effect = [(1., 2., 3., 4., 5.), invalid]
            result = self.call(OP, PARAMS)
            self.assertFalse(result["ok"])
            self.assertIn("sample 1, body 1, face 1", result["error"]["message"])
            self.assertTrue({"samples", "bodies"}.isdisjoint(result))

    def test_bounds_and_stale(self):
        for points in ([], [[1, 2]], [[1, 2, 3]]*33, [[True, 0, 0]], [[float("inf"), 0, 0]],
                       [[0, 0, 1000001]], [[1, 2, 3, 4]]):
            with self.subTest(points=points), self.assertRaises(ValueError):
                validate_operation_request(OP, {"points_mm": points})
        validate_operation_request(OP, {"points_mm": [[1, 2, 3]]*32})
        with self.assertRaises(DocumentUpdateConflict):
            self.call(OP, PARAMS, expected_update_stamp=11)
        self.bind.assert_not_called()

    def test_reject_wrong_measurements(self):
        result = self.call(OP, PARAMS)
        for key, value in (("body_index", 2), ("face_index", 2), ("distance_mm", 1.99),
                           ("uv_native", [1]), ("tied_faces", 5), ("point_mm", [8, 0, 0])):
            bad = deepcopy(result)
            bad["samples"][0][key] = value
            with self.subTest(key=key), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, bad)

    def test_default_client_has_no_optional_arguments(self):
        args = build_parser().parse_args(["entity", "closest-points", "--points-mm",
                                          json.dumps(PARAMS["points_mm"]), "--json"])
        self.assertEqual(_typed_operation(args), (OP, PARAMS, True, None, None, None))
        result = self.call(OP, PARAMS)
        self.assertNotIn("ties", result["samples"][0])
        self.assertNotIn("candidates", result)
        self.assertNotIn("outward_normal", result["samples"][0])

    def test_clients(self):
        ctx = dict(document_id=self.entry.document_id, expected_update_stamp=12)
        ids = self.select_faces()
        params = dict(PARAMS, face_ids=ids, normals=True, tie_details=True)
        args = build_parser().parse_args(["entity", "closest-points", "--document", ctx["document_id"],
               "--face-id", ids[0], "--face-id", ids[1], "--normals", "--tie-details",
               "--points-mm", json.dumps(params["points_mm"]), "--if-update-stamp", "12", "--json"])
        self.assertEqual(_typed_operation(args), (OP, params, True, *ctx.values(), None))
        for face in self.bodies[0].faces:
            face.FaceInSurfaceSense = True
            face.GetSurface = mock.Mock(spec=[])
            face.GetSurface.return_value.Evaluate.return_value = (*face.GetClosestPointOn.return_value[:3], 1., 0., 0.)
        response = dict(api_version="swcli/v1", request_id="read", duration_ms=5, success=True,
                        result=self.call(OP, params, expected_update_stamp=12))
        self.assertTrue(response["result"]["ok"])
        with mock.patch("swcli.sdk.client.call_daemon", return_value=response) as sdk, \
             mock.patch("swcli.mcp.call_daemon", return_value=response) as mcp:
            Client(session_id="reader").entity.closest_points(**params, **ctx, request_id="read")
            reply = DaemonBridge(session_id="reader").call("execute", dict(
                operation=OP, parameters=params, request_id="read", **ctx))
            self.assertEqual(reply, response)
        for transport in (sdk, mcp):
            self.assertEqual(transport.call_args.args, (OP, params))
            self.assertEqual(transport.call_args.kwargs["expected_update_stamp"], 12)

    def select_faces(self):
        from swcli.hosts.windows_entity_observation import FaceBinding
        self.bodies.pop()
        body, = self.bodies
        return self.entry.entities.register_faces(
            [FaceBinding(f, body, f.reference) for f in body.faces],
            configuration="Default", update_stamp=12)

    def test_select_live_face_after_reordering(self):
        ids = self.select_faces()
        a, b = self.bodies[0].faces
        self.bodies[0].faces.reverse()
        result = self.call(OP, dict(PARAMS, face_ids=[ids[1]]), expected_update_stamp=12)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["candidates"], [{"face_index": 0, "face_id": ids[1]}])
        self.assertEqual(result["samples"][0]["point_mm"], [0., 20., 0.])
        a.GetClosestPointOn.assert_not_called()
        self.assertEqual(b.GetClosestPointOn.call_count, 4)
        result["samples"][0]["face_index"] = 1
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, result)

    def test_wrong_or_stale_face_never_falls_back(self):
        ids = self.select_faces()
        for token in ("e-xxxxxx", ids[0]):
            if token == ids[0]:
                self.entry.entities.observe_scope(configuration="Default", update_stamp=13)
            result = self.call(OP, dict(PARAMS, face_ids=[token]), expected_update_stamp=12)
            self.assertFalse(result["ok"])
            self.assertNotIn("samples", result)
        self.bind.assert_not_called()

    def test_filter_requires_distinct_ids_document_and_stamp(self):
        ctx = dict(document_id="d-abc123", expected_update_stamp=12)
        for ids, options in [([], ctx), (["e-abc123"]*2, ctx), (["e-abc123"], {}),
                             (["e-abc123"], dict(document_id="d-abc123")),
                             (["e-abc123"], dict(ctx, expected_update_stamp=True)),
                             (["bad"], ctx)]:
            with self.subTest(ids=ids, options=options), self.assertRaises(ValueError):
                validate_operation_request(OP, dict(PARAMS, face_ids=ids), **options)

    def test_normal_inputs_are_local_to_one_request_and_one_face_per_body(self):
        a, c = self.bodies[0].faces
        b = self.bodies[1].faces[0]
        for face, x, y in ((a, 0., 0.), (b, .01, 0.), (c, 0., .02)):
            face.GetSurface = mock.Mock(spec=[])
            face.FaceInSurfaceSense = mock.Mock(spec=[], return_value=True)
            face.GetSurface.return_value.Evaluate.return_value = (x, y, 0., 1., 0., 0.)
        points = PARAMS["points_mm"] + [[0., 21., 0.]]
        result = self.call(OP, dict(points_mm=points, normals=True))
        self.assertTrue(result["ok"], result)
        for face, hits in ((a, 3), (b, 1), (c, 1)):
            face.GetSurface.assert_called_once_with()
            face.FaceInSurfaceSense.assert_called_once_with()
            self.assertEqual(face.GetSurface.return_value.Evaluate.call_count, hits)
        result = self.call(OP, dict(points_mm=[[2., 0., 0.]], normals=True))
        self.assertEqual(result["samples"][0]["outward_normal"], [-1., 0., 0.])
        self.assertEqual(a.GetSurface.call_count, 2)
        self.assertEqual(a.FaceInSurfaceSense.call_count, 2)

    def test_cached_surface_still_checks_each_uv_and_rejects_later_drift(self):
        ids = self.select_faces()
        face = self.bodies[0].faces[0]
        face.GetClosestPointOn.side_effect = [(0., 0., 0., u, 0.) for u in (0., .5, 1.)]
        face.GetSurface = mock.Mock(spec=[])
        face.FaceInSurfaceSense = False
        evaluate = face.GetSurface.return_value.Evaluate
        evaluate.side_effect = [(0., 0., 0., 1., 0., 0.), (.01, 0., 0., 1., 0., 0.)]
        params = dict(points_mm=[[x, 0., 0.] for x in (1., 2., 3.)], face_ids=ids[:1], normals=True)
        result = self.call(OP, params, expected_update_stamp=12)
        self.assertFalse(result["ok"])
        self.assertIn("sample 1, body 0, face 0: native UV evaluation disagrees", result["error"]["message"])
        self.assertNotIn("samples", result)
        face.GetSurface.assert_called_once_with()
        self.assertEqual(evaluate.call_args_list, [mock.call(u, 0., 0, 0) for u in (0., .5)])

    def test_normal_projection_and_malformed_uv(self):
        ids = self.select_faces()
        face = self.bodies[0].faces[0]
        face.FaceInSurfaceSense = True
        face.GetSurface = mock.Mock(spec=[])
        evaluate = face.GetSurface.return_value.Evaluate
        evaluate.return_value = (0., 0., 0., 1., 0., 0.)
        params = dict(points_mm=[[2., 3., 0.]], face_ids=ids[:1], normals=True)
        result = self.call(OP, params, expected_update_stamp=12)
        self.assertTrue(result["ok"], result)
        evaluate.assert_called_once_with(-.25, 1.25, 0, 0)
        row, = result["samples"]
        self.assertEqual(row["outward_normal"], [-1., 0., 0.])
        self.assertEqual(row["normal_projection_mm"], -2.)
        for change in (dict(normal_projection_mm=2.), dict(outward_normal=[-2., 0., 0.]),
                       dict(outward_normal=[1., 0., 0.], normal_projection_mm=2.)):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(result, samples=[dict(row, **change)]))
        for raw in ((1., 0., 0., 1., 0., 0.), (0., 0., 0., 0., 0., 0.), (0.,)):
            evaluate.return_value = raw
            error = self.call(OP, params, expected_update_stamp=12)
            self.assertFalse(error["ok"])
            self.assertNotIn("samples", error)
