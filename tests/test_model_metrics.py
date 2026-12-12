"""Independent analytic checks for plan previews, with no native session."""

from copy import deepcopy
import json
import math
import unittest

from swcli._model_metrics import rectangle_boss, two_hole_plate
from swcli.two_hole_plate import parameters


BOSS = dict(plane="front", width_mm=100, height_mm=60, depth_mm=8)
NOT_LENGTHS = (True, False, None, "10", math.nan, math.inf, -math.inf, 10**400)


class ModelMetricsTests(unittest.TestCase):
    def test_rectangle(self):
        self.assertEqual(rectangle_boss(**BOSS), {
            "section_area_mm2": 6000, "volume_mm3": 48000, "surface_area_mm2": 14560,
            "centroid_mm": {"x": 0, "y": 0, "z": 4},
        })
        upper = rectangle_boss(plane="front", width_mm=1e6, height_mm=1e6, depth_mm=1e6)
        self.assertEqual(upper["volume_mm3"], 1e18)
        json.dumps(upper, allow_nan=False)

    def test_rectangle_rejects_invalid_or_unresolvable_dimensions(self):
        with self.assertRaises(ValueError):
            rectangle_boss(**dict(BOSS, plane="right"))
        for key in ("width_mm", "height_mm", "depth_mm"):
            for value in (*NOT_LENGTHS, -1, 0, 2e-6, math.nextafter(1e6, math.inf)):
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    rectangle_boss(**{**BOSS, key: value})

    def test_asymmetric_through_holes(self):
        request = parameters()
        original = deepcopy(request)
        metrics = two_hole_plate(**request)
        self.assertEqual(request, original)
        json.dumps(metrics, allow_nan=False)
        area = 200 - 5 * math.pi
        self.assertAlmostEqual(metrics["section_area_mm2"], area)
        self.assertAlmostEqual(metrics["volume_mm3"], 10 * area)
        self.assertAlmostEqual(metrics["surface_area_mm2"], 1000 + 50 * math.pi)
        self.assertAlmostEqual(metrics["centroid_mm"]["x"], 8 * math.pi / area)
        self.assertAlmostEqual(metrics["centroid_mm"]["y"], 2 * math.pi / area)
        self.assertEqual(metrics["centroid_mm"]["z"], 5)
        self.assertAlmostEqual(metrics["hole_center_distance_mm"], math.sqrt(58))
        self.assertAlmostEqual(metrics["hole_wall_gap_mm"], math.sqrt(58) - 3)
        self.assertEqual(metrics["hole_edge_clearances_mm"], [
            dict(left=13, right=5, bottom=6, top=2), dict(left=5, right=11, bottom=2, top=4),
        ])

    def test_decimal_minimum_clearance_and_neighbours(self):
        request = dict(parameters(), lower_left_mm=dict(x=-5, y=-5), upper_right_mm=dict(x=5, y=5),
                       holes=[dict(center_mm=dict(x=2.9, y=0), radius_mm=1.1),
                              dict(center_mm=dict(x=-0.4, y=0), radius_mm=1.2)])
        result = two_hole_plate(**request)
        self.assertEqual(result["hole_wall_gap_mm"], 1)
        self.assertEqual(result["hole_edge_clearances_mm"][0]["right"], 1)
        for direction in (0, 3):
            request["holes"][0]["center_mm"]["x"] = math.nextafter(2.9, direction)
            with self.assertRaises(ValueError):
                two_hole_plate(**request)

    def test_plate_limits_and_order(self):
        request = dict(parameters(), lower_left_mm=dict(x=-100, y=-100), upper_right_mm=dict(x=100, y=100),
                       holes=[dict(center_mm=dict(x=0, y=y), radius_mm=25) for y in (74, -74)])
        result = two_hole_plate(**request)
        self.assertEqual(result["hole_wall_gap_mm"], 98)
        self.assertEqual(result["centroid_mm"], dict(x=0, y=0, z=5))
        for changes in (dict(plane="top"), dict(depth_mm=0), dict(holes=request["holes"][::-1]),
                        dict(holes=[]), dict(lower_left_mm=dict(x=-99, y=-100)),
                        dict(lower_left_mm=dict(x=-101, y=-100), upper_right_mm=dict(x=101, y=100))):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                two_hole_plate(**{**request, **changes})

    def test_plate_invalid_numbers(self):
        for value in NOT_LENGTHS:
            request = parameters()
            for parent, key in ((request, "depth_mm"), (request["upper_right_mm"], "y"),
                                (request["holes"][0]["center_mm"], "x"), (request["holes"][1], "radius_mm")):
                previous, parent[key] = parent[key], value
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    two_hole_plate(**request)
                parent[key] = previous
