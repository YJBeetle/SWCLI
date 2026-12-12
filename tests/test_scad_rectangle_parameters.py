"""Private SCAD parameter grammar and offline end-to-end checks."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest

from swcli.cli import main as cli


DEV = Path(__file__).resolve().parents[1] / "scripts/dev"
CONVERTER = DEV / "scad-rectangle-batch.py"
EXAMPLE = (DEV / "scad-rectangle-40x30x10.scad").read_bytes()
LITERAL = b"linear_extrude(height=10) square([40,30],center=true);\n"
compile_batch = runpy.run_path(str(CONVERTER))["compile_batch"]


def convert(source, *args):
    return subprocess.run([sys.executable, "-I", "-S", str(CONVERTER), "--unit", "mm", *args],
                          input=source, capture_output=True, timeout=15)


class ScadParameterTests(unittest.TestCase):
    def test_offline_pipeline(self):
        literal = convert(LITERAL)
        literal.check_returncode()
        for options, dimensions in [
            ([], (40, 30, 10)),
            (["-D", "depth_mm=2.5", "--define", "width_mm=12.25", "-Dheight_mm=7"], (12.25, 7, 2.5)),
        ]:
            with self.subTest(options=options), tempfile.TemporaryDirectory() as tmp:
                result = convert(EXAMPLE, *options)
                result.check_returncode()
                self.assertEqual(result.stderr, b"")
                if not options:
                    self.assertEqual(result.stdout, literal.stdout)
                w, h, d = dimensions
                rectangle, boss = json.loads(result.stdout)
                self.assertEqual(rectangle["parameters"], dict(plane="front", width_mm=w, height_mm=h))
                self.assertEqual(boss["parameters"]["depth_mm"], d)
                path = Path(tmp) / "plan.json"
                path.write_bytes(result.stdout)
                with redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(cli(["batch-check", str(path), "--json"]), 0)
                checked = json.loads(out.getvalue())
                self.assertTrue(checked["ok"] and checked["offline"])
                self.assertFalse(checked["executed"])
                self.assertEqual(checked["steps"][1]["bindings"], [
                    {"field": "sketch.sketch_id", "parameter": "sketch_id", "step": 1},
                ])
                estimate = subprocess.run([sys.executable, "-I", str(DEV / "estimate-batch.py"), str(path)],
                                          capture_output=True, check=True, timeout=30)
                report = json.loads(estimate.stdout)
                self.assertEqual(report["batch_check"], checked)
                self.assertFalse(report["executed"] or report["measured"])
                self.assertEqual(report["estimate"], dict(section_area_mm2=w*h, volume_mm3=w*h*d,
                    surface_area_mm2=2*(w*h+w*d+h*d), centroid_mm=dict(x=0, y=0, z=d/2)))
                self.assertEqual(path.read_bytes(), result.stdout)

    def test_reused_constant_and_literal(self):
        source = b"W_1=2.5;\nlinear_extrude(height=10) square([W_1, W_1], center=true);"
        out = compile_batch(source, unit="mm", overrides=["W_1 = 4.5"])
        self.assertEqual(out[0]["parameters"], dict(plane="front", width_mm=4.5, height_mm=4.5))
        self.assertEqual(out[1]["parameters"]["depth_mm"], 10)

    def test_invalid_declarations_and_references(self):
        body = LITERAL.replace(b"40", b"W")
        for source in [
            body, b"w=4;" + body, b"W=3;W=4;" + body, b"W=4;" + LITERAL,
            b"W=4;" + body + b"W=6;", b"W=2;X=4;Y=6;Z=8;" + body,
            b"W=2;X=W;" + body.replace(b"30", b"X"),
            b"W=4;" + body.replace(b"W", b"W+1"), b"W=4;" + body.replace(b"W", b"(W)"),
            b"W=4;" + body.replace(b"W", b"W[0]"), b"W=4;" + body.replace(b"W", b"abs(W)"),
            b"W=4;" + body.replace(b"true", b"W"), b"W=4;" + body + b";",
        ]:
            with self.subTest(source=source), self.assertRaises(ValueError):
                compile_batch(source, unit="mm")
        for name in (b"true", b"undef", b"for", b"include", b"1bad", b"bad-name", b"x"*33, b"\xff"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                compile_batch(name + b"=4;" + body.replace(b"W", name), unit="mm")

    def test_bad_defaults_cannot_be_masked_and_overrides_are_literals_only(self):
        for token in ("0", "-1", "true", "nan", "1e6", "1 mm", "4cm", "5+6", "W", "abs(2)", "2;echo(1)",
                      "9007199254740993", "9"*400, "0."+"0"*330+"1"):
            with self.subTest(token=token):
                with self.assertRaises(ValueError):
                    compile_batch(EXAMPLE.replace(b"40", token.encode()), unit="mm", overrides=["width_mm=40"])
                with self.assertRaises(ValueError):
                    compile_batch(EXAMPLE, unit="mm", overrides=["width_mm=" + token])

    def test_cli_rejects_invalid_overrides_without_output(self):
        for args in (["-D", "width_mm=30", "--define", "width_mm=40"], ["-D", "Width_mm=5"],
                     ["-D", "unknown=1"], ["-D", "height_mm=depth_mm"], ["-D", "depth_mm=2+2"],
                     ["--define", "depth_mm=8;"], ["-D", "depth_mm=1", "-D", "width_mm=0"]):
            with self.subTest(args=args):
                result = convert(EXAMPLE, *args)
                self.assertEqual((result.returncode, result.stdout), (2, b""))
                self.assertIn(b"error:", result.stderr)
