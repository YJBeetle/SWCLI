"""Offline checks of the documented L profile, simple loops and syntax guards."""

from contextlib import redirect_stdout
import io
import json
import math
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest

from swcli.cli import main as cli
from test_batch_model_references import model


DEV = Path(__file__).resolve().parents[1] / "scripts/dev"
SCRIPT = DEV / "scad-polygon-batch.py"
compile_batch = runpy.run_path(str(SCRIPT))["compile_batch"]
EXAMPLE = SCRIPT.with_suffix(".md").read_bytes().split(b"~~~scad", 1)[1].split(b"~~~", 1)[0]


def convert(source, *args):
    return subprocess.run([sys.executable, "-I", str(SCRIPT), *args],
                          input=source, capture_output=True, timeout=30)


def polygon(points):
    return b"linear_extrude(height=10) polygon(points=" + json.dumps(points).encode() + b");"


class ScadPolygonTests(unittest.TestCase):
    def test_documented_ell_through_cli_and_estimate(self):
        result = convert(EXAMPLE, "--unit", "mm")
        result.check_returncode()
        self.assertEqual(result.stderr, b"")
        self.assertEqual(json.loads(result.stdout) + [{"operation": "document.save"}], model.POLYGON_PLAN)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "plan.json"
            path.write_bytes(result.stdout)
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cli(["batch-check", str(path), "--json"]), 0)
            checked = json.loads(out.getvalue())
            self.assertTrue(checked["ok"] and checked["offline"])
            self.assertFalse(checked["executed"])
            self.assertEqual(checked["steps"][1]["bindings"], [
                {"parameter": "sketch_id", "step": 1, "field": "sketch.sketch_id"},
            ])
            estimate = subprocess.run([sys.executable, "-I", str(DEV / "estimate-batch.py"), str(path)],
                                      capture_output=True, check=True, timeout=30)
            self.assertEqual(path.read_bytes(), result.stdout)
        report = json.loads(estimate.stdout)
        self.assertEqual(report["batch_check"], checked)
        self.assertFalse(report["executed"] or report["measured"])
        self.assertEqual(report["estimate"], dict(section_area_mm2=150, volume_mm3=1500,
                         surface_area_mm2=1000, centroid_mm=dict(x=-2.5, y=0, z=5)))

    def test_preserve_order_winding_and_fractional_coordinates(self):
        for points in (model.ELL, model.ELL[::-1], [(0, -2.25), (-3.5, 0), (2.125, 1)]):
            source = polygon(points).replace(b"height=10", b"height = 1.25")
            sketch, boss = compile_batch(source, unit="mm")
            self.assertEqual(sketch["parameters"]["vertices_mm"], [dict(x=x, y=y) for x, y in points])
            self.assertEqual(boss["parameters"]["depth_mm"], 1.25)

    def test_vertex_limit(self):
        for count in (64, 65):
            points = [[round(10*fn(math.tau*i/count), 8) for fn in (math.cos, math.sin)] for i in range(count)]
            if count == 64:
                plan = compile_batch(polygon(points), unit="mm")
                self.assertEqual(len(plan[0]["parameters"]["vertices_mm"]), count)
            else:
                with self.assertRaises(ValueError):
                    compile_batch(polygon(points), unit="mm")

    def test_no_repairs(self):
        for points in ([], [(0,0), (0,1)], model.ELL + [model.ELL[0]],
                       [(0,0), (3,0), (3,4), (3,0)], [(0,0), (1,0), (2,0), (0,2)],
                       [(0,0), (3,3), (0,3), (3,0)], [(0,0), (3,0), (3,2), (1,0), (0,2)],
                       [(0,0), (0.000001,0), (0,1)]):
            with self.subTest(points=points), self.assertRaises(ValueError):
                compile_batch(polygon(points), unit="mm")

    def test_only_one_literal_extrusion(self):
        for source in (
            b"", EXAMPLE + EXAMPLE, EXAMPLE.rstrip()[:-1], b" " * 4096 + EXAMPLE,
            b"translate([1,2,3]) " + EXAMPLE, b"include <other.scad>\n" + EXAMPLE,
            b"// ignored?\n" + EXAMPLE, EXAMPLE + b"\x00", EXAMPLE.replace(b"points=", b""),
            EXAMPLE.replace(b"]);", b"],paths=[[0,1,2,3,4,5]]);"),
            EXAMPLE.replace(b"10)", b"10,center=false)"), EXAMPLE.replace(b"10)", b"10,twist=5)"),
            EXAMPLE.replace(b"]\n]", b"],\n]"), EXAMPLE.replace(b"polygon", b"poly gon"),
            *(EXAMPLE.replace(b"-10,-5", value) for value in
              (b"-10,-5,0", b"1 0,-5", b"x,y", b"1+1,0", b"-10", b"0xff,0", b"true,0", b"\xff,0")),
            *(EXAMPLE.replace(b"height=10", b"height=" + value) for value in
              (b"-1", b"0", b"0.000002", b"1000001", b"1e2", b"NaN", b"sin(5)", b"12mm",
               b"1.0000000000000000001", b"9"*400, b"0." + b"0"*330 + b"1")),
        ):
            with self.subTest(source=source), self.assertRaises(ValueError):
                compile_batch(source, unit="mm")

    def test_cli_errors_leave_stdout_empty(self):
        for source, args in ((EXAMPLE, []), (EXAMPLE, ["--unit", "cm"]),
                             (polygon(model.ELL + [model.ELL[0]]), ["--unit", "mm"])):
            with self.subTest(args=args):
                result = convert(source, *args)
                self.assertEqual((result.returncode, result.stdout), (2, b""))
                self.assertIn(b"error:", result.stderr)
