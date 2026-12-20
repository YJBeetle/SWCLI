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

    def serve(self, name, params, **context):
        angles = params["angles_deg"]
        placements = [
            dict(name=params[k], configuration="Default", reference_sha256=digit*64,
                 transform=[1, 0, 0, 0, 1, 0, 0, 0, 1, *origin, 1, 0, 0, 0])
            for k, origin, digit in (("fixed_component", [0.0092, 0, 0], "a"),
                                     ("moving_component", [0, 0, .0142], "b"))]
        result = dict(params, **scan(angles, self.measure, volume_limit_mm3=602),
                      profile="named-solid-pair", action=name, ok=True, session_id=context["session_id"],
                      assembly_update_stamp=7, transition_divisions=1, placements=placements,
                      driver_angles_deg=angles, follower_angles_deg=[a*(-2/3) for a in angles],
                      source_volumes_mm3=[1379.775715133, 602.272690405],
                      rotation_axis=[0, 0, 1], pivot_mm=[0, 0, .0142*1000], phase_deg=0,
                      follower_axis=[1, 0, 0], follower_pivot_mm=[9.2, 0, 0],
                      follower_ratio=-2/3, follower_phase_deg=0,
                      document=dict(document_id="d-a00000", title="pair", path="pair.SLDASM",
                                    type=2, modified=False, update_stamp=7, current=True, active=True))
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
