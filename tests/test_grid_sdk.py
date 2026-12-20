"""The SDK fixture uses actual centers, wall areas and axes, never enumeration order."""
import math
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import verify_grid_sdk as grid


class GridSdkTests(unittest.TestCase):
    def test_anchor_requires_four_distinct_current_ids(self):
        circles = [dict(geometry=dict(complete_circle=True, center_mm=dict(x=x, y=y)),
                        references=dict(center=f"{x}-{y}")) for x in (45, 34) for y in (42, 34)]
        self.assertEqual(grid.anchor(circles), "34-34")
        circles[0]["references"]["center"] = "34-34"
        with self.assertRaises(ValueError):
            grid.anchor(circles)

    def test_shifted_or_blind_hole_is_not_equivalent(self):
        planes = [dict(surface_kind="plane")] * 8
        holes = [dict(surface_kind="cylinder", area_mm2=40*math.pi, surface_geometry=dict(
            cylinder=dict(radius_mm=2, axis_point_mm=[x, y, 0], axis_direction=[0, 0, 1])))
            for x in (44, 35) for y in (41, 35)]
        bodies = [dict(faces=planes + holes), dict(faces=planes[:6])]
        grid.check_plate(bodies)
        holes[0]["area_mm2"] /= 2
        with self.assertRaises(ValueError):
            grid.check_plate(bodies)
        holes[0]["area_mm2"] *= 2
        holes[0]["surface_geometry"]["cylinder"]["axis_point_mm"][0] += .1
        with self.assertRaises(ValueError):
            grid.check_plate(bodies)
