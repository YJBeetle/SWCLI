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

    def test_clients(self):
        ctx = dict(document_id="d-abc123", expected_update_stamp=12)
        args = build_parser().parse_args(["entity", "closest-points", "--document", ctx["document_id"],
               "--points-mm", json.dumps(PARAMS["points_mm"]), "--if-update-stamp", "12", "--json"])
        self.assertEqual(_typed_operation(args), (OP, PARAMS, True, *ctx.values(), None))
        response = dict(api_version="swcli/v1", request_id="read", duration_ms=5, success=True,
                        result=self.call(OP, PARAMS))
        with mock.patch("swcli.sdk.client.call_daemon", return_value=response) as sdk, \
             mock.patch("swcli.mcp.call_daemon", return_value=response) as mcp:
            Client(session_id="reader").entity.closest_points(**PARAMS, **ctx, request_id="read")
            DaemonBridge(session_id="reader").call("execute", dict(operation=OP, parameters=PARAMS,
                                                                    request_id="read", **ctx))
        for transport in (sdk, mcp):
            self.assertEqual(transport.call_args.args, (OP, PARAMS))
            self.assertEqual(transport.call_args.kwargs["expected_update_stamp"], 12)
