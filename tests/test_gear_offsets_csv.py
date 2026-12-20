from copy import deepcopy
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from swcli.sdk.gear_offsets import scan_gear_offsets
from swcli.sdk.gear_offsets_csv import export_gear_offsets_csv
import test_gear_cycle


class OffsetCsvTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "偏置.csv"
        fixture = test_gear_cycle.CycleTests()
        fixture.setUp()
        del fixture.binding["follower_offset_mm"]
        fixture.binding["driver_gear"]["phase_deg"] = 2.5
        fixture.binding["follower_gear"]["phase_deg"] = -1.25

        def serve(name, params, **context):
            fixture.measure = lambda t: [.1, .2] if t == params["follower_offset_mm"] else []
            return fixture.serve(name, params, **context)

        self.raw = []
        with mock.patch("swcli.sdk.client.call_daemon", side_effect=serve):
            self.report = scan_gear_offsets(fixture.client, **fixture.binding, angles_deg=[0, 4, 9],
                                            offsets_mm=[0, 4, -1], on_reply=self.raw.append)

    def test_round_trip(self):
        with mock.patch("swcli.sdk.client.call_daemon", side_effect=AssertionError("unexpected transport")):
            count = export_gear_offsets_csv(json.loads(json.dumps(self.report)), self.path, replies=self.raw)
        with self.path.open(encoding="utf-8", newline="") as data:
            rows = list(csv.DictReader(data))
        self.assertEqual((count, len(rows)), (9, 9))
        self.assertEqual([i for i, row in enumerate(rows) if row["new_hit"] == "true"], [4])
        self.assertEqual([i for i, row in enumerate(rows) if row["cleared_hit"] == "true"], [3, 6])
        for n, row in enumerate(rows):
            j, i = divmod(n, 3)
            result = self.raw[j]["result"]
            self.assertEqual(row["request_id"], self.raw[j]["request_id"])
            self.assertEqual(row["baseline_request_id"], self.raw[0]["request_id"])
            self.assertEqual(float(row["offset_mm"]), result["follower_offset_mm"])
            self.assertEqual(float(row["driver_deg"]), result["driver_angles_deg"][i])
            self.assertEqual(float(row["follower_deg"]), result["follower_angles_deg"][i])
            self.assertEqual(int(row["piece_count"]), result["samples"][i]["piece_count"])
            self.assertEqual(float(row["delta_mm3"]), self.report["comparisons"][j]["delta_mm3"][i])
            self.assertEqual(json.loads(row["placements_json"]), result["placements"])
            inputs = json.loads(row["inputs_json"])
            self.assertEqual(inputs["document_id"], result["document"]["document_id"])
            for key in ("session_id", "part_update_stamp", "moving_part_document_id", "driver_gear",
                        "follower_gear", "follower_axis", "pivot_mm", "source_volumes_mm3"):
                self.assertEqual(inputs[key], result[key])
            self.assertNotIn("SLDASM", row["inputs_json"])
            self.assertEqual(row["continuous_clearance_verified"], "false")

    def test_never_replace(self):
        self.path.write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            export_gear_offsets_csv(self.report, self.path, replies=self.raw)
        self.assertEqual(self.path.read_bytes(), b"existing")

    def test_reject_report_changes_before_open(self):
        for mutate in (
            lambda r: r.update(transition_bracket={}),
            lambda r: r.update(continuous_clearance_verified=True),
            lambda r: r.update(baseline_offset_mm=False),
            lambda r: r["comparisons"][1].update(offset_mm=5),
            lambda r: r["comparisons"][1]["delta_mm3"].pop(),
            lambda r: r["comparisons"][1]["new_hits_deg"].clear(),
            lambda r: r["follower_angles_deg"].reverse(),
            lambda r: r["angles_deg"].pop(),
        ):
            bad = deepcopy(self.report)
            mutate(bad)
            with self.assertRaises(ValueError):
                export_gear_offsets_csv(bad, self.path, replies=self.raw)
            self.assertFalse(self.path.exists())

    def test_reject_wrong_receipts(self):
        for mutate in (
            lambda a: a.reverse(),
            lambda a: a.pop(),
            lambda a: a[1].update(replayed=True),
            lambda a: a[1]["result"].update(session_id="other"),
            lambda a: a[1]["result"].update(part_update_stamp=33),
            lambda a: a[1]["result"]["placements"][1].update(configuration="other"),
            lambda a: a[1]["result"]["placements"][0]["transform"].__setitem__(10, .002),
            lambda a: a[1]["result"]["source_volumes_mm3"].reverse(),
            lambda a: a[1]["result"]["samples"][1].update(piece_count=0),
            lambda a: a[1]["result"]["samples"][1].update(overlap_mm3=.5),
            lambda a: a[1]["result"]["driver_gear"].update(teeth=21),
        ):
            bad = deepcopy(self.raw)
            mutate(bad)
            with self.assertRaises(ValueError):
                export_gear_offsets_csv(self.report, self.path, replies=bad)
            self.assertFalse(self.path.exists())
