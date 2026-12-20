from copy import deepcopy
from pathlib import Path
import sys
from unittest import TestCase, mock

from swcli.assembly_motion import scan
from swcli.sdk import Client, ProtocolError
from swcli.sdk.gear_cycle import scan_gear_cycle

with mock.patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    from check_gear_cycle import verify


class CycleTests(TestCase):
    def setUp(self):
        self.binding = dict(
            document_id="d-a00000", expected_update_stamp=7,
            part_document_id="d-b00000", part_update_stamp=8,
            moving_part_document_id="d-c00000", moving_part_update_stamp=9,
            fixed_component="anchor-1", moving_component="driver-1", follower_offset_mm=1.79,
            driver_gear=dict(teeth=20, axis=[0, 0, 1], phase_deg=0, pivot_mm=[0, 0, 0]),
            follower_gear=dict(teeth=30, axis=[1, 0, 0], phase_deg=0, pivot_mm=[0, 0, 0]))
        self.replies = []
        self.client = Client(session_id="reader")
        self.measure = lambda a: [.000104319] if a % 18 == 0 else []
        self.fault = None

    @staticmethod
    def witness(sample):
        angle = sample["angle_deg"]
        row = dict(angle_deg=angle, distance_mm=None, points_mm=[])
        if sample["piece_count"]:
            return dict(row, state="overlap")
        if angle == 9:
            return dict(row, state="unknown", stage="fixed", error=dict(type="OffBody", message="invalid"))
        distance = 0. if angle == 27 else 0.25 if angle in (45, 63) else 1.
        return dict(row, state="positive_witness" if distance else "zero_witness",
                    distance_mm=distance, points_mm=[[1, 2, 3], [1, 2, 3 + distance]])

    def serve(self, name, params, **context):
        angles = params["angles_deg"]
        placements = [
            dict(name=params[k], configuration="Default", reference_sha256=digit*64,
                 transform=[1, 0, 0, 0, 1, 0, 0, 0, 1, *origin, 1, 0, 0, 0])
            for k, origin, digit in (("fixed_component", [0.0092, 0, 0], "a"),
                                     ("moving_component", [0, 0, .0142], "b"))]
        sampled = scan(angles, self.measure, volume_limit_mm3=602, adaptive_depth=params.get("adaptive_depth", 0))
        phase = params["driver_gear"]["phase_deg"]
        follower_phase = params["follower_gear"]["phase_deg"]
        measured = [row["angle_deg"] for row in sampled["samples"]]
        result = dict({**params, **sampled},
                      profile="named-solid-pair", action=name, ok=True, session_id=context["session_id"],
                      assembly_update_stamp=7, transition_divisions=1, placements=placements,
                      driver_angles_deg=[a+phase for a in measured],
                      follower_angles_deg=[a*(-2/3)+follower_phase for a in measured],
                      source_volumes_mm3=[1379.775715133, 602.272690405],
                      rotation_axis=[0, 0, 1], pivot_mm=[0, 0, .0142*1000], phase_deg=phase,
                      follower_axis=[1, 0, 0], follower_pivot_mm=[9.2, 0, 0],
                      follower_ratio=-2/3, follower_phase_deg=follower_phase,
                      document=dict(document_id="d-a00000", title="pair", path="pair.SLDASM",
                                    type=2, modified=False, update_stamp=7, current=True, active=True))
        if "peer_component" in params:
            peer = deepcopy(placements[1])
            peer.update(name=params["peer_component"], reference_sha256="c"*64)
            peer["transform"][11] = -.0142
            result["peer_placement"] = peer
        if params.get("observe_distance"):
            result["distance_observations"] = [self.witness(row) for row in sampled["samples"]]
        raw = dict(request_id=context["request_id"], success=True, result=result,
                   duration_ms=1, api_version="swcli/v1")
        if self.fault and angles[0] > 0:
            self.fault(raw)
        return raw

    def cycle(self, **options):
        with mock.patch("swcli.sdk.client.call_daemon", side_effect=self.serve):
            return scan_gear_cycle(self.client, **self.binding, on_reply=self.replies.append, **options)

    def test_full_period_repeated_endpoint_and_independent_integral(self):
        result = self.cycle()
        self.assertEqual([len(r["result"]["samples"]) for r in self.replies], [61, 61])
        self.assertLess(verify(self.replies, result), 1e-8)
        self.assertEqual(result["hit_runs"][30]["entry_deg"], [531, 540])
        self.assertEqual(result["hit_runs"][30]["exit_deg"], [540, 549])
        result["hit_runs"][30]["exit_deg"] = None
        with self.assertRaisesRegex(ValueError, "transition"):
            verify(self.replies, result)

    def test_peer_name_preflight(self):
        with mock.patch("swcli.sdk.client.call_daemon") as transport:
            for name in ("", " driver-2", "DRIVER-1", "anchor-1", "sub/driver-2"):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    scan_gear_cycle(self.client, **self.binding, peer_component=name)
            transport.assert_not_called()

    def test_peer_bound_without_adding_a_measured_placement(self):
        report = self.cycle(peer_component="另一小轮-2", observe_distance=True, adaptive_depth=1)
        self.assertEqual(len(self.replies), 3)
        self.assertEqual([p["name"] for p in report["placements"]], ["anchor-1", "driver-1"])
        self.assertEqual(report["peer_component"], "另一小轮-2")
        self.assertEqual(report["peer_placement"]["name"], "另一小轮-2")
        for raw in self.replies:
            self.assertEqual(raw["result"]["peer_component"], "另一小轮-2")
            self.assertEqual(raw["result"]["peer_placement"], report["peer_placement"])
        self.assertEqual(len(report["distance_observations"]), len(report["samples"]))
        legacy = self.cycle()
        for key in ("peer_component", "peer_placement", "placements"):
            self.assertNotIn(key, legacy)
        self.assertNotIn("peer_component", self.replies[-1]["result"])

    def test_peer_drift_between_valid_segments_stops_before_third(self):
        for fault in (
            lambda r: r["result"]["peer_placement"]["transform"].__setitem__(9, .04),
            lambda r: r["result"]["peer_placement"].update(reference_sha256="d"*64),
        ):
            self.fault = fault
            self.replies = []
            with self.assertRaisesRegex(ValueError, "state changed"):
                self.cycle(peer_component="driver-2", adaptive_depth=1)
            self.assertEqual(len(self.replies), 2)

    def test_peer_receipt_requires_exact_name_unique_reference_configuration_and_rigid_pose(self):
        for fault in (
            lambda r: r["result"].pop("peer_placement"),
            lambda r: r["result"]["peer_placement"].update(name="DRIVER-2"),
            lambda r: r["result"]["peer_placement"].update(configuration="other"),
            lambda r: r["result"]["peer_placement"].update(reference_sha256="b"*64),
            lambda r: r["result"]["peer_placement"]["transform"].__setitem__(0, 4),
            lambda r: (r["result"].update(peer_component="driver-3"),
                       r["result"]["peer_placement"].update(name="driver-3")),
            lambda r: (r["result"].pop("peer_component"), r["result"].pop("peer_placement")),
        ):
            self.fault = fault
            with self.assertRaises(ProtocolError):
                self.cycle(peer_component="driver-2")

    def test_distance_join_and_first_minimum(self):
        progress = []
        self.binding["driver_gear"]["phase_deg"] = 4.5
        result = self.cycle(observe_distance=True, adaptive_depth=1, on_progress=progress.append)
        rows = result["distance_observations"]
        self.assertTrue(all(raw["result"]["observe_distance"] for raw in self.replies))
        self.assertEqual([r["angle_deg"] for r in rows], [r["angle_deg"] for r in result["samples"]])
        self.assertEqual(rows, [r for event in progress if event["stage"] == "verified"
                                for r in event["distance_observations"]])
        self.assertEqual({r["state"] for r in rows}, {"unknown", "overlap", "zero_witness", "positive_witness"})
        i = next(i for i, r in enumerate(rows) if r["angle_deg"] == 45)
        self.assertEqual(result["minimum_positive_witness"], dict(
            sample_index=i, travel_deg=45., driver_deg=49.5, follower_deg=-30., distance_mm=.25,
            points_mm=[[1, 2, 3], [1, 2, 3.25]]))
        self.assertFalse(result["continuous_clearance_verified"])

    def test_no_positive_witness_and_legacy_mode(self):
        self.measure = lambda angle: [1.]
        result = self.cycle(observe_distance=True)
        self.assertIsNone(result["minimum_positive_witness"])
        self.assertEqual(result["samples"][1]["overlap_mm3"], 1.)
        self.assertIsNone(result["distance_observations"][1]["distance_mm"])
        old = self.cycle(observe_distance=False)
        self.assertNotIn("distance_observations", old)
        self.assertNotIn("minimum_positive_witness", old)
        self.assertNotIn("observe_distance", self.replies[-1]["result"])

    def test_distance_seam_and_periodic_closure(self):
        self.measure = lambda angle: []
        for index in (0, -1):
            for value in (0., 2.):
                def fault(raw):
                    raw["result"]["distance_observations"][index].update(
                        state="positive_witness" if value else "zero_witness", distance_mm=value,
                        points_mm=[[0, 0, 0], [0, 0, value]])
                self.fault = fault
                with self.assertRaisesRegex(ValueError, "inconsistent distance"):
                    self.cycle(observe_distance=True)
        self.fault = lambda raw: raw["result"]["distance_observations"][0].update(
            points_mm=[[0, 0, 0], [0, 0, 1]])
        self.assertEqual(self.cycle(observe_distance=True)["distance_observations"][60]["points_mm"][0],
                         [1, 2, 3])

    def test_distance_preflight_and_bound_segments(self):
        with self.assertRaises(ValueError):
            self.cycle(observe_distance=1)
        self.assertEqual(self.replies, [])
        for fault in (
            lambda r: r["result"].pop("distance_observations"),
            lambda r: r["result"]["distance_observations"][1].update(angle_deg=12),
            lambda r: r["result"]["distance_observations"][1].update(distance_mm=34),
            lambda r: (r["result"].pop("observe_distance"), r["result"].pop("distance_observations")),
        ):
            self.fault = fault
            with self.assertRaises(ProtocolError):
                self.cycle(observe_distance=True)

    def test_offset_comparison(self):
        from swcli.sdk.gear_offsets import scan_gear_offsets
        binding = dict(self.binding)
        del binding["follower_offset_mm"]

        def compare(offsets):
            return scan_gear_offsets(self.client, **binding, angles_deg=[0, 4, 9],
                                     offsets_mm=offsets, on_reply=self.replies.append)

        def serve(name, params, **context):
            self.measure = lambda t: [1.] if params["follower_offset_mm"] == t else []
            raw = self.serve(name, params, **context)
            if self.fault and params["follower_offset_mm"] == 4:
                self.fault(raw)
            return raw

        with mock.patch("swcli.sdk.client.call_daemon", side_effect=serve) as call:
            for invalid in ([0], [0, -0.], [1, True], [0, float("nan")], [2, 1001]):
                with self.assertRaises(ValueError):
                    compare(invalid)
            call.assert_not_called()
            rows = compare([0, 4, 1])["comparisons"]
            self.assertEqual(rows[1]["new_hits_deg"], [4])
            self.assertEqual(rows[1]["cleared_hits_deg"], [0])
            self.assertEqual(rows[1]["delta_mm3"], [-1., 1., 0.])
            self.assertIsNone(rows[2]["peak_index"])
            self.assertEqual(rows[2]["cleared_hits_deg"], [0])
            self.assertEqual(len(self.replies), 3)
            for fault in (
                lambda r: r.update(replayed=True),
                lambda r: r["result"]["placements"][0].update(configuration="other"),
                lambda r: r["result"]["source_volumes_mm3"].__setitem__(0, 1500),
            ):
                self.fault = fault
                self.replies = []
                with self.assertRaises(ValueError):
                    compare([0, 4, 1])
                self.assertEqual(len(self.replies), 2)

    def test_progress_contains_only_validated_deduplicated_rows(self):
        events = []
        report = self.cycle(on_progress=events.append, adaptive_depth=1)
        verified = events[1::2]
        self.assertEqual([row for event in verified for row in event["samples"]], report["samples"])
        self.assertEqual([e["final"] for e in verified], [False, False, True])
        self.assertEqual(verified[-1]["verified_count"], len(report["samples"]))
        verified[0]["samples"][0].clear()
        self.assertIn("angle_deg", report["samples"][0])

    def test_failed_closure_never_completes_progress(self):
        events = []
        self.fault = lambda r: r["result"]["samples"][-1].update(overlap_mm3=.000001)
        with self.assertRaises(ValueError):
            self.cycle(on_progress=events.append)
        self.assertEqual([e["stage"] for e in events], ["pending", "verified", "pending"])
        self.assertEqual(events[-1]["verified_count"], 61)
        self.assertEqual(events[-1]["requested_deg"], list(range(540, 1081, 9)))
        self.assertEqual(len(self.replies), 2)

    def test_hidden_hits_across_cycle(self):
        self.measure = lambda a: [1.] if a % 18 == 4.5 else []
        report = self.cycle(adaptive_depth=2)
        self.assertEqual(len(report["hit_runs"]), 60)
        self.assertEqual(report["midpoint_probe_count"], 120)
        self.assertEqual(report["added_sample_count"], 360)
        self.assertEqual(report["hit_runs"][0]["entry_deg"], [3.375, 4.5])
        self.assertEqual(report["hit_runs"][-1]["exit_deg"], [1066.5, 1067.625])
        self.assertFalse(report["continuous_clearance_verified"])
        cursor = 0
        for segment, reply in zip(report["segments"], self.replies):
            self.assertEqual(segment["first_index"], cursor)
            cursor = segment["last_index"]
            self.assertEqual(report["samples"][segment["first_index"]:cursor+1], reply["result"]["samples"])
        self.assertEqual(cursor, 480)

    def test_phase_shifted_integral(self):
        from toothed_pair import overlap
        self.binding["driver_gear"]["phase_deg"] = 4.5
        self.binding["follower_gear"]["phase_deg"] = -3

        def measure(t):
            v = overlap(t+4.5, -t*2/3-3, (10.99, 12.99))
            return [v] if v else []

        self.measure = measure
        report = self.cycle(adaptive_depth=1)
        self.assertLess(verify(self.replies, report), 1e-8)
        report["hit_runs"][0]["entry_deg"] = None
        with self.assertRaisesRegex(ValueError, "hidden transition"):
            verify(self.replies, report)

    def test_refinement_budget_before_dispatch(self):
        for depth in (True, -1, 13, 1.5):
            with self.assertRaises(ValueError):
                self.cycle(adaptive_depth=depth)
        with self.assertRaises(ValueError):
            self.cycle(samples_per_pitch=36, adaptive_depth=12)
        self.assertFalse(self.replies)

    def test_cross_segment_run_and_global_peak(self):
        self.measure = lambda a: [1. if a <= 540 else 2.] if 531 <= a <= 549 else []
        result = self.cycle()
        self.assertEqual(result["hit_runs"], [dict(first_index=59, peak_index=61, last_index=61,
                                                   entry_deg=[522, 531], exit_deg=[549, 558])])
        self.assertEqual(result["peak_index"], 61)

    def test_drift_replay_and_final_closure_abort(self):
        for fault in (
            lambda r: r.update(replayed=True),
            lambda r: r["result"]["placements"][0].update(configuration="other"),
            lambda r: r["result"]["placements"][1].update(reference_sha256="c"*64),
            lambda r: r["result"]["source_volumes_mm3"].__setitem__(0, 1500),
            lambda r: r["result"]["document"].update(path="other"),
            lambda r: r["result"]["samples"][0].update(piece_count=2),
            lambda r: r["result"]["samples"][-1].update(overlap_mm3=.000001),
        ):
            self.replies = []
            self.fault = fault
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                self.cycle()
            self.assertEqual(len(self.replies), 2)

    def test_receipt_bound_by_sdk(self):
        self.fault = lambda r: r["result"].update(part_update_stamp=12)
        with self.assertRaises(ProtocolError):
            self.cycle()

    def test_preflight_bounds_and_partial_final_segment(self):
        for count in (True, 1, 37):
            with self.assertRaises(ValueError):
                self.cycle(samples_per_pitch=count)
        original = deepcopy(self.binding)
        self.binding["follower_gear"]["teeth"] = 31
        with self.assertRaises(ValueError):
            self.cycle()
        self.assertEqual(self.replies, [])
        self.binding = original
        self.binding["driver_gear"]["teeth"] = 10
        self.measure = lambda a: []
        # The mock changes its ratio to match a 10:30 pair.
        original_serve = self.serve
        def serve(*args, **kwargs):
            raw = original_serve(*args, **kwargs)
            r = raw["result"]
            r.update(follower_ratio=-1/3, follower_angles_deg=[a*(-1/3) for a in r["angles_deg"]])
            return raw
        self.serve = serve
        report = self.cycle(samples_per_pitch=3)
        self.assertEqual([len(r["result"]["samples"]) for r in self.replies], [61, 31])
        self.assertEqual(len(report["samples"]), 91)
