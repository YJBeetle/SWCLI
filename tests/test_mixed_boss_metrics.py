"""Offline estimates and numeric guards for a single mixed blind boss."""

from copy import deepcopy
import math
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from swcli._model_metrics import mixed_boss
from swcli.batch_preflight import validate_model_geometry

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import verify_disk_grid_sdk as disk


def point(x, y):
    return dict(x=x, y=y)


def line(x, y):
    return dict(kind="line", end_mm=point(x, y))


def hole(x, y, radius=1):
    return dict(center_mm=point(x, y), radius_mm=radius)


def semicircle(x=0):
    return dict(plane="front", profile="mixed", start_mm=point(x-5, 0), segments=[
        line(x+5, 0), dict(kind="arc", center_mm=point(x, 0), direction="ccw", end_mm=point(x-5, 0))])


class MixedBossTests(unittest.TestCase):
    def check(self, params, area, perimeter, cx, cy, depth=6):
        before = deepcopy(params)
        self.assertIsNone(validate_model_geometry("sketch.contour", params, depth))
        metrics = mixed_boss(**params, depth_mm=depth)
        self.assertEqual(params, before)
        self.assertEqual(set(metrics), {"section_area_mm2", "volume_mm3", "surface_area_mm2", "centroid_mm"})
        self.assertAlmostEqual(metrics["section_area_mm2"], area)
        self.assertAlmostEqual(metrics["volume_mm3"], area * depth)
        self.assertAlmostEqual(metrics["surface_area_mm2"], 2 * area + perimeter * depth)
        for axis, value in zip("xyz", (cx, cy, depth/2)):
            self.assertAlmostEqual(metrics["centroid_mm"][axis], value, delta=1e-9)

    def reject(self, params, depth=6):
        with self.assertRaises(ValueError):
            validate_model_geometry("sketch.contour", params, depth)
        with self.assertRaises(ValueError):
            mixed_boss(**params, depth_mm=depth)

    def test_disk_grid_major_with_four_holes_and_complementary_minor(self):
        # Minor cap is a sector less a triangle. Its first moment about the
        # center is -2*9^3/3. The four equal bores balance about (20, 20).
        half = math.acos(12/15)
        cap = 225 * half - 12 * 9
        for major in (True, False):
            params = disk.profile(major)
            area = 221 * math.pi - cap if major else cap
            length = 18 + (38 * math.pi - 30 * half if major else 30 * half)
            y = 20 + (486 if major else -486) / area
            self.check(params, area, length, 20, y)
            params["segments"][1] = dict(kind="arc3", through_mm=point(20, 35 if major else 5),
                                         end_mm=params["start_mm"])
            self.check(params, area, length, 20, y)

    def test_concave_notch_off_center_hole_both_windings_at_large_offsets(self):
        notch = 12.5 * math.pi
        area = 400 - notch - math.pi
        cx = (4000 - 10 * notch - 4 * math.pi) / area
        cy = (4000 - (20 - 20/(3*math.pi)) * notch - 4 * math.pi) / area
        for sign in (-1, 1):
            x, y = 999975, -999975 * sign
            params = dict(plane="front", profile="mixed", start_mm=point(x, y), segments=[
                line(x+20, y), line(x+20, y+20*sign), line(x+15, y+20*sign),
                dict(kind="arc3", through_mm=point(x+10, y+15*sign), end_mm=point(x+5, y+20*sign)),
                line(x, y+20*sign), line(x, y)], holes=[hole(x+4, y+4*sign)])
            self.check(params, area, 70 + 7 * math.pi, x+cx, y+sign*cy, 2.5)

    def test_maximum_holes_and_depth_boundaries(self):
        params = disk.profile(True)
        coords = (14, 18, 22, 26)
        params["holes"] = [hole(x, y) for x in coords for y in coords]
        validate_model_geometry("sketch.contour", params, 1e6)
        validate_model_geometry("sketch.contour", params, math.nextafter(2e-6, math.inf))
        self.reject(dict(params, holes=[*params["holes"], hole(20, 20)]))
        for depth in (True, "6", 0, 2e-6, math.nan, math.inf, math.nextafter(1e6, math.inf), 10**400):
            self.reject(params, depth)

    def test_closed_shape_and_explicit_mixed_front_only(self):
        for fields in (dict(plane="top"), dict(plane="right"), dict(profile="capsule"),
                       dict(profile=None), dict(holes=[]), dict(holes=None),
                       dict(segments=[line(5, 0), line(0, 5), line(-5, 0)])):
            self.reject(dict(semicircle(), **fields))
        params = disk.profile(True)
        del params["profile"]
        with self.assertRaises(ValueError):
            validate_model_geometry("sketch.contour", params, 6)
        for changes in (dict(direction="bad"), dict(end_mm=point(-4, 0)), dict(center_mm=point(1, 0))):
            params = semicircle()
            params["segments"][1].update(changes)
            self.reject(params)
        # An inward arc intersects the far side of this short rectangle.
        self.reject(dict(semicircle(), segments=[line(5, 0), line(5, 4), dict(
            kind="arc", center_mm=point(0, 4), direction="cw", end_mm=point(-5, 4)), line(-5, 0)]))

    def test_circle_interior_and_clearance_including_decimal_boundary(self):
        for holes in ([hole(0, 0)], [hole(0, 1)], [hole(0, 4)], [hole(0, -2)],
                      [hole(0, 2), hole(1, 2)], [hole(0, 2), hole(0, 2, .2)]):
            self.reject(dict(semicircle(), holes=holes))
        for radius in (True, "1", 2e-6, math.nan, math.inf, 10**400):
            self.reject(dict(semicircle(), holes=[hole(0, 2, radius)]))
        # Despite the rounded binary difference > 2.000002, the decimal
        # gap is exactly two tolerances and must be refused.
        params = dict(semicircle(999980), holes=[hole(999980, 2), hole(999982.000002, 2)])
        self.reject(params)
        params["holes"][1] = hole(999982.000003, 2)
        validate_model_geometry("sketch.contour", params, 6)

    def test_raw_coordinates_must_survive_conversion_to_metres(self):
        tiny = 5e-324
        params = semicircle()
        params["start_mm"]["y"] = params["segments"][-1]["end_mm"]["y"] = tiny
        self.reject(params)
        params = semicircle()
        params["segments"][0]["end_mm"]["y"] = tiny
        self.reject(params)
        params = semicircle()
        params["segments"][1]["center_mm"]["x"] = tiny
        self.reject(params)
        params["segments"][1] = dict(kind="arc3", through_mm=point(tiny, 5), end_mm=point(-5, 0))
        self.reject(params)
        self.reject(dict(semicircle(), holes=[hole(tiny, 2)]))

    def test_full_circle_envelope_checks_both_ends_and_exact_arc3_center(self):
        for sign in (-1, 1):
            x = sign * 999995
            params = dict(plane="front", profile="mixed", start_mm=point(x, -5), segments=[
                line(x, 5), dict(kind="arc", center_mm=point(x, 0), direction="ccw", end_mm=point(x, -5))])
            validate_model_geometry("sketch.contour", params, 6)
            for tiny in (-1e-16, 1e-16):
                params["segments"][1]["center_mm"]["y"] = tiny
                self.reject(params)
            middle = point(x - 4 * sign, 3)
            params["segments"][1] = dict(kind="arc3", through_mm=middle, end_mm=point(x, -5))
            validate_model_geometry("sketch.contour", params, 6)
            # Both circumcenters round to x in binary. Moving the third
            # point inward puts the opposite side of the circle out of range.
            middle["y"] = math.nextafter(3, 0)
            self.reject(params)

    def test_unresolvable_moments_refused(self):
        params = dict(plane="front", profile="mixed", start_mm=point(-2, 0), segments=[
            line(2, 0), dict(kind="arc", center_mm=point(0, -400000), direction="ccw", end_mm=point(-2, 0))])
        self.reject(params)
