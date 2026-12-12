import json
import math
import os
from pathlib import Path
import subprocess
import sys
import unittest

from swcli.contour_geometry import validate_contour


def point(x, y):
    return dict(x=x, y=y)


def line(x, y):
    return dict(kind="line", end_mm=point(x, y))


def arc(x, y, cx, cy, direction="ccw"):
    return dict(kind="arc", end_mm=point(x, y), center_mm=point(cx, cy), direction=direction)


class ContourGeometryTests(unittest.TestCase):
    def test_d_shape_preserves_order_and_both_windings(self):
        for direction, sign in (("ccw", 1), ("cw", -1)):
            profile = validate_contour(point(-5, 0), [line(5, 0), arc(-5, 0, 0, 0, direction)])
            self.assertEqual(profile.segments[0].start, (-5, 0))
            self.assertAlmostEqual(profile.signed_area_mm2, sign * 12.5 * math.pi)
            self.assertAlmostEqual(profile.perimeter_mm, 10 + 5 * math.pi)

    def test_minor_and_major_arc_are_distinct(self):
        for direction, angle in (("ccw", math.pi / 2), ("cw", -3 * math.pi / 2)):
            result = validate_contour(point(107, 45), [arc(100, 52, 100, 45, direction), line(107, 45)])
            self.assertAlmostEqual(result.signed_area_mm2, 24.5 * (angle - math.sin(angle)))
            self.assertAlmostEqual(result.perimeter_mm, 7 * (math.sqrt(2) + abs(angle)))

    def test_concave_cut_in_and_rotated_tangent(self):
        profile = validate_contour(point(0, 0), [
            line(20, 0), line(20, 20), line(15, 20), arc(5, 20, 10, 20, "cw"),
            line(0, 20), line(0, 0)])
        self.assertAlmostEqual(profile.signed_area_mm2, 400 - 12.5 * math.pi)
        rotated = validate_contour(point(4, -3), [
            line(16, 13), arc(8, 19, 12, 16), line(-4, 3), arc(4, -3, 0, 0)])
        self.assertAlmostEqual(rotated.signed_area_mm2, 200 + 25 * math.pi)

    def test_unambiguous_bounded_input(self):
        for start in (None, [0, 0], dict(x=0, y=0, z=0), point("0", 0),
                      point(True, 0), point(math.nan, 0), point(math.inf, 0), point(10**500, 0)):
            with self.subTest(start=start), self.assertRaises(ValueError):
                validate_contour(start, [line(2, 0), arc(0, 0, 1, 0)])
        for segments in (None, [], [line(1, 0)] * 65, [None, None],
                         [dict(kind="spline", end_mm=point(2, 0)), arc(0, 0, 1, 0)],
                         [dict(line(2, 0), direction="cw"), arc(0, 0, 1, 0)],
                         [line(2, 0), arc(0, 0, 1, 0, True)],
                         [line(2, 0), dict(kind="arc", end_mm=point(0, 0))],
                         [line(2, 0), arc(0, 0, 1, math.nan)],
                         [line(2, 0), arc(0, 0, 0, 0)],
                         [line(2, 0), arc(0, 0, 0.99, 0)],
                         [line(2, 0), arc(1e-9, 0, 1, 0)],
                         [line(2, 0), arc(2, 0, 1, 0), line(0, 0)],
                         [line(1e-7, 0), arc(0, 0, 5e-8, 0)],
                         [line(2, 0), line(1, 1), line(0, 0)],
                         [arc(2, 0, 1, 0), arc(0, 0, 1, 0)]):
            with self.subTest(segments=segments), self.assertRaises(ValueError):
                validate_contour(point(0, 0), segments)

    def test_refuse_touch_cross_overlap_cusp_and_repeated_vertex(self):
        cases = [
            # Crossing at interior points of lines.
            [line(10, 10), line(0, 10), line(10, 0), arc(0, 0, 5, 0, "cw")],
            # Intersections, tangency and a narrow gap between arc and opposite line.
            *[[line(10, 0), line(10, h), arc(0, h, 5, h, "cw"), line(0, 0)]
              for h in (4, 5, 5.000001)],
            # Two inward-facing arcs on opposite edges.
            *[[arc(10, 0, 5, 0, "cw"), line(10, h), arc(0, h, 5, h, "cw"), line(0, 0)]
              for h in (8, 10, 10.000001)],
            [line(10, 0), line(6, 0), arc(0, 0, 3, 0)],
            [line(10, 0), line(10, 10), line(10, 0), arc(0, 0, 5, 0)],
            [line(10, 0), arc(10, 10, 10, 5, "cw"), line(0, 10), line(0, 0)],
            # Shared endpoint plus a second intersection inside both segments.
            [line(10, 0), arc(6, 4, 6, 0, "cw"), line(0, 0)],
            # Two arcs share (10, 0) and intersect again at (5, -5).
            [arc(10, 0, 5, 0), arc(10, -10, 10, -5), line(0, 0)],
            [arc(10, 0, 5, 0), arc(0, 0, 5, 0, "cw"), line(0, 0)],
            [arc(10, 0, 5, 0), arc(5, 5, 5, 0), line(0, 0)],
        ]
        for segments in cases:
            with self.subTest(segments=segments), self.assertRaises(ValueError):
                validate_contour(point(0, 0), segments)


class ContourPreviewTests(unittest.TestCase):
    def test_documented_example_and_malformed_inputs(self):
        root = Path(__file__).resolve().parents[1]
        example = (root / "docs/design/mixed-contour-sketch.md").read_text(encoding="utf-8")
        request = example.split("<<'JSON'\n", 1)[1].split("\nJSON", 1)[0]
        for text, valid in ((request, True), (request.replace('"direction": "ccw"', '"direction": "x"'), False),
                            ('{"start_mm":{},"start_mm":{},"segments":[]}', False), ("[]", False)):
            with self.subTest(input=text):
                child = subprocess.run([sys.executable, str(root / "scripts/dev/preview-sketch-contour.py")],
                                       input=text, capture_output=True, text=True,
                                       env={**os.environ, "PYTHONPATH": str(root / "src")})
                self.assertEqual(child.returncode, 0 if valid else 1, child.stderr)
                result = json.loads(child.stdout)
                self.assertIs(result["ok"], valid)
                if valid:
                    self.assertFalse(result["native_verified"])
                    self.assertAlmostEqual(result["geometry"]["signed_area_mm2"], 200 + 25 * math.pi)
                else:
                    self.assertEqual(result["error"]["type"], "InvalidArgument")
