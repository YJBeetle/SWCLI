"""Portable and simulated-worker checks for one-face sampled rebinding."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

from swcli import face_trace as trace
from swcli.cli import build_parser, _typed_operation
from swcli.mcp import DaemonBridge
from swcli.result_schemas import validate_operation_result, OperationResultInvalid
from swcli.sdk import Client, ProtocolError
from test_multibody_references import MultibodyFixture


class DeformationTests(MultibodyFixture):
    def setUp(self):
        super().setUp()
        self.doc.IsOpenedReadOnly = True
        self.doc.IsOpenedViewOnly = False
        self.body = self.bodies[0]
        self.body.faces[0].GetArea = 1e-4
        self.body.faces[0].GetSurface = object()
        self.k = .005
        self.kind = 4006
        self.normal = [0, 1, 0]
        self.hit = dict(distance_mm=1e-6, tied_faces=1, face_index=0)
        self.middle = dict(self.hit)
        self.start_patch("windows_surface_trace.observe_census", return_value=[SimpleNamespace(body=self.body, faces=self.body.faces)])
        self.start_patch("windows_surface_trace.confirm_census")
        self.start_patch("windows_surface_trace.classify_surface", return_value=(0, "unclassified"))
        self.start_patch("windows_surface_trace.sample_faces", side_effect=lambda census, points, **kw:
                         [dict(self.hit, outward_normal=self.normal) for _ in points] if len(points) == 2 else [self.middle])
        self.start_patch("windows_surface_trace._principal", side_effect=lambda *args: (self.kind, [self.k, .02]))
        self.resolve = self.start_patch("windows_surface_trace._resolve_native", side_effect=self.resolve_native)
        self.link = self.start_patch("windows_face_lineage._resolve_native", side_effect=self.resolve_native)
        self.params = dict(witness_mm=[[-2, 17.99, 5], [2, 17.99, 5]],
                           bridge_mm=[0, 18, 5], require_double_curvature=True)
        self.ctx = dict(document_id=self.entry.document_id, expected_update_stamp=12)
        initial = self.call(trace.OP, self.params, expected_update_stamp=12)
        self.assertTrue(initial["ok"], initial)
        self.params.update(reference=initial["reference"], allow_deformation=True)
        self.k = .005003

    def compare(self, **kwargs):
        return self.call(trace.OP, dict(self.params, **kwargs), expected_update_stamp=12)

    def test_opt_in_and_transport(self):
        strict = self.compare(allow_deformation=False)
        self.assertIn("curvature changed", strict["error"]["message"])
        result = self.compare()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["relation"], "sampled-rebind")
        self.assertEqual(result["native_matches"], [0])
        self.assertEqual(result["deformation"]["distances_mm"], [1e-6]*3)
        self.assertAlmostEqual(result["deformation"]["relative_curvature_deltas"][0][0], .0006)
        self.assertNotEqual(result["reference"], self.params["reference"])
        argv = ["entity", "face-trace", "--document", self.entry.document_id, "--if-update-stamp", "12",
                "--require-double-curvature", "--allow-deformation", "--reference", self.params["reference"],
                "--witness-mm", "-2", "17.99", "5", "--witness-mm", "2", "17.99", "5",
                "--bridge-mm", "0", "18", "5"]
        self.assertEqual(_typed_operation(build_parser().parse_args(argv))[:2], (trace.OP, self.params))
        reply = dict(api_version="swcli/v1", request_id="id", success=True, duration_ms=1, result=result)
        client = Client(session_id="reader")
        bridge = DaemonBridge(session_id="reader")
        request = dict(operation=trace.OP, parameters=self.params, request_id="id", **self.ctx)
        with patch("swcli.sdk.client.call_daemon", return_value=reply), patch("swcli.mcp.call_daemon", return_value=reply):
            client.execute(trace.OP, self.params, request_id="id", **self.ctx).require_result()
            self.assertTrue(bridge.call("execute", request)["success"])
            with self.assertRaises(ProtocolError):
                client.execute(trace.OP, dict(self.params, allow_deformation=False), request_id="id", **self.ctx)
            result["deformation"]["relative_curvature_deltas"][0][0] = 0.
            self.assertFalse(bridge.call("execute", request)["success"])
            with self.assertRaises(ProtocolError):
                client.execute(trace.OP, self.params, request_id="id", **self.ctx)

    def test_refuse_missing_mode_or_reference(self):
        for key in ("reference", "bridge_mm", "require_double_curvature"):
            with self.assertRaises(ValueError):
                trace.validate_request({k: v for k, v in self.params.items() if k != key})

    def test_ambiguous_or_wrong_native_reference(self):
        for obj, status in ((self.body.faces[1], 0), (None, 0), (self.body.faces[0], 1),
                            (self.body.faces[0], False)):
            self.resolve.side_effect = None
            self.resolve.return_value = obj, status
            result = self.compare()
            self.assertFalse(result["ok"])
            self.assertNotIn("reference", result)
        self.link.assert_not_called()

    def test_recheck_status(self):
        self.link.side_effect = lambda *args: (None, 1)
        self.assertFalse(self.compare()["ok"])

    def test_sample_failure(self):
        for field, value in (("distance_mm", .00002), ("tied_faces", 2), ("face_index", 1)):
            self.middle = dict(self.hit, **{field: value})
            self.assertFalse(self.compare()["ok"])
        self.middle = dict(self.hit)
        self.hit.update(distance_mm=.01)
        self.assertFalse(self.compare()["ok"])

    def test_local_bounds_and_type(self):
        for attr, value in (("kind", 4005), ("k", .00501), ("k", -.005), ("normal", [1, 0, 0])):
            old = getattr(self, attr)
            setattr(self, attr, value)
            self.assertFalse(self.compare()["ok"])
            setattr(self, attr, old)

    def test_reject_false_success(self):
        result = self.compare()
        for fields in (dict(native_status=[1]), dict(native_matches=[-1]), dict(relation="sampled-split"),
                       dict(deformation=dict(result["deformation"], distances_mm=[.1, 0, 0]))):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(trace.OP, dict(deepcopy(result), **fields))

    def prepare_projection(self):
        self.params["witness_mm"][0] = [-16, 17.36, 5]
        prior = trace.decode(self.params["reference"])
        prior["witness_mm"] = self.params["witness_mm"]
        self.params["reference"] = trace.encode(prior)
        self.projected = [[-15.999969457333819, 17.35961844487701, 5],
                          [2, 17.99, 5], [0, 17.9998, 5]]
        first, last, bridge = self.projected
        self.rows = [dict(self.hit, distance_mm=.00038277560833491615, point_mm=first, outward_normal=self.normal),
                     dict(self.hit, distance_mm=0, point_mm=last, outward_normal=self.normal)]
        self.middle.update(distance_mm=.0002, point_mm=bridge)
        self.start_patch("windows_surface_trace.sample_faces",
                         side_effect=lambda census, points, **kw: self.rows if len(points) == 2 else [self.middle])

    def test_projection_limit_and_read_only_receipt(self):
        self.prepare_projection()
        self.assertFalse(self.compare()["ok"])
        self.assertFalse(self.compare(projection_limit_mm=.0003)["ok"])
        params = dict(self.params, projection_limit_mm=.0005)
        result = self.compare(projection_limit_mm=.0005)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["deformation"]["projected_mm"], self.projected)
        self.assertEqual(result["deformation"]["distances_mm"], [.00038277560833491615, 0, .0002])
        self.assertEqual(result["native_matches"], [0])
        self.assertTrue(result["observation"]["unchanged"])
        self.assertTrue(self.compare(reference=result["reference"], projection_limit_mm=.0005)["ok"])
        with self.assertRaises(ValueError):
            trace.validate_request(dict(self.params, reference=result["reference"]))
        argv = ["entity", "face-trace", "--document", self.entry.document_id, "--if-update-stamp", "12",
                "--require-double-curvature", "--allow-deformation", "--reference", self.params["reference"],
                "--witness-mm", "-16", "17.36", "5", "--witness-mm", "2", "17.99", "5",
                "--bridge-mm", "0", "18", "5", "--projection-limit-mm", "0.0005"]
        self.assertEqual(_typed_operation(build_parser().parse_args(argv))[:2], (trace.OP, params))
        reply = dict(api_version="swcli/v1", request_id="id", duration_ms=1, success=True, result=result)
        request = dict(operation=trace.OP, parameters=params, request_id="id", **self.ctx)
        client = Client(session_id="reader")
        bridge = DaemonBridge(session_id="reader")
        with patch("swcli.sdk.client.call_daemon", return_value=reply), patch("swcli.mcp.call_daemon", return_value=reply):
            client.execute(trace.OP, params, request_id="id", **self.ctx).require_result()
            self.assertTrue(bridge.call("execute", request)["success"])
            for changed in (self.params, dict(params, projection_limit_mm=.0008)):
                with self.assertRaises(ProtocolError):
                    client.execute(trace.OP, changed, request_id="id", **self.ctx)
                self.assertFalse(bridge.call("execute", dict(request, parameters=changed))["success"])

    def test_projection_cannot_relax_identity_or_local_shape(self):
        self.prepare_projection()
        for row, key, value in ((self.middle, "face_index", 1), (self.middle, "tied_faces", 2),
                                (self.rows[0], "face_index", 1), (self.rows[1], "tied_faces", 2),
                                (self.rows[1], "outward_normal", [1, 0, 0])):
            old, row[key] = row[key], value
            self.assertFalse(self.compare(projection_limit_mm=.0005)["ok"])
            row[key] = old
        self.k = .006
        self.assertFalse(self.compare(projection_limit_mm=.0005)["ok"])
        self.k = .005
        self.resolve.side_effect = lambda *args: (None, 1)
        self.assertFalse(self.compare(projection_limit_mm=.0005)["ok"])

    def test_projection_rejects_forged_points_and_distance(self):
        self.prepare_projection()
        result = self.compare(projection_limit_mm=.0005)
        for key, value in (("projected_mm", [[0, 0, 0]]*3), ("distances_mm", [0, 0, .0002])):
            bad = deepcopy(result)
            bad["deformation"][key] = value
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(trace.OP, bad)
        self.rows[0]["point_mm"] = [-16, 17.36, 5]
        self.assertFalse(self.compare(projection_limit_mm=.0005)["ok"])

    def test_invalid_projection_contract(self):
        for limit in (None, True, -1, 1e-5, .00101, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                trace.validate_request(dict(self.params, projection_limit_mm=limit))
        with self.assertRaises(ValueError):
            trace.validate_request(dict(self.params, projection_limit_mm=.001, allow_deformation=False))
