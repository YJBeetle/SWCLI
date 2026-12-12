"""Independent blind-depth limits, native geometry, and public trial controls."""
import importlib
import math
from pathlib import Path
import sys
import unittest
from unittest import mock

from swcli.two_hole_plate import properties, validate
import test_plate_sizes as sizes
import test_two_hole_plate as legacy


with mock.patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    trial = importlib.import_module("verify-public-plate-depths")


class PlateDepthTests(unittest.TestCase):
    def test_depth_bounds_and_invalid_input_before_com(self):
        self.assertEqual(properties()["depth_mm"], dict(type="number", minimum=1, maximum=50))
        for depth in (1, 1.01, 10, 12.375, 50):
            params = dict(legacy.parameters(), depth_mm=depth)
            self.assertEqual(legacy.validate_operation_request(legacy.OP, params, **legacy.CTX), params)
            validate(**params)
        for depth in (True, False, None, "10", 0, -1, math.nan, math.inf, -math.inf,
                      math.nextafter(1., 0.), math.nextafter(50., math.inf), 10**400):
            with self.subTest(depth=depth):
                params = dict(legacy.parameters(), depth_mm=depth)
                with self.assertRaises(ValueError):
                    legacy.validate_operation_request(legacy.OP, params, **legacy.CTX)
                with self.assertRaises(ValueError):
                    validate(**params)
                with mock.patch.object(legacy.adapter, "_native_windows") as platform:
                    result, sketch, boss = legacy.adapter.create_plate(
                        app=None, document=None, expected_stamp=0, check_target=None, values=params)
                    platform.assert_not_called()
                    self.assertFalse(result["ok"] or result["modification_may_have_happened"])
                    self.assertIsNone(sketch)
                    self.assertIsNone(boss)

    def test_new_trial_only_changes_depth_and_keeps_default_regressions(self):
        original, new = sizes.trial.cases(), trial.cases()
        self.assertEqual({k: v["depth_mm"] for k, v in new.items()}, {"cli": 1, "sdk": 50, "mcp": 1})
        for route, values in new.items():
            self.assertEqual(dict(values, depth_mm=10), original[route])
        self.assertEqual(legacy.gate.request()["depth_mm"], 10)
        sizes.PlateSizeTests().check_hosted(trial.DepthClients, new, refusals=4)

    def test_native_and_public_reopen_at_limits_and_fractional_depth(self):
        fixtures = [*trial.cases().values(), dict(legacy.parameters(), depth_mm=12.375)]
        for params in fixtures:
            with self.subTest(params=params), mock.patch.multiple(legacy, **sizes.native_data(params)), \
                    mock.patch.object(legacy.gate, "request", return_value=params):
                legacy.PlateTests().worker(None)
                legacy.PlateTests().test_public_scenario_and_trace()
                expected = validate(**params)
                depth = params["depth_mm"]
                for change in ("volume", "area", "centroid"):
                    metrics = legacy.metrics()
                    if change == "volume":
                        metrics["volume_mm3"] += 1
                    elif change == "area":
                        metrics["surface_area_mm2"] -= 1
                    else:
                        metrics["centroid_mm"]["z"] = 5
                    with self.assertRaises(legacy.OperationResultInvalid):
                        legacy.validate_operation_result(legacy.OP, dict(legacy.receipt(), metrics=metrics))
                    with self.assertRaises(RuntimeError):
                        legacy.gate.verify_metrics(metrics, params)
                for change in ("far-end", "side", "bore"):
                    rows = legacy.faces()
                    if change == "far-end":
                        rows[1]["surface_geometry"]["plane"]["point_mm"][2] = 10
                    elif change == "side":
                        rows[2]["area_mm2"] += 0.1
                    else:
                        rows[-1]["area_mm2"] += 0.1
                    with self.assertRaises(RuntimeError):
                        legacy.adapter.verify_solid(legacy.metrics(), rows, expected, depth_mm=depth)
                    with self.assertRaises(RuntimeError):
                        legacy.gate.verify_faces(dict(face_count=8, entities=rows), params)
