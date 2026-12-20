"""Analytic front-contour extents and SVG path semantics."""

from decimal import Decimal
import json
from pathlib import Path
import runpy
import sys
from unittest import TestCase, mock

from swcli.sdk import BatchStep


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/dev/preview-batch-sketch.py"
preview = runpy.run_path(str(SCRIPT))
with mock.patch.object(sys, "path", [str(ROOT / "scripts/ci"), *sys.path]):
    import verify_disk_grid_sdk as disk


def profile(parameters):
    return preview["profile"](BatchStep("sketch.contour", parameters))


def bounds(shape):
    x, y = zip(*shape.points)
    return min(x), max(x), min(y), max(y)


def path(shape):
    x0, x1, y0, y1 = bounds(shape)
    return preview["contour_path"](shape.contour, (x0+x1)/2, (y0+y1)/2, Decimal(2))


class MixedContourPreview(TestCase):
    def test_complementary_arcs_both_windings_and_three_point_equivalents(self):
        for major in (True, False):
            for clockwise in (True, False):
                with self.subTest(major=major, clockwise=clockwise):
                    p = disk.profile(major)
                    line, arc = p["segments"]
                    if clockwise:
                        p["start_mm"], line["end_mm"] = line["end_mm"], p["start_mm"]
                        arc.update(end_mm=p["start_mm"], direction="cw")
                    shape = profile(p)
                    self.assertEqual(shape.name, "Mixed contour")
                    self.assertEqual(bounds(shape), (5, 35, 8, 35) if major else (11, 29, 5, 8))
                    drawing = path(shape)
                    x = -18 if major != clockwise else 18
                    y = 27 if major else -3
                    self.assertTrue(drawing.startswith(
                        f"M {x} {y} L {-x} {y} A 30 30 0 {int(major)} {int(clockwise)} {x} {y} Z"))
                    self.assertEqual(drawing.count("M "), 5 if major else 1)
                    if major:
                        for u, v in disk.centers(10):
                            a, b = 2*(u-20), 43-2*v
                            left, right = f"{a-2:g} {b:g}", f"{a+2:g} {b:g}"
                            self.assertIn(f"M {left} A 2 2 0 0 1 {right} A 2 2 0 0 1 {left} Z", drawing)
                    p["segments"][1] = dict(kind="arc3", through_mm=dict(x=20, y=35 if major else 5),
                                            end_mm=p["start_mm"])
                    self.assertEqual(path(profile(p)), drawing)

    def test_concave_semicircle_and_sixteen_holes(self):
        p = dict(plane="front", profile="mixed", start_mm=dict(x=0, y=0), segments=[
            dict(kind="line", end_mm=dict(x=20, y=0)),
            dict(kind="line", end_mm=dict(x=20, y=20)),
            dict(kind="line", end_mm=dict(x=15, y=20)),
            dict(kind="arc3", through_mm=dict(x=10, y=15), end_mm=dict(x=5, y=20)),
            dict(kind="line", end_mm=dict(x=0, y=20)),
            dict(kind="line", end_mm=dict(x=0, y=0))],
            holes=[dict(center_mm=dict(x=x, y=y), radius_mm=.8)
                   for x in (2, 6, 12, 18) for y in (1, 4, 7, 10)])
        shape = profile(p)
        self.assertEqual(bounds(shape), (0, 20, 0, 20))
        drawing = path(shape)
        self.assertIn("L 10 -20 A 10 10 0 0 1 -10 -20 L -20 -20", drawing)
        self.assertEqual(drawing.count("Z"), 17)
        self.assertEqual(drawing.count("A 1.6 1.6 "), 32)
        p["holes"][0]["center_mm"] = dict(x=10, y=19)
        with self.assertRaisesRegex(ValueError, "inside"):
            profile(p)

    def test_endpoint_close_to_a_cardinal_point_does_not_extend_the_sweep(self):
        p = dict(plane="front", profile="mixed", start_mm=dict(x=5, y=0), segments=[
            dict(kind="arc", center_mm=dict(x=0, y=0), direction="ccw",
                 end_mm=dict(x=1e-6, y=4.9999999999999)),
            dict(kind="line", end_mm=dict(x=5, y=0))])
        self.assertEqual(bounds(profile(p)), (Decimal("1e-6"), 5, 0, Decimal("4.9999999999999")))

    def test_documented_arc3_and_front_only(self):
        doc = (ROOT / "docs/design/batch-sketch-preview.md").read_text("utf-8")
        plan = json.loads(doc.split("segment.svg <<'JSON'\n")[1].split("\nJSON")[0])
        p = plan[0]["parameters"]
        shape = profile(p)
        self.assertEqual(bounds(shape), (5, 35, 8, 35))
        self.assertIn("M -6 3 A 6 6 0 0 1 6 3 A 6 6 0 0 1 -6 3 Z", path(shape))
        for plane in ("right", "top"):
            with self.assertRaisesRegex(ValueError, "front"):
                profile(dict(p, plane=plane))
