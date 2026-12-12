"""Exercise the offline estimate with real converter output and batch checking."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from swcli.cli import main as cli
from swcli.sdk.batch_check import MAX_BATCH_BYTES
from test_batch_check import MODEL, PROPERTIES


DEV = Path(__file__).resolve().parents[1] / "scripts/dev"
SCRIPT = DEV / "estimate-batch.py"
estimate_main = runpy.run_path(str(SCRIPT))["main"]


class EstimateBatchTests(unittest.TestCase):
    def command(self, plan):
        data = plan if isinstance(plan, bytes) else json.dumps(plan).encode()
        with patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(data))), \
                redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err, \
                patch("swcli.sdk.client.Client.__init__", side_effect=AssertionError), \
                patch("swcli.cli.translate_parameter_paths", side_effect=AssertionError), \
                patch("socket.socket", side_effect=AssertionError):
            status = estimate_main(["-"])
        return status, out.getvalue(), err.getvalue()

    def test_scad_stdout_and_actual_cli_summary(self):
        data = subprocess.run(
            [sys.executable, "-I", str(DEV / "scad-rectangle-batch.py"), "--unit", "mm"],
            input=b"linear_extrude(height=2.5) square([12.25,7],center=true);",
            capture_output=True, check=True,
        ).stdout
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "batch.json"
            path.write_bytes(data)
            with redirect_stdout(io.StringIO()) as checked:
                self.assertEqual(cli(["batch-check", str(path), "--json"]), 0)
            result = subprocess.run([sys.executable, "-I", str(SCRIPT), str(path)],
                                    capture_output=True, check=True)
            self.assertEqual(path.read_bytes(), data)
        report = json.loads(result.stdout)
        self.assertEqual(report["batch_check"], json.loads(checked.getvalue()))
        self.assertEqual(report["action"], "batch.estimate")
        self.assertIs(report["offline"], True)
        self.assertIs(report["executed"], False)
        self.assertIs(report["measured"], False)
        self.assertEqual(report["estimate"], {
            "section_area_mm2": 85.75, "volume_mm3": 214.375, "surface_area_mm2": 267.75,
            "centroid_mm": {"x": 0, "y": 0, "z": 1.25},
        })
        self.assertEqual(json.loads(self.command(data)[1]), report)

    def test_optional_inspect_and_save_are_checked_but_not_executed(self):
        inspect = dict(operation="feature.inspect", parameters={
            "feature_id": {"$ref": {"step": 2, "field": "feature.feature_id"}}})
        for tail in ([], [inspect], MODEL[2:], [inspect, *MODEL[2:]]):
            code, out, err = self.command(MODEL[:2] + tail)
            self.assertEqual((code, err), (0, ""))
            report = json.loads(out)
            self.assertEqual(report["batch_check"]["step_count"], 2 + len(tail))
            self.assertEqual(report["estimate"]["volume_mm3"], 12000)
            self.assertFalse(report["measured"])

    def test_rejects_invalid_plan_and_valid_non_geometry_without_partial_results(self):
        raw = json.dumps(MODEL).encode()
        for data in (PROPERTIES, MODEL[:1], MODEL + MODEL[2:], b'{}', b'\xff',
                     b" " * MAX_BATCH_BYTES + raw,
                     raw.replace(b'"step": 1', b'"step": 2'),
                     raw.replace(b'"depth_mm": 10', b'"depth_mm": 9, "depth_mm": 10'),
                     *(raw.replace(b'40', value) for value in (b'1e999', b'NaN', b'1000001', b'1e-7'))):
            code, out, err = self.command(data)
            self.assertEqual((code, out), (2, ""))
            self.assertIn("Cannot estimate batch", err)

    def test_concave_polygon_preserves_winding_independent_centroid(self):
        from test_polygon_metrics import ELL, vertices
        for loop in (ELL, ELL[::-1]):
            sketch = dict(operation="sketch.polygon", parameters={
                "plane": "front", "vertices_mm": vertices(loop)})
            for steps in (MODEL[1:2], MODEL[1:]):
                code, out, err = self.command([sketch, *steps])
                self.assertEqual((code, err), (0, ""))
                result = json.loads(out)
                self.assertEqual(result["estimate"], {
                    "section_area_mm2": 150, "volume_mm3": 1500, "surface_area_mm2": 1000,
                    "centroid_mm": {"x": -2.5, "y": 0, "z": 5},
                })
                self.assertFalse(result["executed"])

    def test_translated_capsule_matches_nominal_semicircles(self):
        from math import pi
        source = (DEV.parents[1] / "docs/design/batch-contour.md").read_text(encoding="utf-8")
        steps = json.loads(source.split("```json")[1].split("```")[0])
        profile = steps[0]["parameters"]
        for segment in [profile, *profile["segments"]]:
            for key in ("start_mm", "end_mm", "center_mm"):
                if key in segment:
                    segment[key]["x"] += 8
                    segment[key]["y"] -= 3
        code, out, err = self.command(steps)
        self.assertEqual((code, err), (0, ""))
        metrics = json.loads(out)["estimate"]
        self.assertEqual(metrics["centroid_mm"], {"x": 8, "y": -3, "z": 5})
        area = 200 + 25 * pi
        self.assertAlmostEqual(metrics["volume_mm3"], area * 10)
        self.assertAlmostEqual(metrics["surface_area_mm2"], 2 * area + 10 * (40 + 10 * pi))
        profile["segments"][1]["direction"] = "cw"
        self.assertEqual(self.command(steps)[:2], (2, ""))
