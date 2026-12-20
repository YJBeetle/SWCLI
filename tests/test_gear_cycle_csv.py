from copy import deepcopy
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from swcli.sdk.gear_cycle_csv import export_gear_cycle_csv
import test_gear_cycle


class GearCycleCsvTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "传动.csv"
        self.fixture = test_gear_cycle.CycleTests()
        self.fixture.setUp()

    def test_adaptive_round_trip_keeps_both_seam_ids(self):
        self.fixture.binding["driver_gear"]["phase_deg"] = 4.5
        self.fixture.binding["follower_gear"]["phase_deg"] = -3.
        self.fixture.measure = lambda a: [.0001] if a % 18 == 13.5 else []
        report = self.fixture.cycle(adaptive_depth=1)
        replies = self.fixture.replies
        with mock.patch("swcli.sdk.client.call_daemon", side_effect=AssertionError("unexpected transport")):
            self.assertEqual(export_gear_cycle_csv(json.loads(json.dumps(report)), self.path, replies=replies), 361)
        with self.path.open(encoding="utf-8", newline="") as data:
            rows = list(csv.DictReader(data))
        self.assertEqual(len(rows), 361)
        self.assertEqual(len(rows[0]), 10)
        self.assertEqual([int(r["sample_index"]) for r in rows if r["repeat_request_id"]], [126, 252])
        for i, row in enumerate(rows):
            source = int(row["segment_index"])
            self.assertEqual(row["request_id"], replies[source]["request_id"])
            if row["repeat_request_id"]:
                self.assertEqual(row["repeat_request_id"], replies[source+1]["request_id"])
            self.assertEqual(float(row["travel_deg"]), report["samples"][i]["angle_deg"])
            self.assertEqual(float(row["driver_deg"]), report["driver_angles_deg"][i])
            self.assertEqual(float(row["follower_deg"]), report["follower_angles_deg"][i])
            self.assertEqual(float(row["overlap_mm3"]), report["samples"][i]["overlap_mm3"])
            self.assertEqual(int(row["piece_count"]), report["samples"][i]["piece_count"])
            self.assertEqual(row["continuous_clearance_verified"], "false")

    def test_csv_optional_distance_and_missing_witnesses(self):
        report = self.fixture.cycle(observe_distance=True)
        replies = self.fixture.replies
        self.assertEqual(export_gear_cycle_csv(report, self.path, replies=replies), 121)
        with self.path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual([r["sample_index"] for r in rows if r["minimum_positive_witness"] == "true"], ["5"])
        self.assertEqual([rows[i]["distance_state"] for i in (0, 1, 3, 5)],
                         ["overlap", "unknown", "zero_witness", "positive_witness"])
        self.assertEqual(rows[1]["distance_stage"], "fixed")
        for i in (0, 1):
            self.assertEqual(rows[i]["distance_mm"], "")
            self.assertEqual(rows[i]["fixed_x_mm"], "")
        self.assertGreater(float(rows[0]["overlap_mm3"]), 0.)
        self.assertEqual(float(rows[3]["distance_mm"]), 0.)
        self.assertEqual(float(rows[5]["moving_z_mm"]), 3.25)
        self.assertEqual(rows[60]["repeat_request_id"], replies[1]["request_id"])

    def test_distance_tampering_before_csv_creation(self):
        self.fixture.measure = lambda a: []
        report = self.fixture.cycle(observe_distance=True)
        for mutate in (
            lambda r, a: r["minimum_positive_witness"].update(sample_index=2),
            lambda r, a: r["distance_observations"][1].update(state="overlap"),
            lambda r, a: a[1]["result"]["distance_observations"][0].update(
                distance_mm=2., points_mm=[[0, 0, 0], [0, 0, 2]]),
            lambda r, a: a[1]["result"].pop("observe_distance"),
        ):
            altered, replies = deepcopy(report), deepcopy(self.fixture.replies)
            mutate(altered, replies)
            with self.assertRaises(ValueError):
                export_gear_cycle_csv(altered, self.path, replies=replies)
            self.assertFalse(self.path.exists())

    def test_csv_peer_labels_and_replay_with_and_without_distances(self):
        self.fixture.binding["moving_component"] = "小轮,一"
        for distance in (False, True):
            self.fixture.replies = []
            report = self.fixture.cycle(peer_component="=轮二", observe_distance=distance)
            target = self.path.with_name(f"pair-{distance}.csv")
            with mock.patch("swcli.sdk.client.call_daemon", side_effect=AssertionError("unexpected transport")):
                export_gear_cycle_csv(report, target, replies=self.fixture.replies)
            with target.open(encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 121)
            for row in rows:
                self.assertEqual(len(row), 23 if distance else 13)
                self.assertEqual(row["fixed_component"], "anchor-1")
                self.assertEqual(row["moving_component"], "小轮,一")
                self.assertEqual(row["peer_component"], "'=轮二")
            self.assertEqual(report["peer_component"], "=轮二")

    def test_csv_peer_conflicts_refused_before_creation(self):
        report = self.fixture.cycle(peer_component="driver-2")
        for mutate in (
            lambda r, a: r.update(peer_component="driver-3"),
            lambda r, a: r["peer_placement"]["transform"].__setitem__(11, .08),
            lambda r, a: a[1]["result"]["peer_placement"].update(reference_sha256="d"*64),
            lambda r, a: a[0]["result"].pop("peer_component"),
            lambda r, a: [row["result"]["peer_placement"].update(reference_sha256="d"*64) for row in a],
        ):
            altered, replies = deepcopy(report), deepcopy(self.fixture.replies)
            mutate(altered, replies)
            with self.assertRaises(ValueError):
                export_gear_cycle_csv(altered, self.path, replies=replies)
            self.assertFalse(self.path.exists())

    def test_no_overwrite(self):
        report = self.fixture.cycle()
        self.path.write_bytes(b"previous")
        with self.assertRaises(FileExistsError):
            export_gear_cycle_csv(report, self.path, replies=self.fixture.replies)
        self.assertEqual(self.path.read_bytes(), b"previous")

    def test_reject_incomplete_or_conflicting_cycle_before_creation(self):
        report = self.fixture.cycle()
        for mutate in (
            lambda r: r.pop("segments"),
            lambda r: r["segments"][1].update(first_index=61),
            lambda r: r["samples"].pop(),
            lambda r: r["samples"][1].update(piece_count=False),
            lambda r: r["samples"][2].update(overlap_mm3=float("nan")),
            lambda r: r["driver_angles_deg"].reverse(),
            lambda r: r["hit_runs"][30].update(exit_deg=None),
            lambda r: r.update(continuous_clearance_verified=True),
        ):
            changed = deepcopy(report)
            mutate(changed)
            with self.assertRaises(ValueError):
                export_gear_cycle_csv(changed, self.path, replies=self.fixture.replies)
            self.assertFalse(self.path.exists())

    def test_reject_forged_seam_or_wrong_receipts(self):
        report = self.fixture.cycle()
        for mutate in (
            lambda replies: replies.pop(),
            lambda replies: replies.reverse(),
            lambda replies: replies[1]["result"]["samples"].pop(),
            lambda replies: replies[0].update(replayed=True),
            lambda replies: replies[1]["result"]["samples"][0].update(piece_count=2),
            lambda replies: replies[1]["result"]["placements"][1].update(configuration="other"),
            lambda replies: replies[1]["result"].update(part_update_stamp=11),
        ):
            changed = deepcopy(self.fixture.replies)
            mutate(changed)
            with self.assertRaises(ValueError):
                export_gear_cycle_csv(report, self.path, replies=changed)
            self.assertFalse(self.path.exists())
        report["segments"][1]["request_id"] = self.fixture.replies[1]["request_id"] = "=123"
        with self.assertRaises(ValueError):
            export_gear_cycle_csv(report, self.path, replies=self.fixture.replies)
        self.assertFalse(self.path.exists())
