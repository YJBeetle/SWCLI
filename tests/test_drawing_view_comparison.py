import copy
import json
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/dev/compare-drawing-views.py"
compare = runpy.run_path(str(SCRIPT))["compare"]
SAMPLES = json.loads((ROOT / "tests/data/drawing-view-48998737128.json").read_text("utf-8"))


def sample(case="view-reader", group="single"):
    return copy.deepcopy(SAMPLES[f"{group}/{case}"]["excerpt"])


def snapshot(report):
    return next(e["snapshot"] for e in report["events"] if e["event"] == "view-preflight")


class DrawingViewComparison(unittest.TestCase):
    def test_generator_to_reader(self):
        for group, count in (("single", 1), ("refusal", 3)):
            reader = sample(group=group)
            snapshot(reader)["views"].reverse()
            result = compare(sample("generate", group), reader)
            self.assertEqual(len(result["views"]), count)
            for view in result["views"]:
                self.assertEqual(view["delta_mm"], [0, 0])
                self.assertEqual(view["changes"], {})
                self.assertIn("base", view["unobserved"])
                self.assertIn("alignment", view["unobserved"])

    def test_moved_and_reopened(self):
        moved = sample("view-reopen")
        result = compare(sample(), moved)
        self.assertEqual(result["views"], [{"name": "Drawing View1", "role": "right",
                                            "delta_mm": [1, 0], "changes": {}, "unobserved": []}])
        self.assertEqual(result["after_sha256"], moved["moved_sha256"])
        self.assertEqual(compare(moved, sample())["views"][0]["delta_mm"], [-1, 0])

    def test_changed_constraints_and_source(self):
        before = sample(group="refusal")
        after = copy.deepcopy(before)
        front, top, right = snapshot(after)["views"]
        front["dependent_count"] = 1
        top.update(base=None, native_type=7, use_parent_scale=False, alignment=0,
                   position_locked=True, position=[0.066825, 0.167],
                   path=r"D:\Other\plate.SLDPRT", configuration="B", scale=[3, 1], scale_decimal=3)
        result = compare(before, after)["views"]
        self.assertEqual(result[0]["changes"], {"dependent_count": {"before": 2, "after": 1}})
        self.assertEqual(result[1]["delta_mm"][1], -1)
        self.assertEqual(set(result[1]["changes"]), {"base", "native_type", "use_parent_scale",
                         "alignment", "position_locked", "path", "configuration", "scale", "scale_decimal"})
        self.assertEqual(result[1]["changes"]["base"], {"before": front["name"], "after": None})
        self.assertEqual(result[2]["changes"], {})

    def test_reject_cross_drawing_or_sheet(self):
        with self.assertRaisesRegex(ValueError, "different original"):
            compare(sample(), sample(group="refusal"))
        moved = sample("view-reopen")
        moved["events"][1]["frame"]["sheet"]["name"] = "Sheet2"
        with self.assertRaisesRegex(ValueError, "different original"):
            compare(sample(), moved)

    def test_reject_invalid_evidence(self):
        for change in (
            lambda w: w.update(success=False),
            lambda w: w["events"].append(w["events"][-1]),
            lambda w: w["events"][0].update(file="other.SLDDRW"),
            lambda w: w["events"][0]["receipt"]["open_mode"].update(actual_read_only=False),
            lambda w: w["fixture_sha256"].update({"other.SLDDRW": "f" * 64}),
            lambda w: snapshot(w)["views"].append(snapshot(w)["views"][0]),
            lambda w: snapshot(w)["views"].pop(),
        ):
            altered = sample()
            change(altered)
            with self.assertRaises(ValueError):
                compare(sample(), altered)
        moved = sample("view-reopen")
        moved["moved_sha256"] = "a" * 64
        with self.assertRaises(ValueError):
            compare(sample(), moved)

    def test_reject_ambiguous_or_corrupt_view(self):
        for changes in (dict(role="top"), dict(name="renamed"), dict(name=" "),
                        dict(path="relative.SLDPRT"), dict(configuration=""),
                        dict(base="unknown"), dict(base="Drawing View1"), dict(dependent_count=1),
                        dict(unit="mm"), dict(coordinate_system="model"), dict(alignment=True),
                        dict(position=[False, 1]), dict(position=[float("inf"), 0]),
                        dict(scale=[0, 0]), dict(scale_decimal=5)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                altered = sample()
                snapshot(altered)["views"][0].update(changes)
                compare(sample(), altered)

    def test_cli_duplicate_key_refused_without_output(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "input.json"
            path.write_text('{"case":0,"case":1}', encoding="utf-8")
            run = subprocess.run([sys.executable, "-I", str(SCRIPT), str(path), str(path)],
                                 capture_output=True, text=True)
            self.assertEqual(run.returncode, 2)
            self.assertIn("duplicate JSON key", run.stderr)
            self.assertEqual(run.stdout, "")
