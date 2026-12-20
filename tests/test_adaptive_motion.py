import math
import unittest
from unittest.mock import Mock

from swcli.assembly_motion import scan


class AdaptiveMotionTests(unittest.TestCase):
    def test_multiple_intervals_reverse_and_reuse(self):
        reports = []
        for direction in (1, -1):
            calls = []
            def measure(angle):
                calls.append(angle)
                return [1.] if .75 <= angle <= 1.25 or angle >= 3.6 else []

            base = [0, 2, 4, 6][::direction]
            result = scan(base, measure, volume_limit_mm3=1, adaptive_depth=3)
            self.assertEqual(calls[:4], base)
            self.assertEqual(calls[4], 1)
            self.assertEqual(len(calls), len(set(calls)))
            self.assertEqual(result["midpoint_probe_count"], 1)
            self.assertEqual(result["added_sample_count"], 10)
            self.assertFalse(result["continuous_clearance_verified"])
            self.assertEqual(len(result["hit_runs"]), 2)
            reports.append(result)
        forward, reverse = reports
        self.assertEqual(forward["samples"], reverse["samples"][::-1])
        self.assertEqual(forward["hit_runs"][0]["entry_deg"], [.625, .75])
        self.assertEqual(reverse["hit_runs"][-1]["exit_deg"], [.75, .625])
        self.assertIsNone(reverse["hit_runs"][0]["entry_deg"])

    def test_initial_transition_without_probe(self):
        report = scan([0, 8], lambda a: [1] if a >= 3 else [], volume_limit_mm3=1, adaptive_depth=3)
        self.assertEqual(report["midpoint_probe_count"], 0)
        self.assertEqual(report["added_sample_count"], 3)
        self.assertEqual(report["hit_runs"][0]["entry_deg"], [2, 3])

    def test_off_center_hit_can_still_be_missed(self):
        measure = lambda a: [1.] if .2 < a < .3 else []
        self.assertTrue(measure(.25))
        report = scan([0, 1], measure, volume_limit_mm3=1, adaptive_depth=12)
        self.assertEqual(report["added_sample_count"], 1)
        self.assertIsNone(report["first_hit_index"])
        self.assertFalse(report["continuous_clearance_verified"])

    def test_invalid_options_before_measurement(self):
        measure = Mock()
        for depth, divisions in [(True, 1), (-1, 1), (1., 1), (13, 1), (1, 2)]:
            with self.assertRaises(ValueError):
                scan([0, 1], measure, volume_limit_mm3=1, adaptive_depth=depth, transition_divisions=divisions)
        measure.assert_not_called()

    def test_never_exceed_budget_or_round_to_endpoint(self):
        measure = Mock(return_value=[])
        with self.assertRaisesRegex(ValueError, "128"):
            scan(list(range(130)), measure, volume_limit_mm3=1, adaptive_depth=1)
        self.assertEqual(measure.call_count, 130)
        with self.assertRaisesRegex(ValueError, "precision"):
            scan([1., math.nextafter(1., 2.)], measure, volume_limit_mm3=1, adaptive_depth=1)
        self.assertEqual(measure.call_count, 132)

    def test_probe_failure_aborts(self):
        measure = Mock(side_effect=[[], [], RuntimeError("bad native return")])
        with self.assertRaisesRegex(RuntimeError, "bad native"):
            scan([0, 1], measure, volume_limit_mm3=1, adaptive_depth=3)
        self.assertEqual(measure.call_count, 3)
