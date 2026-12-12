"""End-to-end and rejection controls for the offline rectangle sweep."""

import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

DEV = Path(__file__).resolve().parents[1] / "scripts/dev"
SCRIPT = DEV / "scad-rectangle-sweep.py"
SAMPLE = DEV / "scad-rectangle-40x30x10.scad"
SOURCE = SAMPLE.read_bytes()
compare = runpy.run_path(str(SCRIPT))["compare"]
ROW = b'{"name":"test","parameters":{"depth_mm":5}}'
ONE = b"[" + ROW + b"]"


def cli(*args, data):
    return subprocess.run([sys.executable, "-IB", str(SCRIPT), *map(str, args)],
                          input=data, capture_output=True, timeout=30)


class ScadRectangleSweepTests(unittest.TestCase):
    def test_documented_sweep_matches_standalone_estimator(self):
        doc = SCRIPT.with_suffix(".md").read_text(encoding="utf-8")
        data = doc.split("<<'JSON'\n", 1)[1].split("\nJSON", 1)[0].encode()
        result = cli("--unit", "mm", SAMPLE, data=data)
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        report = json.loads(result.stdout)
        self.assertIs(report["offline"], True)
        self.assertIs(report["executed"], False)
        self.assertIs(report["measured"], False)
        self.assertEqual([row["name"] for row in report["variants"]], ["减薄", "加宽", "小样"])
        for row in [report["baseline"], *report["variants"]]:
            proof = subprocess.run(
                [sys.executable, "-IB", str(DEV / "estimate-batch.py"), "-"],
                input=json.dumps(row["plan"]).encode(), capture_output=True, check=True, timeout=30,
            )
            estimate = json.loads(proof.stdout)
            self.assertEqual(row["batch_check"], estimate["batch_check"])
            self.assertEqual(row["estimate"], estimate["estimate"])
        thin, wide, small = report["variants"]
        self.assertEqual(thin["delta"], {
            "section_area_mm2": 0, "volume_mm3": -6000, "surface_area_mm2": -700,
            "centroid_mm": {"x": 0, "y": 0, "z": -2.5},
        })
        self.assertEqual(wide["parameters"], {"width_mm": 50, "height_mm": 30, "depth_mm": 10})
        self.assertEqual(wide["delta"]["volume_mm3"], 3000)
        self.assertEqual(small["delta"], {
            "section_area_mm2": -1114.25, "volume_mm3": -11785.625, "surface_area_mm2": -3532.25,
            "centroid_mm": {"x": 0, "y": 0, "z": -3.75},
        })

    def test_stdin_model_and_bom_variants_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "方案.json"
            raw = b"\xef\xbb\xbf" + ONE
            path.write_bytes(raw)
            result = cli("--unit", "mm", "-", path, data=SOURCE)
            self.assertEqual(json.loads(result.stdout), compare(SOURCE, ONE, unit="mm"))
            self.assertEqual(path.read_bytes(), raw)
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_offline_repeated_constant(self):
        with patch("swcli.sdk.client.Client.__init__", side_effect=AssertionError), \
                patch("socket.socket", side_effect=AssertionError), \
                patch("subprocess.Popen", side_effect=AssertionError):
            report = compare(b"w=4;linear_extrude(height=w) square([w,w],center=true);",
                             ONE.replace(b"depth_mm", b"w"), unit="mm")
        self.assertEqual(report["baseline"]["estimate"]["volume_mm3"], 64)
        self.assertEqual(report["variants"][0]["delta"], {
            "section_area_mm2": 9, "volume_mm3": 61, "surface_area_mm2": 54,
            "centroid_mm": {"x": 0, "y": 0, "z": 0.5},
        })

    def test_limits(self):
        def rows(count):
            return json.dumps([dict(name=str(i), parameters=dict(depth_mm=1000000))
                               for i in range(count)]).encode()
        source = SOURCE.ljust(4096)
        bounded = rows(64).ljust(65536)
        self.assertEqual(len(compare(source, bounded, unit="mm")["variants"]), 64)
        for model, data in [(source + b" ", ONE), (SOURCE, bounded + b" "), (SOURCE, rows(65))]:
            with self.assertRaises(ValueError):
                compare(model, data, unit="mm")

    def test_model_must_be_a_valid_named_baseline(self):
        for model in [b"linear_extrude(height=10) square([40,30],center=true);",
                      b"width_mm=2;" + SOURCE, b"include <file>;" + SOURCE,
                      SOURCE.replace(b"40", b"20*2"), SOURCE.replace(b"10", b"1000001")]:
            with self.subTest(model=model), self.assertRaisesRegex(ValueError, "baseline"):
                compare(model, ONE, unit="mm")

    def test_invalid_structure_and_duplicate_keys(self):
        for data in [b"[]", ROW, b"[null]", b"\xff", b"[", b'["row"]',
                     b"[" + ROW + b"," + ROW + b"]",
                     ONE.replace(b'"test"', b'"test","name":"again"'),
                     ONE.replace(b'"test"', b'"test","execute":true'),
                     ONE.replace(b'"test"', b'""'), ONE.replace(b'"test"', b'42'),
                     ONE.replace(b"test", b" test"), ONE.replace(b"test", b"a" * 65),
                     ONE.replace(b'"depth_mm":5', b""),
                     ONE.replace(b'"depth_mm":5', br'"depth_mm":5,"\u0064epth_mm":3'),
                     ONE.replace(b"depth_mm", b"Depth_mm")]:
            with self.subTest(data=data), self.assertRaises(ValueError):
                compare(SOURCE, data, unit="mm")

    def test_bad_numbers_rejected_before_rounding_or_execution(self):
        for token in [b"true", b"null", b"[]", b'"5"', b'"2*3"', b"NaN", b"Infinity", b"-1",
                      b"0", b"0.000002", b"1000001", b"1e1", b"5.000000000000000001"]:
            with self.subTest(token=token), self.assertRaisesRegex(ValueError, "variant 1.*depth_mm"):
                compare(SOURCE, ONE.replace(b":5", b":" + token), unit="mm")

    def test_no_partial_output_and_first_error_location(self):
        data = b"[" + ROW + b',{"name":"bad","parameters":{"typo":2}},null]'
        for args, message in [
            (("--unit", "mm", SAMPLE), b"variant 2 (bad): unknown parameter 'typo'"),
            (("--unit", "mm", "-", "-"), b"stdin"), ((SAMPLE,), b"--unit"),
        ]:
            result = cli(*args, data=data)
            self.assertEqual((result.returncode, result.stdout), (2, b""))
            self.assertIn(message, result.stderr)
