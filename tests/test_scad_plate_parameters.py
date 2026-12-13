"""Offline equivalence, substitution boundaries and geometric rejection."""

import json
from pathlib import Path
import runpy
import subprocess
import sys
import unittest
from unittest.mock import patch

DEV = Path(__file__).resolve().parents[1] / "scripts/dev"
SCRIPT = DEV / "scad-plate-parameters.py"
SOURCE = SCRIPT.with_suffix(".scad").read_bytes()
LITERAL = (DEV / "scad-plate.scad").read_bytes()
compile_plate = runpy.run_path(str(SCRIPT))["compile_plate"]


def run(script, data, *args):
    return subprocess.run([sys.executable, "-IB", str(script), *args], input=data,
                          capture_output=True, timeout=30)


class ScadPlateParameterTests(unittest.TestCase):
    def checked(self, *args):
        result = run(*args)
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        return result.stdout

    def test_original_converter_and_plan_bytes(self):
        params = self.checked(SCRIPT, SOURCE, "--unit", "mm")
        original = self.checked(DEV / "scad-plate.py", LITERAL, "--unit", "mm")
        self.assertEqual(params, original)
        plan = self.checked(DEV / "plan-plate.py", params, "-")
        self.assertEqual(plan, self.checked(DEV / "plan-plate.py", original, "-"))
        report = json.loads(plan)
        self.assertTrue(report["offline"])
        self.assertFalse(report["measured"] or report["executed"])
        self.assertEqual(report["operation"], "feature.two-hole-plate")
        self.assertEqual(report["estimate"]["hole_center_distance_mm"], 24)
        self.assertEqual(report["estimate"]["hole_wall_gap_mm"], 18)

    def test_named_overrides_and_signed_references(self):
        params = self.checked(SCRIPT, SOURCE, "--unit", "mm", "-Dwidth_mm=50",
                              "-D", "offset_mm=15", "-D", "radius_mm=2.5",
                              "--define", "depth_mm=10", "-Dmid_z_mm=5", "-Dcut_mm=12")
        report = json.loads(self.checked(DEV / "plan-plate.py", params, "-"))
        self.assertEqual(report["parameters"], dict(
            plane="front", depth_mm=10, lower_left_mm=dict(x=-25, y=-10),
            upper_right_mm=dict(x=25, y=10),
            holes=[dict(center_mm=dict(x=x, y=0), radius_mm=2.5) for x in (15, -15)]))
        self.assertEqual(report["estimate"]["centroid_mm"], {"x": 0, "y": 0, "z": 5})
        self.assertEqual(report["estimate"]["hole_wall_gap_mm"], 25)

    def test_literal_mix_and_names_with_shared_prefix(self):
        model = b"""x=8; xx=0.000001; z=25; D=50;
        difference() {
          translate([0,0,z]) cube([40,20,D],center=true);
          translate([-x,-xx,z]) cylinder(h=D,r=2,center=true);
          translate([x,xx,0]) cylinder(h=D,r=3,center=false);
        }"""
        with patch("subprocess.Popen", side_effect=AssertionError), \
                patch("socket.socket", side_effect=AssertionError), \
                patch("swcli.sdk.client.Client.__init__", side_effect=AssertionError):
            params = compile_plate(model, unit="mm", overrides=["x=10"])
        self.assertEqual(params["holes"], [dict(center_mm=dict(x=10, y=1e-6), radius_mm=3),
                                           dict(center_mm=dict(x=-10, y=-1e-6), radius_mm=2)])

    def test_no_expression_or_token_splicing(self):
        for raw in [LITERAL, b"unused=1;" + SOURCE, b"width_mm=2;" + SOURCE,
                    b"include <file>;" + SOURCE, SOURCE + b"echo(1);",
                    SOURCE.replace(b"width_mm", b"cylinder"), SOURCE.replace(b"width_mm", b"let"),
                    SOURCE.replace(b"width_mm", b"x" * 33), SOURCE.replace(b"40;", b"4e1;"),
                    SOURCE.replace(b"40;", b"40.0000000000000001;"),
                    SOURCE.replace(b"mid_z_mm = 0.5;", b"mid_z_mm = depth_mm/2;"),
                    SOURCE.replace(b"-offset_mm", b"--offset_mm"),
                    SOURCE.replace(b"-offset_mm", b"- offset_mm"),
                    SOURCE.replace(b"r=radius_mm", b"r=R"),
                    SOURCE.replace(b"r=radius_mm", b"r=1radius_mm"),
                    SOURCE.replace(b"r=radius_mm", b"r=radius_mm.5"),
                    SOURCE.replace(b"center=false", b"center=width_mm"),
                    SOURCE.replace(b"center=false", b"center=false,$fn=32"),
                    SOURCE.replace(b"cube", b"cu be"), SOURCE + b"\x00"]:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                compile_plate(raw, unit="mm")

    def test_strict_overrides_and_geometry(self):
        for values in [["width=32"], ["width_mm=40", "width_mm=40"],
                       ["radius_mm=-1"], ["height_mm=0"], ["radius_mm=NaN"],
                       ["offset_mm=1e1"], ["width_mm=2*20"], ["width_mm=40;"],
                       ["width_mm=40.0000000000000001"], ["depth_mm=2"],
                       ["depth_mm=3", "mid_z_mm=1.5"], ["cut_mm=1.99"],
                       ["width_mm=31.99999999999"], ["offset_mm=3.4999999999999996"],
                       ["offset_mm=3"], ["radius_mm=0.999"], ["width_mm=201"]]:
            with self.subTest(values=values), self.assertRaises(ValueError):
                compile_plate(SOURCE, unit="mm", overrides=values)
        for value in ["width_mm=32", "offset_mm=3.5"]:
            self.assertEqual(compile_plate(SOURCE, unit="mm", overrides=[value])["depth_mm"], 1)

    def test_override_cannot_mask_an_invalid_default(self):
        for replacement in [b"0", b"0.999", b"3.0000000000000001", b"12"]:
            raw = SOURCE.replace(b"radius_mm = 3;", b"radius_mm = " + replacement + b";")
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                compile_plate(raw, unit="mm", overrides=["radius_mm=3"])

    def test_byte_limit_and_error_channel(self):
        compile_plate(SOURCE.ljust(4096), unit="mm")
        for raw, args in [(SOURCE.ljust(4097), ["--unit", "mm"]), (SOURCE, []),
                          (SOURCE, ["--unit", "cm"]), (SOURCE, ["--unit", "mm", "-D", "R=2"])]:
            result = run(SCRIPT, raw, *args)
            self.assertEqual((result.returncode, result.stdout), (2, b""))
            self.assertTrue(result.stderr)
