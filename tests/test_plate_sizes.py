"""Hosted plate cases and independent offline native data for the new dimensions."""
import importlib
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

from swcli.daemon.server import _error_response, validate_request
from swcli.two_hole_plate import validate
import test_two_hole_plate as legacy
from test_multi_loop_native import faces, profile

with mock.patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    trial = importlib.import_module("verify-public-plate-sizes")


def native_data(params):
    right, top = (params["upper_right_mm"][k] for k in "xy")
    holes = [(hole["center_mm"]["x"], hole["center_mm"]["y"], hole["radius_mm"])
             for hole in params["holes"]]
    section = 4*right*top - math.pi * sum(r**2 for _, _, r in holes)
    depth = params["depth_mm"]
    wall = depth * (4*(right + top) + 2*math.pi*sum(r for _, _, r in holes))

    def measured():
        x, y = (-math.pi * sum(h[i]*h[2]**2 for h in holes) / section for i in (0, 1))
        return dict(solid_body_count=1, volume_mm3=depth*section, surface_area_mm2=2*section + wall,
                    centroid_mm=dict(x=x, y=y, z=depth/2))

    def surfaces():
        rows = faces()
        for row in rows[:6]:
            plane = row["surface_geometry"]["plane"]
            nx, ny, nz = plane["outward_normal"]
            plane["point_mm"] = [nx*right, ny*top, max(nz, 0)*depth]
            row["area_mm2"] = section if nz else 2*depth*(top if nx else right)
        for row, (x, y, radius) in zip(rows[6:], holes):
            row["surface_geometry"]["cylinder"].update(axis_point_mm=[x, y, depth], radius_mm=radius)
            row["area_mm2"] = math.tau * radius * depth
        return rows

    def segments():
        result = profile()
        pending = list(holes)
        for segment in result.GetSketchSegments:
            if segment.GetType == 1:
                x, y, radius = pending.pop()
                segment.GetCenterPoint2.X = x/1000
                segment.GetCenterPoint2.Y = y/1000
                segment.GetRadius = radius/1000
            else:
                for point in (segment.GetStartPoint2, segment.GetEndPoint2):
                    point.X = math.copysign(right/1000, point.X)
                    point.Y = math.copysign(top/1000, point.Y)
        return result

    return dict(parameters=lambda: params, metrics=measured, faces=surfaces, profile=segments)


class PlateSizeTests(unittest.TestCase):
    def test_limits(self):
        for params in (trial.plate(10, 10, (3, 0, 1), (0, 0, 1)),
                       trial.plate(200, 200, (74, 0, 25), (-74, 0, 25)),
                       trial.plate(10, 10, (2.9, 0, 1.1), (-0.4, 0, 1.2))):
            self.assertEqual(legacy.validate_operation_request(legacy.OP, params, **legacy.CTX), params)
            validate(**params)
        for params in (trial.plate(9.99, 10, (2, 0, 1), (-2, 0, 1)),
                       trial.plate(200, 200.01, (2, 0, 1), (-2, 0, 1)),
                       trial.plate(200, 100, (50, 0, 25.01), (-50, 0, 25)),
                       trial.plate(20, 20, (5, 0, .999), (-5, 0, 1)),
                       trial.plate(10, 10, (math.nextafter(3, 4), 0, 1), (0, 0, 1)),
                       trial.plate(10, 10, (math.nextafter(3, 2), 0, 1), (0, 0, 1)),
                       trial.plate(20, 20, (0, -5, 1), (0, 5, 1)),
                       trial.plate(20, 20, (0, 1, 1), (0, -1, 1))):
            with self.subTest(params=params), self.assertRaises(ValueError):
                legacy.validate_operation_request(legacy.OP, params, **legacy.CTX)

    def test_native_meter_conversion_preserves_nonzero_coordinates_and_order(self):
        high, low = 0.031000000000000003, 0.031
        self.assertGreater(high, low)
        self.assertEqual(high / 1000, low / 1000)
        for first, second, reason in (
                ((1e-321, 5, 3), (0, -5, 3), "underflows"),
                ((12, 0, 3), (-12, -5e-324, 3), "underflows"),
                ((high, -5, 3), (low, 5, 3), "order changes")):
            params = trial.plate(40, 20, first, second)
            with self.subTest(params=params), self.assertRaisesRegex(ValueError, reason):
                legacy.validate_operation_request(legacy.OP, params, **legacy.CTX)
        # Rounding X to a tie is safe when Y already preserves the requested order.
        for x in (high, low, 0.0311):
            params = trial.plate(40, 20, (x, 5, 3), (low, -5, 3))
            expected = validate(**params)
            manager = mock.Mock()
            legacy.adapter.create_segments(manager, expected, lambda name, action: action())
            a, b = manager.CreateCircleByRadius.call_args_list
            self.assertGreater(a.args[:2], b.args[:2])

    def test_cli_round_trip_and_rejection_before_transport(self):
        parser = legacy.cli.build_parser()
        params = trial.cases()["cli"]

        def arguments():
            return parser.parse_args(["feature", "two-hole-plate", "--plane", "front", "--depth-mm", "10",
                                      "--lower-left-mm", json.dumps(params["lower_left_mm"]),
                                      "--upper-right-mm", json.dumps(params["upper_right_mm"]),
                                      "--holes", json.dumps(params["holes"]), "--document", legacy.CTX["document_id"],
                                      "--if-update-stamp", "0", "--lease", legacy.CTX["lease_id"], "--json"])

        op, values, as_json, *context = legacy.cli._typed_operation(arguments())
        self.assertEqual((op, values, as_json, context), (legacy.OP, params, True, list(legacy.CTX.values())))
        params["holes"][0]["center_mm"]["x"] = 16.5
        with self.assertRaisesRegex(ValueError, "hole must clear every plate edge"):
            legacy.cli._typed_operation(arguments())

    def test_worker_and_reader(self):
        for route, params in trial.cases().items():
            with self.subTest(route=route), mock.patch.multiple(legacy, **native_data(params)):
                legacy.PlateTests().worker(None)
                expected = validate(**params)
                manager = mock.Mock()
                legacy.adapter.create_segments(manager, expected, lambda name, action: action())
                self.assertEqual(manager.CreateCircleByRadius.call_args_list, [
                    mock.call(h["center_mm"]["x"]/1000, h["center_mm"]["y"]/1000, 0., h["radius_mm"]/1000)
                    for h in params["holes"]])
                rows = legacy.faces()
                observation = dict(face_count=8, entities=rows)
                legacy.gate.verify_faces(observation, params)
                legacy.gate.verify_metrics(legacy.metrics(), params)
                rows[2]["surface_geometry"]["plane"]["point_mm"][0] += .01
                with self.assertRaises(RuntimeError):
                    legacy.gate.verify_faces(observation, params)
                with self.assertRaises(RuntimeError):
                    legacy.adapter.verify_solid(legacy.metrics(), rows, expected, depth_mm=params["depth_mm"])
                with self.assertRaises(legacy.OperationResultInvalid):
                    legacy.validate_operation_result(legacy.OP, dict(legacy.receipt(), dimensions=legacy.gate.request()))

    def test_hosted_sdk_mcp_requests_and_preflight(self):
        self.check_hosted(trial.PlateClients, trial.cases(), refusals=2)

    def check_hosted(self, clients, fixtures, *, refusals):
        def transport(operation, parameters, **kwargs):
            self.assertEqual(operation, legacy.OP)
            for key, value in legacy.CTX.items():
                self.assertEqual(kwargs[key], value)
            wire = dict(api_version="swcli/v1", operation=operation, parameters=parameters,
                        request_id=kwargs["request_id"], session_id=kwargs["session_id"], **legacy.CTX)
            try:
                validate_request(wire)
            except ValueError as error:
                return _error_response(wire["request_id"], type(error).__name__, str(error))
            self.assertEqual(parameters, legacy.parameters())
            return dict(api_version="swcli/v1", success=True, duration_ms=12,
                        request_id=wire["request_id"], result=legacy.receipt())

        def call(name, arguments):
            reply = legacy.DaemonBridge(session_id="agent").call(name, arguments)
            return reply, dict(isError=not reply["success"])

        with tempfile.TemporaryDirectory() as tmp:
            command = mock.Mock(return_value=dict(document=legacy.document()))
            client = clients(Path(tmp), ("127.0.0.1", 1), "agent", command)
            client.stdio.call = mock.Mock(side_effect=call)
            for route in ("sdk", "mcp"):
                params = fixtures[route]
                target = "swcli.sdk.client" if route == "sdk" else "swcli.mcp"
                with mock.patch.multiple(legacy, **native_data(params)), \
                     mock.patch(target + ".call_daemon", side_effect=transport) as wire:
                    result = getattr(client, route)(route, legacy.OP, params, **legacy.CTX)
                    self.assertEqual(result, legacy.receipt())
                    self.assertEqual(wire.call_count, 1 if route == "sdk" else refusals + 1)
            self.assertEqual(command.call_count, refusals + 1)
            self.assertEqual(client.surfaces, {"sdk", "mcp"})
