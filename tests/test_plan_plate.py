"""Offline plate plans checked against public parsing and archived measurements."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
import math
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch

from swcli import cli
from swcli.two_hole_plate import parameters
from test_plate_depths import trial


SCRIPT = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/dev/plan-plate.py"))

# Reopened body 0 from plate-{route}-reader-metrics.json, see docs/design/plan-plate.md.
# Frozen native values, independent of the estimator and gate formulae.
READBACK = {
    "cli": (1, 743.4513322353839, 1644.6017763138452, (0., -1.8155644436565704e-33, 0.5)),
    "sdk": (50, 87837.3897339935, 14662.610446872597,
            (-0.4426043306376628, -0.1613941044042385, 24.999999999999996)),
    "mcp": (1, 1371.1947012028186, 2958.9380701702535,
            (6.092824028724018e-16, -0.4353157167676151, 0.5)),
}


class PlatePlanTests(unittest.TestCase):
    def command(self, data, *options):
        if not isinstance(data, bytes):
            data = json.dumps(data).encode()
        with patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(data))), \
                patch("socket.socket", side_effect=AssertionError), \
                patch("swcli.cli.call_daemon", side_effect=AssertionError), \
                redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            code = SCRIPT["main"]([*options, "-"])
        return code, out.getvalue(), err.getvalue()

    def test_symmetric_dimensions_reuse_public_contract(self):
        values = dict(width_mm=40, height_mm=20, pitch_mm=24, diameter_mm=6, depth_mm=1)
        code, text, error = self.command(values, "--symmetric")
        self.assertEqual((code, error), (0, ""))
        expected = trial.cases()["cli"]
        self.assertEqual(json.loads(text)["parameters"], expected)
        self.assertEqual(json.loads(text)["estimate"], json.loads(self.command(expected)[1])["estimate"])
        for changes in (dict(width_mm=True), dict(depth_mm=0), dict(diameter_mm=1),
                        dict(pitch_mm=6.99), dict(pitch_mm=32.01), dict(pitch_mm=-24),
                        dict(height_mm=201), dict(plane="front")):
            with self.subTest(changes=changes):
                self.assertNotEqual(self.command(dict(values, **changes), "--symmetric")[0], 0)
        self.assertEqual(self.command(dict(values, pitch_mm=7, depth_mm=12.375), "--symmetric")[0], 0)

    def test_public_argv_and_reopened_native_measurements(self):
        parser = cli.build_parser()
        for route, params in trial.cases().items():
            with self.subTest(route=route):
                code, text, error = self.command(params)
                self.assertEqual((code, error), (0, ""))
                plan = json.loads(text)
                self.assertIs(plan["offline"], True)
                self.assertIs(plan["executed"], False)
                self.assertIs(plan["measured"], False)
                self.assertEqual(plan["parameters"], params)
                args = parser.parse_args([*plan["cli_args"], "--document", "d-ab12cd",
                                          "--lease", "l-ab12cd34ef56", "--if-update-stamp", "75"])
                operation, values, _, *context = cli._typed_operation(args)
                self.assertEqual((operation, values), ("feature.two-hole-plate", params))
                self.assertEqual(operation, plan["operation"])
                self.assertEqual(context, ["d-ab12cd", 75, "l-ab12cd34ef56"])
                depth, volume, surface, centroid = READBACK[route]
                self.assertEqual(params["depth_mm"], depth)
                estimate = plan["estimate"]
                self.assertAlmostEqual(estimate["volume_mm3"], volume, delta=1e-6)
                self.assertAlmostEqual(estimate["surface_area_mm2"], surface, delta=1e-6)
                for axis, value in zip("xyz", centroid):
                    self.assertAlmostEqual(estimate["centroid_mm"][axis], value, delta=1e-6)

    def test_fractional_depth_and_clearances_in_input_order(self):
        params = dict(trial.cases()["sdk"], depth_mm=12.375)
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()) as out:
            path = Path(tmp) / "plate.json"
            path.write_text(json.dumps(params), encoding="utf-8-sig")
            self.assertEqual(SCRIPT["main"]([str(path)]), 0)
        result = json.loads(out.getvalue())["estimate"]
        self.assertEqual(result["centroid_mm"]["z"], 6.1875)
        self.assertAlmostEqual(result["hole_center_distance_mm"], math.hypot(24, 11))
        self.assertAlmostEqual(result["hole_wall_gap_mm"], math.hypot(24, 11) - 7)
        self.assertEqual(result["hole_edge_clearances_mm"], [
            dict(left=39.25, right=9.25, bottom=17.5, top=5.5),
            dict(left=17.25, right=35.25, bottom=8.5, top=18.5),
        ])

    def test_rejects_rounded_bounds_and_underflow_before_emitting_arguments(self):
        edge = trial.cases()["cli"]
        edge["holes"][0]["center_mm"]["x"] = 16
        self.assertEqual(self.command(edge)[0], 0)
        for params, field, token in (
            (edge, '"x": 16', "16.0000000000000001"),
            (parameters(), '"y": -5', "-5.00000000000000001"),
            (parameters(), '"depth_mm": 10', "50.000000000000001"),
            (edge, '"y": 0', "1e-5000"),
            (edge, '"y": 0', "-5e-324"),  # nonzero float in mm, zero in metres
            (edge, '"y": 0', "1e-999999999999999999999"),
        ):
            with self.subTest(token=token):
                raw = json.dumps(params)
                self.assertIn(field, raw)
                raw = raw.replace(field, field.split(":")[0] + ": " + token, 1)
                code, text, error = self.command(raw.encode())
                self.assertEqual((code, text), (2, ""))
                self.assertIn("Cannot plan plate", error)

    def test_rejects_reversed_native_order_without_printing_a_plan(self):
        params = trial.cases()["cli"]
        params["holes"][0]["center_mm"] = dict(x=0.031000000000000003, y=-5)
        params["holes"][1]["center_mm"] = dict(x=0.031, y=5)
        code, text, error = self.command(params)
        self.assertEqual((code, text), (2, ""))
        self.assertIn("order changes", error)

    def test_exact_decimal_values_at_depth_limits(self):
        for token, expected in (("1.0000", 1), ("5.0e1", 50)):
            raw = json.dumps(parameters()).replace('"depth_mm": 10', '"depth_mm": ' + token)
            code, text, error = self.command(raw.encode())
            self.assertEqual((code, error), (0, ""))
            self.assertEqual(json.loads(text)["parameters"]["depth_mm"], expected)

    def test_strict_input_and_geometry_fail_closed(self):
        params = parameters()
        raw = json.dumps(params).encode()
        for invalid in (
            [], b"\xff", b" " * SCRIPT["MAX_BYTES"] + raw,
            raw.replace(b'"x": 4', b'"x": 3, "x": 4'),
            raw.replace(b'"x": 4', b'"x": 1e999'),
            dict(params, holes=params["holes"][::-1]), dict(params, lease_id="l-ab12cd34ef56"),
            dict(params, plane="top"), dict(params, lower_left_mm={"x": -9, "y": -5}),
            *[dict(params, depth_mm=d) for d in (True, 0.99, 50.01, math.nan)],
            *[dict(params, holes=[dict(params["holes"][0], center_mm=dict(x=x, y=0)),
                                  params["holes"][1]]) for x in (0, 8.001)],
        ):
            code, text, error = self.command(invalid)
            self.assertEqual((code, text), (2, ""))
            self.assertIn("Cannot plan plate", error)
