"""Offline checks of nominal two-circle hulls, batch references and rejected inputs."""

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

from swcli._model_metrics import capsule_boss
from swcli.cli import main as cli
from test_batch_contour_reference import PLAN


DEV = Path(__file__).resolve().parents[1] / "scripts/dev"
SCRIPT = DEV / "scad-capsule-batch.py"
compile_batch = runpy.run_path(str(SCRIPT))["compile_batch"]
EXAMPLE = SCRIPT.with_suffix(".md").read_bytes().split(b"~~~scad", 1)[1].split(b"~~~", 1)[0]


def convert(source, *args):
    return subprocess.run([sys.executable, "-I", str(SCRIPT), *args],
                          input=source, capture_output=True, timeout=30)


def hull(first, second, depth="10"):
    def circle(x, y, radius):
        return f"translate([{x},{y}]) circle(r={radius});"
    return (f"linear_extrude(height={depth}) hull() {{" + circle(*first) + circle(*second) + "}").encode()


class ScadCapsuleTests(unittest.TestCase):
    def test_documented_input_matches_gate_and_real_offline_tools(self):
        result = convert(EXAMPLE, "--unit", "mm")
        result.check_returncode()
        self.assertEqual(result.stderr, b"")
        self.assertEqual(json.loads(result.stdout) + [dict(operation="document.save")], PLAN)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "plan.json"
            path.write_bytes(result.stdout)
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cli(["batch-check", str(path), "--json"]), 0)
            checked = json.loads(out.getvalue())
            self.assertTrue(checked["ok"] and checked["offline"])
            self.assertFalse(checked["executed"])
            self.assertEqual(checked["steps"][1]["bindings"], [
                dict(parameter="sketch_id", step=1, field="sketch.sketch_id"),
            ])
            estimate = subprocess.run([sys.executable, "-I", str(DEV / "estimate-batch.py"), str(path)],
                                      capture_output=True, check=True, timeout=30)
            self.assertEqual(path.read_bytes(), result.stdout)
        report = json.loads(estimate.stdout)
        self.assertEqual(report["batch_check"], checked)
        self.assertFalse(report["measured"] or report["executed"])
        metrics = report["estimate"]
        self.assertAlmostEqual(metrics["section_area_mm2"], 200 + 25*math.pi)
        self.assertAlmostEqual(metrics["volume_mm3"], 2000 + 250*math.pi)
        self.assertAlmostEqual(metrics["surface_area_mm2"], 800 + 150*math.pi)
        self.assertEqual(metrics["centroid_mm"], dict(x=0, y=0, z=5))

    def test_decimal_offset_and_reversed_child_order(self):
        a, b = (-1.5, -0.1, 0.2), (8, "-0.10", "0.200")
        plan = compile_batch(hull(b, a, "1.25"), unit="mm")
        self.assertEqual(plan, compile_batch(hull(a, b, "1.25"), unit="mm"))
        profile = plan[0]["parameters"]
        self.assertEqual(profile["start_mm"], dict(x=-1.5, y=-0.3))
        self.assertEqual(profile["segments"][1]["end_mm"], dict(x=8, y=0.1))
        self.assertEqual(profile["segments"][3]["end_mm"], profile["start_mm"])
        metrics = capsule_boss(**profile, depth_mm=plan[1]["parameters"]["depth_mm"])
        self.assertEqual(metrics["centroid_mm"]["x"], 3.25)
        self.assertAlmostEqual(metrics["centroid_mm"]["y"], -0.1)
        self.assertEqual(metrics["centroid_mm"]["z"], 0.625)

    def test_no_alignment_or_radius_repair(self):
        for a, b in (
            ((0, 1, 2), (4, "1.00000000000000001", 2)),
            ((0, 1, 2), (4, 1, "2.00000000000000001")),
            ((0, 1, 2), (4, 1, "2.000000001")), ((0, 0, 2), (4, "0.000000001", 2)),
            ((0, 1, 2), (0, 1, 2)), ((0, 1, 2), (0, 2, 2)),
            ((0, 1, 0), (4, 1, 0)), ((0, 1, -1), (4, 1, -1)),
            ((0, 1, 1), ("0.000001", 1, 1)), ((0, 1, "0.000001"), (4, 1, "0.000001")),
            ((0, 999999, 2), (4, 999999, 2)), ((0, 0, 3), (1000001, 0, 3)),
            ((0, "1.000000000000001", 10), (4, "1.000000000000001", 10)),
        ):
            with self.subTest(a=a, b=b), self.assertRaises(ValueError):
                compile_batch(hull(a, b), unit="mm")

    def test_closed_grammar(self):
        body = b"translate([10, 0]) circle(r=5);"
        for source in (
            b"", EXAMPLE + EXAMPLE, b" " * 4096 + EXAMPLE, EXAMPLE + b";", EXAMPLE + b"\0",
            b"include <other.scad>\n" + EXAMPLE, b"// comment\n" + EXAMPLE, b"rotate(90)" + EXAMPLE,
            EXAMPLE.replace(body, b""), EXAMPLE.replace(body, body*2), EXAMPLE.replace(body, b"circle(r=5);"),
            EXAMPLE.replace(b"hull", b"union"), EXAMPLE.replace(b"circle", b"cir cle"),
            EXAMPLE.replace(b"[10, 0]", b"[10,0,0]"), EXAMPLE.replace(b"height=10", b"height=10,center=true"),
            EXAMPLE.replace(b"r=5", b"d=10"), EXAMPLE.replace(b"r=5", b"r=5,$fn=64"),
            *(EXAMPLE.replace(b"height=10", b"height=" + t) for t in
              (b"-2", b"0", b"0.000002", b"1000001", b"1e2", b"NaN", b"sin(5)", b"2+3", b"10mm",
               b"true", b"\xff", b"9"*400, b"1.00000000000000001", b"0."+b"0"*350+b"1")),
            *(EXAMPLE.replace(b"r=5", b"r="+t) for t in (b"x", b"10/2", b".5", b"5.", b"- 5", b"1 0")),
        ):
            with self.subTest(source=source), self.assertRaises(ValueError):
                compile_batch(source, unit="mm")

    def test_errors_leave_stdout_empty(self):
        for source, args in ((EXAMPLE, []), (EXAMPLE, ["--unit", "cm"]),
                             (hull((-10, 0, 5), (10, 0, 6)), ["--unit", "mm"])):
            with self.subTest(args=args):
                result = convert(source, *args)
                self.assertEqual((result.returncode, result.stdout), (2, b""))
                self.assertIn(b"error:", result.stderr)
