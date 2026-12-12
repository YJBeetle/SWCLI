import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/dev/check-drawing-layout.py"
DATA = Path(__file__).parent / "data"
layout = runpy.run_path(str(SCRIPT))["layout"]


def sample(key="refusal/view-reader"):
    report = json.loads((DATA / "drawing-view-48998737128.json").read_text("utf-8"))[key]["excerpt"]
    outlines = json.loads((DATA / "drawing-outlines-48998737128.json").read_text("utf-8"))[key]
    for event in report["events"]:
        for field in ("result", "snapshot", "frame"):
            for view in event.get(field, {}).get("views", []):
                view["outline"] = outlines[view["name"]]
    return report


def frame(worker):
    return next(e["snapshot"] for e in worker["events"] if e["event"] == "view-preflight")


class DrawingViewLayout(unittest.TestCase):
    def test_three_view_originals(self):
        for case in ("generate", "view-reader"):
            result = layout(sample("refusal/" + case))
            self.assertEqual((result["width_mm"], result["height_mm"]), (297, 210))
            self.assertNotIn("hypothetical", result)
            observed = result["observed"]
            self.assertFalse(observed["any_outside"])
            self.assertFalse(observed["any_overlap"])
            self.assertEqual(len(observed["pairs"]), 3)
            self.assertAlmostEqual(float(observed["minimum_pair_gap_mm"]), 37.6)
            self.assertAlmostEqual(float(observed["pairs"][2]["gap_mm"]), 60.6198193663)

    def test_single_translation_matches_reopen(self):
        after = layout(sample("single/view-reopen"))["observed"]
        for case in ("generate", "view-reader"):
            result = layout(sample("single/" + case), ("Drawing View1", 1, 0))
            self.assertIsNone(result["observed"]["minimum_pair_gap_mm"])
            self.assertEqual(result["observed"]["pairs"], [])
            expected = after["views"][0]["outline_mm"]
            for actual, measured in zip(result["hypothetical"]["views"][0]["outline_mm"], expected):
                self.assertAlmostEqual(float(actual), float(measured), places=9)

    def test_move_only_named_outline(self):
        worker = sample()
        original = json.dumps(worker)
        result = layout(worker, ("Drawing View3", -50, 0))
        self.assertEqual(json.dumps(worker), original)
        self.assertEqual(result["observed"]["views"][:2], result["hypothetical"]["views"][:2])
        self.assertEqual(result["hypothetical"]["minimum_pair_gap_mm"], 0)
        self.assertEqual(result["hypothetical"]["pairs"][1]["relation"], "overlapping")
        self.assertTrue(result["hypothetical"]["any_overlap"])
        self.assertFalse(result["observed"]["any_overlap"])

    def test_corner_distance_touch_containment_and_paper_boundary(self):
        worker = sample()
        a, b, c = frame(worker)["views"]
        a["outline"] = [0, 0, .010, .010]
        b["outline"] = [.013, .014, .020, .020]
        c["outline"] = [.001, .002, .005, .006]
        result = layout(worker, (b["name"], -3, -4))
        self.assertFalse(result["observed"]["any_outside"])
        self.assertEqual(result["observed"]["pairs"][0]["gap_mm"], 5)
        self.assertEqual(result["observed"]["pairs"][1]["relation"], "overlapping")
        self.assertEqual(result["hypothetical"]["pairs"][0]["relation"], "touching")
        self.assertEqual(result["hypothetical"]["pairs"][0]["gap_mm"], 0)
        for dx, dy, edges in ((-1, -1, ["left", "bottom"]), (288, 201, ["right", "top"])):
            moved = layout(worker, (a["name"], dx, dy))["hypothetical"]
            self.assertTrue(moved["any_outside"])
            self.assertEqual(moved["views"][0]["outside_edges"], edges)
            for edge in edges:
                self.assertEqual(moved["views"][0]["edge_clearance_mm"][edge], -1)

    def test_reject_invalid_layout(self):
        for change in (
            lambda f: f["sheet"].update(unit="mm"),
            lambda f: f["sheet"].update(properties=[]),
            lambda f: f["sheet"]["properties"].__setitem__(5, 0),
            lambda f: f["sheet"]["properties"].__setitem__(6, float("inf")),
            lambda f: f["views"][0].update(outline=[0, 0, 0, 1]),
            lambda f: f["views"][0].update(outline=[1, 0, 0, 1]),
            lambda f: f["views"][0].update(outline=[0, 0, 1]),
            lambda f: f["views"][0].update(outline=[0, False, 1, 2]),
            lambda f: f["views"][0].update(outline=[0, 0, 1, float("nan")]),
            lambda f: f["views"][1].update(name="Drawing View1"),
            lambda f: f["views"][2].update(coordinate_system="model"),
        ):
            worker = sample()
            change(frame(worker))
            with self.assertRaises(ValueError):
                layout(worker)
        for move in (("right", 1, 0), ("Drawing View3", True, 0), ("Drawing View1", float("inf"), 0)):
            with self.assertRaises(ValueError):
                layout(sample(), move)

    def test_cli_offline(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "worker.json"
            path.write_text(json.dumps(sample()), "utf-8")
            cmd = [sys.executable, "-I", str(SCRIPT), str(path)]
            shift = ["--translate", "Drawing View1", "1", "2"]
            result = subprocess.run(cmd + shift, capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(result.stdout)["hypothetical"]["translation_mm"], [1, 2])
            for args in (shift + shift, shift[:-1] + ["nan"]):
                result = subprocess.run(cmd + args, capture_output=True, text=True)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
            worker = sample()
            frame(worker)["views"][0].pop("outline")
            path.write_text(json.dumps(worker), "utf-8")
            result = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")
