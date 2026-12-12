"""Portable failure controls and optional replay of the three frozen receipts."""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import math
import os
from pathlib import Path
import runpy
import tempfile
import unittest
from zipfile import ZipFile

SCRIPT = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/dev/compare-batch-metrics.py"))
STAGE = os.environ.get("SWCLI_BATCH_METRICS_ARCHIVE")
ARCHIVES = {
    "batch-contour-reference": ("next2/v03-batch-contour-reference-1789f7c7bf51-01-original.zip",
                                "a4bc35ff8642241362fa20740196e0d86148072d7378b8a7fe0180454d11c2a1"),
    "batch-polygon-reference": ("next/v03-batch-polygon-reference-5ec7db5f2b72-01-original.zip",
                                "6b9c67303bd7e0c7c0df6e74fbcee6ef3112fac9b69e25937231a0a8487da8a1"),
    "scad-rectangle-parameterized": ("next2/v03-scad-rectangle-parameterized-1789f7c7bf51-01-original.zip",
                                     "fdd5603fcd71b55c1c0da74766dbae670f02746a2bb6e98fb77bff74bc9c9670"),
}


class MetricTests(unittest.TestCase):
    def test_signed_deltas_and_each_independent_threshold(self):
        target = dict(volume_mm3=1500, surface_area_mm2=1000, centroid_mm=dict(x=-2.5, y=0, z=5))
        observed = dict(target, solid_body_count=1)
        delta = SCRIPT["delta"]
        self.assertTrue(delta(observed, target)["matches"])
        for key in ("volume_mm3", "surface_area_mm2"):
            changed = dict(observed, **{key: target[key] - .25})
            self.assertFalse(delta(changed, target)["matches"])
            self.assertEqual(delta(changed, target)["delta"][key], -.25)
        for axis in "xyz":
            changed = dict(observed, centroid_mm={**target["centroid_mm"], axis: 2})
            self.assertFalse(delta(changed, target)["matches"])
        for value in (True, None, math.nan, math.inf):
            with self.assertRaises((ValueError, TypeError)):
                delta(dict(observed, volume_mm3=value), target)
        for count in (0, 2, True, 1.0):
            with self.assertRaises(ValueError):
                delta(dict(observed, solid_body_count=count), target)

    def test_bool_is_distinct_from_one_even_in_nested_wire_parameters(self):
        self.assertFalse(SCRIPT["same"]([dict(x=True)], [dict(x=1)]))

    def test_missing_receipts_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stderr(io.StringIO()):
            self.assertEqual(SCRIPT["main"]([tmp]), 2)


@unittest.skipUnless(STAGE, "set SWCLI_BATCH_METRICS_ARCHIVE to replay private archives")
class ArchivedMetricsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "receipt"
        for label, (relative, digest) in ARCHIVES.items():
            path = Path(STAGE) / relative
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)
            with ZipFile(path) as archive:
                self.assertIsNone(archive.testzip())
                prefix = f"receipt/{label}/"
                archive.extractall(tmp.name, [n for n in archive.namelist() if n.startswith(prefix)])
        self.capsule = self.root / "batch-contour-reference"

    def run_compare(self, directory, expected):
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            self.assertEqual(SCRIPT["main"]([str(directory)]), expected, err.getvalue())
        if expected == 2:
            self.assertEqual(out.getvalue(), "")
            self.assertIn("Invalid evidence", err.getvalue())
            return
        return json.loads(out.getvalue())

    def test_originals(self):
        result = self.run_compare(self.capsule, 0)
        self.assertEqual(result["status"], "match")
        self.assertTrue(result["writer"]["matches"] and result["reopened"]["matches"])
        for label, plan, volume in (("batch-polygon-reference", "plan.json", 1500),
                                    ("scad-rectangle-parameterized", "scad-plan.json", 12000)):
            other = self.run_compare(self.root / label, 1)
            self.assertEqual(other["status"], "incomplete")
            self.assertEqual(other["plan"], plan)
            self.assertIsNone(other["writer"])
            self.assertTrue(other["reopened"]["matches"])
            self.assertAlmostEqual(other["reopened"]["measured"]["volume_mm3"], volume)

    def test_synthetic_writer_format_with_historical_three_step_readers(self):
        # Exercise the new gate's receipt format only in disposable copies.
        # No archived reader measurements are used to fill a missing writer.
        from test_batch_model_references import measure, model

        for label, polygon in (("batch-polygon-reference", True), ("scad-rectangle-parameterized", False)):
            directory = self.root / label
            report = SCRIPT["read"](directory / "report.json")
            batch = SCRIPT["read"](directory / "batch.json")
            saved = batch["receipts"][-1]["response"]["result"]
            state = dict(saved["document_after"], document_id=saved["document"]["document_id"],
                         active=True, current=True)
            volume, surface, x = (1500, 1000, -2.5) if polygon else (12000, 3800, 0)
            metrics = dict(solid_body_count=1, volume_mm3=volume, surface_area_mm2=surface,
                           centroid_mm=dict(x=x, y=0, z=5))
            row = dict(measure("synthetic-compatibility-only", state, metrics), session_id=report["session"])
            ids = set(report["business"]["sent"])
            ids.add(model.verify_measurement(row, state, report["session"], ids, polygon=polygon))
            model.verify_measurement(SCRIPT["read"](directory / "metrics.json"),
                                     SCRIPT["read"](directory / "reopen.json")["document"],
                                     report["session"], ids, polygon=polygon)
            command = SCRIPT["read"](directory / "metrics.intent.json")
            command[-2] = state["document_id"]
            for suffix, value in (("", row), (".intent", command), (".exit", 0)):
                (directory / ("writer-metrics" + suffix + ".json")).write_text(json.dumps(value), encoding="utf-8")
            self.assertEqual(self.run_compare(directory, 0)["status"], "match")

    def test_swaps_missing_and_bad_identities(self):
        for name, replacement in (
            ("metrics.json", (self.root / "batch-polygon-reference/metrics.json").read_bytes()),
            ("writer-metrics.json", (self.capsule / "metrics.json").read_bytes()),
            ("plan.json", (self.root / "scad-rectangle-parameterized/plan.json").read_bytes()),
            ("batch.SLDPRT", b"x" * 1024), ("writer-metrics.exit.json", b"false"),
            ("metrics.json", None), ("writer-metrics.json", None),
        ):
            path = self.capsule / name
            original = path.read_bytes()
            if replacement is None:
                path.unlink()
            else:
                path.write_bytes(replacement)
            self.run_compare(self.capsule, 1 if name == "writer-metrics.json" and replacement is None else 2)
            path.write_bytes(original)
        for name, keys, value in (
            ("report", ("business", "metrics", "volume_mm3"), 1.0),
            ("report", ("business", "reopened_feature_id"), "f-000000"),
            ("report", ("cad_exit",), 1),
            ("writer-metrics", ("metrics", "solid_body_count"), True),
            ("metrics", ("document", "update_stamp"), 0),
            ("writer-metrics", ("bodies", 0, "centroid_mm", "x"), 1.0),
            ("wire", ("records", 1, "request_sha256"), "0" * 64),
            ("plan", (1, "parameters", "depth_mm"), 20),
            ("batch", ("receipts", 2, "status"), "failed"),
        ):
            path = self.capsule / (name + ".json")
            original = path.read_bytes()
            data = node = json.loads(original)
            for key in keys[:-1]:
                node = node[key]
            node[keys[-1]] = value
            path.write_text(json.dumps(data), encoding="utf-8")
            self.run_compare(self.capsule, 2)
            path.write_bytes(original)

    def test_consistent_measurement_drift_is_reported(self):
        path = self.capsule / "writer-metrics.json"
        row = json.loads(path.read_bytes())
        for obj in (row["metrics"], row["bodies"][0]):
            obj["surface_area_mm2"] += 1
        path.write_text(json.dumps(row), encoding="utf-8")
        result = self.run_compare(self.capsule, 1)
        self.assertEqual(result["status"], "mismatch")
        self.assertEqual(result["writer"]["delta"]["surface_area_mm2"], 1)
