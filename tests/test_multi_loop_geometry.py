import math
import unittest

from swcli.multi_loop_geometry import validate_rectangle_with_holes
from swcli.polygon_geometry import TOLERANCE_MM


def point(x, y):
    return {"x": x, "y": y}


def hole(x, y, radius=1):
    return {"center_mm": point(x, y), "radius_mm": radius}


def frame(*holes):
    return validate_rectangle_with_holes(point(-10, -5), point(10, 5), holes)


class RectangleWithHolesTests(unittest.TestCase):
    def test_signed_moments_and_all_boundaries_preserve_input_order(self):
        holes = [hole(4, 2), hole(-3, -1, 2)]
        result = frame(*holes)
        area = 200 - 5 * math.pi
        self.assertEqual(result.outer.vertices_mm, ((-10, -5), (10, -5), (10, 5), (-10, 5)))
        self.assertAlmostEqual(result.area_mm2, area)
        self.assertAlmostEqual(result.perimeter_mm, 60 + 6 * math.pi)
        self.assertAlmostEqual(result.centroid_mm[0], 8 * math.pi / area)
        self.assertAlmostEqual(result.centroid_mm[1], 2 * math.pi / area)
        self.assertEqual(result.centroid_mm, frame(*reversed(holes)).centroid_mm)
        holes[0]["center_mm"]["x"] = -3
        self.assertEqual(result.holes[0].center_mm, (4, 2))

    def test_translation_and_circle_at_center(self):
        result = validate_rectangle_with_holes(
            point(999980, -1000000), point(1000000, -999990), [hole(999990, -999995, 4)])
        self.assertEqual(result.centroid_mm, (999990, -999995))
        self.assertAlmostEqual(result.area_mm2, 200 - 16 * math.pi)

    def test_count_and_shape(self):
        grid = [hole(x, y, 0.25) for x in range(-4, 4) for y in range(-4, 4)]
        self.assertEqual(len(frame(*grid).holes), 64)
        for raw in (None, [], {}, "holes", grid + [hole(8, 0)], [None], [point(0, 0)],
                    [dict(hole(0, 0), extra=1)], [dict(hole(0, 0), center_mm=[0, 0])]):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                validate_rectangle_with_holes(point(-10, -5), point(10, 5), raw)

    def test_rejects_invalid_frame_without_reordering_or_snapping(self):
        for upper in (point(0, 5), point(5, -1), point(1e-6, 5), point(1000001, 5),
                      {"x": 5, "y": 5, "z": 0}):
            with self.subTest(upper=upper), self.assertRaises(ValueError):
                validate_rectangle_with_holes(point(0, 0), upper, [hole(2, 2)])

    def test_nonfinite_overflow_and_non_numeric_inputs(self):
        for value in (True, "1", None, math.inf, -math.inf, math.nan, 10**500):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    validate_rectangle_with_holes(point(0, 0), point(value, 5), [hole(2, 2)])
                with self.assertRaises(ValueError):
                    frame(hole(0, value))
                with self.assertRaises(ValueError):
                    frame(hole(0, 0, value))
        for radius in (-1, 0, 2 * TOLERANCE_MM):
            with self.assertRaises(ValueError):
                frame(hole(0, 0, radius))

    def test_all_walls_outside_tangent_and_ambiguous(self):
        for disk in (hole(-9, 0), hole(9, 0), hole(0, -4), hole(0, 4), hole(-20, -20),
                     hole(0, 0, 6), hole(9.5, 4.5), hole(0, 4 - 2e-6), hole(-9 + 1e-6, 0)):
            with self.subTest(disk=disk), self.assertRaisesRegex(ValueError, "inside"):
                frame(disk)
        frame(hole(9 - 3e-6, 0))

    def test_pairwise_checks_include_nested_nonadjacent_and_diagonal_pairs(self):
        for disk in (hole(0, 0), hole(0, 0, 2), hole(0.1, 0, 0.25), hole(1, 1),
                     hole(1.2, 1.6), hole(3, 0, 2), hole(2 + 2e-6, 0)):
            with self.subTest(disk=disk), self.assertRaisesRegex(ValueError, "holes 0 and 2"):
                frame(hole(0, 0), hole(-6, 0), disk)
        frame(hole(0, 0), hole(2 + 3e-6, 0))

    def test_gap_at_threshold_cannot_round_up_after_translation(self):
        origin = 999900
        for disks in ([hole(origin + 1.000002, 0)],
                      [hole(origin + 4, 0), hole(origin + 6.000002, 0)]):
            with self.subTest(disks=disks), self.assertRaises(ValueError):
                validate_rectangle_with_holes(point(origin, -5), point(origin + 10, 5), disks)
        validate_rectangle_with_holes(point(origin, -5), point(origin + 10, 5),
                                      [hole(origin + 4, 0), hole(origin + 6.000003, 0)])
