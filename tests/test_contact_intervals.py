from copy import deepcopy
from unittest import TestCase, mock
from pathlib import Path
import sys

from swcli.sdk.contact import contact_intervals, gear_contact_intervals
import test_gear_cycle

with mock.patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    from verify_contact_130 import replay


class ContactTests(TestCase):
    def setUp(self):
        fixture = self.fixture = test_gear_cycle.CycleTests()
        fixture.setUp()
        self.binding = dict(request_id="scan-1", session_id="reader")

    def scan(self, angles, **options):
        params = dict(self.fixture.binding, angles_deg=angles, **options)
        raw = self.fixture.serve("assembly.scan-solids",
                                 {k: v for k, v in params.items() if k not in ("document_id", "expected_update_stamp")},
                                 **self.binding)
        return raw, params

    def report(self, angles, **options):
        raw, params = self.scan(angles, **options)
        original = deepcopy((raw, params))
        with mock.patch("swcli.sdk.client.call_daemon", side_effect=AssertionError):
            report = contact_intervals(raw, parameters=params, **self.binding)
        self.assertEqual(original, (raw, params))
        self.assertFalse(report["continuous_clearance_verified"])
        self.assertFalse(report["continuous_contact_verified"])
        return report

    def test_both_directions_keep_brackets_in_travel_order(self):
        for order in (1, -1):
            grid = [0, 9, 18, 27, 45][::order]
            result = self.report(grid, observe_distance=True)
            self.assertEqual(result["direction"], "increasing" if order == 1 else "decreasing")
            self.assertEqual(result["states"], [
                "overlap", "unknown", "overlap", "zero_witness", "positive_witness"][::order])
            self.assertEqual(result["unknown_distance_indices"], [grid.index(9)])
            self.assertIsNone(result["distance_observations"][grid.index(9)]["distance_mm"])
            self.assertEqual(result["distance_observations"][grid.index(27)]["distance_mm"], 0.)
            runs = result["observed_contact_runs"]
            self.assertEqual(len(runs), 2)
            self.assertEqual(runs[::order][0]["travel_deg"], [0, 0])
            run = runs[::order][1]
            self.assertEqual(run["travel_deg"], [18, 27][::order])
            self.assertEqual(result["gaps"][run["before_gap_index"]]["travel_deg"],
                             [9, 18] if order == 1 else [45, 27])
            self.assertEqual(result["gaps"][run["after_gap_index"]]["travel_deg"],
                             [27, 45] if order == 1 else [18, 9])
            self.assertEqual(result["max_unsampled_span_deg"], 18)
            self.assertEqual(result["overlap_runs"][::order][1]["entry_deg"],
                             [9, 18] if order == 1 else [27, 18])

    def test_two_positive_distances_hide_a_midpoint_overlap(self):
        coarse = self.report([17, 19], observe_distance=True)
        self.assertEqual(coarse["states"], ["positive_witness"]*2)
        self.assertEqual(coarse["observed_contact_runs"], [])
        self.assertTrue(coarse["gaps"][0]["no_contact_observed_at_endpoints"])
        fine = self.report([17, 19], adaptive_depth=1, observe_distance=True)
        self.assertEqual(fine["observed_contact_runs"][0]["travel_deg"], [18, 18])
        self.assertEqual(fine["max_unsampled_span_deg"], .5)

    def test_unmeasured_and_single_pose(self):
        single = self.report([3])
        self.assertEqual(single["states"], ["not_requested"])
        self.assertIsNone(single["distance_observations"])
        self.assertEqual(single["direction"], "single")
        self.assertIsNone(single["max_unsampled_span_deg"])
        run, = self.report([0])["observed_contact_runs"]
        self.assertIsNone(run["before_gap_index"])
        self.assertIsNone(run["after_gap_index"])

    def test_wrong_binding_incomplete_and_inconsistent_observations(self):
        for change in (
            lambda r, p: p.update(expected_update_stamp=6),
            lambda r, p: p.update(moving_component="other"),
            lambda r, p: p.update(angles_deg=[18, 9, 0]),
            lambda r, p: r.update(request_id="unrelated"),
            lambda r, p: r.update(success=False),
            lambda r, p: r.update(replayed=True),
            lambda r, p: r["result"].update(session_id="other"),
            lambda r, p: r["result"]["distance_observations"][1].update(distance_mm=0),
            lambda r, p: r["result"]["samples"].pop(),
            lambda r, p: r["result"]["samples"][0].update(overlap_mm3=float("nan")),
        ):
            raw, params = self.scan([0, 9, 18], observe_distance=True)
            change(raw, params)
            with self.assertRaises(ValueError):
                contact_intervals(raw, parameters=params, **self.binding)

    def test_cycle_replays_each_segment_deduplicates_seam_and_keeps_ends(self):
        cycle = self.fixture.cycle(observe_distance=True)
        replies = self.fixture.replies
        report = gear_contact_intervals(cycle, replies=replies)
        self.assertEqual(report["sample_count"], 121)
        self.assertEqual(report["travel_deg"].count(540.), 1)
        self.assertEqual(report["unknown_distance_indices"], [1])
        self.assertIsNone(report["observed_contact_runs"][0]["before_gap_index"])
        self.assertIsNone(report["observed_contact_runs"][-1]["after_gap_index"])
        for wrong in (replies[:1], replies[::-1], replies*2):
            with self.assertRaises(ValueError):
                gear_contact_intervals(cycle, replies=wrong)
        cycle["samples"][0]["overlap_mm3"] = 0
        with self.assertRaises(ValueError):
            gear_contact_intervals(cycle, replies=replies)

    def test_archive_replay_single_and_grouped(self):
        raw, params = self.scan([18, 9, 0])
        rows = [dict(request=dict(self.binding, parameters=params)), dict(sdk=raw)]
        single, = replay(rows)
        self.assertEqual(single["report"]["direction"], "decreasing")
        cycle = self.fixture.cycle()
        grouped = [dict(side=1, sdk=reply) for reply in self.fixture.replies] + [dict(side=1, cycle=cycle)]
        report, = replay(grouped)
        self.assertEqual(report["report"]["sample_count"], 121)
        for invalid in (rows + grouped, grouped[:-1], grouped + [{"worker": 1}], grouped + [{"side": 2, "cycle": cycle}]):
            with self.assertRaises(ValueError):
                list(replay(invalid))
