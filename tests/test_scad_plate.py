"""Check nominal geometry and the dev converter's JSON boundary without a CAD session."""
import json
from pathlib import Path
import runpy
import subprocess
import sys
import unittest

from swcli.operation_schemas import validate_operation_request
from swcli.two_hole_plate import OPERATION


DEV = Path(__file__).resolve().parents[1] / "scripts/dev"
SCRIPT = DEV / "scad-plate.py"
SAMPLE = SCRIPT.with_suffix(".scad").read_bytes()
compile_plate = runpy.run_path(str(SCRIPT))["compile_plate"]


class ScadPlateTests(unittest.TestCase):
    def test_example_is_one_public_plate_parameters_object(self):
        result = subprocess.run([sys.executable, "-I", str(SCRIPT), "--unit", "mm"], input=SAMPLE,
                                capture_output=True, check=True)
        self.assertFalse(result.stderr)
        params = json.loads(result.stdout)
        self.assertEqual(params, dict(
            plane="front", depth_mm=1, lower_left_mm=dict(x=-20, y=-10), upper_right_mm=dict(x=20, y=10),
            holes=[dict(center_mm=dict(x=x, y=0), radius_mm=3) for x in (12, -12)]))
        validate_operation_request(OPERATION, params, document_id="d-000000",
                                   lease_id="l-000000000000", expected_update_stamp=0)

    def test_asymmetric_max_depth_and_canonical_order(self):
        source = b"""difference(){
          translate([0,0,25]) cube([57.5,32,50],center=true);
          translate([-9,-5,25]) cylinder(h=50,r=2.5,center=true);
          translate([15,6,0]) cylinder(h=50,r=4.5,center=false);
        }"""
        params = compile_plate(source, unit="mm")
        self.assertEqual(params["depth_mm"], 50)
        self.assertEqual(params["lower_left_mm"], dict(x=-28.75, y=-16))
        self.assertEqual(params["upper_right_mm"], dict(x=28.75, y=16))
        self.assertEqual(params["holes"], [dict(center_mm=dict(x=15, y=6), radius_mm=4.5),
                                            dict(center_mm=dict(x=-9, y=-5), radius_mm=2.5)])
        tied = source.replace(b"[15,6,0]", b"[-9,6,0]")
        holes = compile_plate(tied, unit="mm")["holes"]
        self.assertEqual([hole["center_mm"]["y"] for hole in holes], [6, -5])

    def test_reject_ambiguous_coordinates_blind_holes_and_invalid_geometry(self):
        for old, new in [
            (b"[0, 0, 0.5]", b"[0,1,0.5]"), (b"[0, 0, 0.5]", b"[0,0,0]"),
            (b"0.5", b"0.50000000000000001"), (b"center=true", b"center=false"),
            (b"-1]", b"0.1]"), (b"h=3", b"h=1.99"), (b"h=3", b"h=-1"),
            (b"center=false", b"center=true"), (b"r=3", b"r=0.9"),
            (b"40", b"-40"), (b"40", b"201"), (b"40", b"31.99999999999"),
            (b"-12,", b"5.001,"), (b"-12,", b"12,"), (b"12,", b"16.01,"),
        ]:
            with self.subTest(new=new), self.assertRaises(ValueError):
                compile_plate(SAMPLE.replace(old, new, 1), unit="mm")
        with self.assertRaises(ValueError):
            compile_plate(SAMPLE.replace(b"0.5", b"0.25").replace(b"20, 1", b"20, 0.5"), unit="mm")

    def test_reject_order_change_after_canonical_sort_and_meter_conversion(self):
        source = SAMPLE.replace(b"[12, 0,", b"[0.031, 5,").replace(b"[-12, 0,", b"[0.031000000000000003, -5,")
        with self.assertRaisesRegex(ValueError, "order changes"):
            compile_plate(source, unit="mm")

    def test_reject_unsupported_language(self):
        hole = SAMPLE.splitlines(keepends=True)[-2]
        for source in [b"", SAMPLE.replace(hole, b""), SAMPLE.replace(hole, hole * 2),
                       b"// comment\n" + SAMPLE, SAMPLE + b"echo(1);", b"include <a>\n" + SAMPLE,
                       SAMPLE + b"\xff", SAMPLE + b"\0", b" " * 4096 + SAMPLE,
                       SAMPLE.replace(b"r=3", b"r=3,$fn=80"), SAMPLE.replace(b"cube", b"cu be"),
                       SAMPLE.replace(b"translate([0, 0, 0.5])", b""),
                       SAMPLE.replace(b", center=false", b"")]:
            with self.subTest(source=source[:32]), self.assertRaises(ValueError):
                compile_plate(source, unit="mm")
        for literal in (b"4 0", b"4e1", b"NaN", b"40mm", b"w", b"2*20", b"40.", b"9" * 400):
            with self.subTest(literal=literal), self.assertRaises(ValueError):
                compile_plate(SAMPLE.replace(b"40", literal), unit="mm")

    def test_no_partial_output(self):
        for args, source in [([], SAMPLE), (["--unit", "cm"], SAMPLE), (["--un", "mm"], SAMPLE),
                             (["--unit", "mm"], SAMPLE + b"!")]:
            result = subprocess.run([sys.executable, "-I", str(SCRIPT), *args], input=source,
                                    capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(result.stdout)
            self.assertTrue(result.stderr)


if __name__ == "__main__":
    unittest.main()
