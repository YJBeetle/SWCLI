import math
import unittest
from unittest.mock import Mock, call

from swcli.assembly_motion import scan


class MotionScanTests(unittest.TestCase):
    def test_descending_first_hit_and_first_peak(self):
        measure = Mock(side_effect=[[], [1.], [1., 2.], [3.], []])
        result = scan((180, 90, 0, -90, -180), measure, volume_limit_mm3=3)
        self.assertEqual(measure.call_args_list, [call(a) for a in (180, 90, 0, -90, -180)])
        self.assertEqual(result["first_hit_index"], 1)
        self.assertEqual(result["peak_index"], 2)
        self.assertEqual(result["samples"][2], dict(angle_deg=0, overlap_mm3=3., piece_count=2))

    def test_no_overlap(self):
        for angles in ([0], list(range(-3600, 3601, 20))):
            result = scan(angles, lambda a: [], volume_limit_mm3=1)
            self.assertIsNone(result["first_hit_index"])
            self.assertIsNone(result["peak_index"])
            self.assertEqual(result["samples"], [
                dict(angle_deg=a, overlap_mm3=0., piece_count=0) for a in angles])

    def test_invalid_schedule_never_calls_measure(self):
        measure = Mock()
        for angles in ([], [0]*362, list(range(362)), [0, 1, 1], [2, 0, 1],
                       [1, False], [math.nan], [math.inf], [-3601], [3601], ["1"], range(3)):
            with self.subTest(angles=angles), self.assertRaises(ValueError):
                scan(angles, measure, volume_limit_mm3=1)
        measure.assert_not_called()

    def test_reject_bad_volume_inputs(self):
        for value in (True, False, math.nan, math.inf, -1., 0., "1", None, 10**400):
            with self.subTest(value=value), self.assertRaises(ValueError):
                scan([0], lambda a: [value], volume_limit_mm3=1)
            measure = Mock()
            with self.subTest(limit=value), self.assertRaises(ValueError):
                scan([0], measure, volume_limit_mm3=value)
            measure.assert_not_called()

    def test_bound_sum_without_clamping(self):
        total = 1. + 5e-10
        result = scan([0], lambda a: [total], volume_limit_mm3=1)
        self.assertEqual(result["samples"][0]["overlap_mm3"], total)
        self.assertEqual(result["peak_index"], 0)
        self.assertEqual(result["first_hit_index"], 0)
        for invalid in ([.5, .500000002], [1e308, 1e308], None, False, (1.,)):
            measure = Mock(side_effect=[[], invalid, []])
            with self.assertRaises(ValueError):
                scan([0, 1, 2], measure, volume_limit_mm3=1)
            self.assertEqual(measure.call_count, 2)

    def test_native_failure_stops_at_first_error(self):
        measure = Mock(side_effect=[[1], RuntimeError("failed"), []])
        with self.assertRaisesRegex(RuntimeError, "failed"):
            scan([0, 1, 2], measure, volume_limit_mm3=1)
        self.assertEqual(measure.call_count, 2)

    def test_refine_only_transitions_and_report_in_scan_order(self):
        for direction in (1, -1):
            calls = []

            def measure(angle):
                calls.append(angle)
                return [2 - abs(angle - 2.5)] if 1.2 <= angle <= 3.6 else []

            angles = list(range(6))[::direction]
            result = scan(angles, measure, volume_limit_mm3=2, transition_divisions=10)
            self.assertEqual(calls[:6], angles)
            self.assertEqual(len(set(calls)), len(calls))
            self.assertEqual(result["added_sample_count"], 18)
            self.assertEqual(len(calls), 24)
            self.assertTrue(all(1 < a < 2 or 3 < a < 4 for a in calls[6:]))
            run, = result["hit_runs"]
            self.assertEqual(run["entry_deg"], [1.1, 1.2] if direction == 1 else [3.7, 3.6])
            self.assertEqual(run["exit_deg"], [3.6, 3.7] if direction == 1 else [1.2, 1.1])
            self.assertEqual(result["first_hit_index"], run["first_index"])
            self.assertEqual(result["peak_index"], run["peak_index"])
            self.assertEqual(result["samples"][run["peak_index"]]["angle_deg"], 2 if direction == 1 else 3)

    def test_runs_include_open_ends_and_isolated_hit(self):
        measure = Mock(side_effect=[[1], [2], [], [3], [], [1]])
        result = scan([0, 2, 20, 60, 90, 360], measure, volume_limit_mm3=3)
        self.assertEqual(result["hit_runs"], [
            dict(first_index=0, last_index=1, peak_index=1, entry_deg=None, exit_deg=[2, 20]),
            dict(first_index=3, last_index=3, peak_index=3, entry_deg=[20, 60], exit_deg=[60, 90]),
            dict(first_index=5, last_index=5, peak_index=5, entry_deg=[90, 360], exit_deg=None)])
        self.assertEqual(result["peak_index"], 3)

    def test_refinement_can_reveal_multiple_crossings(self):
        result = scan([0, 5], lambda a: [1] if a in (1, 3, 5) else [],
                      volume_limit_mm3=1, transition_divisions=5)
        self.assertEqual([r["entry_deg"] for r in result["hit_runs"]], [[0, 1], [2, 3], [4, 5]])
        self.assertEqual(result["peak_index"], 1)

    def test_refinement_bounds_before_extra_calls(self):
        measure = Mock()
        for invalid in (True, 1.0, 0, 33):
            with self.assertRaises(ValueError):
                scan([0, 1], measure, volume_limit_mm3=1, transition_divisions=invalid)
        measure.assert_not_called()
        measure.side_effect = lambda a: [1] if a % 2 else []
        with self.assertRaisesRegex(ValueError, "128 additional"):
            scan(list(range(10)), measure, volume_limit_mm3=1, transition_divisions=32)
        self.assertEqual(measure.call_count, 10)
        with self.assertRaisesRegex(ValueError, "precision"):
            scan([1., 1.0000000000000002], Mock(side_effect=[[], [1]]),
                 volume_limit_mm3=1, transition_divisions=2)

    def test_refinement_failure_stops_and_no_hit_has_no_brackets(self):
        measure = Mock(side_effect=[[], [1], ValueError("refine failed")])
        with self.assertRaisesRegex(ValueError, "refine failed"):
            scan([0, 1], measure, volume_limit_mm3=1, transition_divisions=10)
        self.assertEqual(measure.call_count, 3)
        result = scan([0, 1], lambda a: [], volume_limit_mm3=1, transition_divisions=10)
        self.assertEqual(result["hit_runs"], [])
        self.assertEqual(result["added_sample_count"], 0)

    def test_x24_observed_transition_windows(self):
        # Replay only the original unit-step windows and their tenths.
        volumes = [0.] * 10 + [0.0003045061857076142]
        volumes += [0.06069591904416316, 0.04537783819545933, 0.03269334365782439,
                    0.022445895175953513, 0.014444636607412327, 0.008474930680779326, 0.004311525250940379,
                    0.001709746025175272, 0.00039043310870949093, 6.493300313095287e-06, 0.]
        for start, window in ((126, volumes[:11]), (198, volumes[11:])):
            readings = {start + i/10: [v] if v else [] for i, v in enumerate(window)}
            for direction in (1, -1):
                result = scan([start, start+1][::direction], readings.__getitem__,
                              volume_limit_mm3=160*math.pi, transition_divisions=10)
                self.assertEqual(result["added_sample_count"], 9)
                self.assertEqual([s["overlap_mm3"] for s in result["samples"]], window[::direction])
                run, = result["hit_runs"]
                entry = (start == 126) == (direction == 1)
                self.assertEqual(run["entry_deg" if entry else "exit_deg"],
                                 [start + .9, start + 1][::direction])
                self.assertIsNone(run["exit_deg" if entry else "entry_deg"])

    def test_zero_endpoints_do_not_rule_out_an_interior_hit(self):
        # A narrow synthetic hit, then three observed X24 samples.
        for angles, volume in [([0, .001, 1], 1e-6), ([126, 165, 199], 287.1357967823928)]:
            def measure(angle):
                return [volume] if angle == angles[1] else []

            coarse = scan(angles[::2], measure, volume_limit_mm3=160*math.pi, transition_divisions=10)
            self.assertEqual(coarse["hit_runs"], [])
            self.assertEqual(coarse["added_sample_count"], 0)
            detailed = scan(angles, measure, volume_limit_mm3=160*math.pi)
            self.assertEqual(detailed["peak_index"], 1)
            self.assertEqual(detailed["samples"][1]["overlap_mm3"], volume)
