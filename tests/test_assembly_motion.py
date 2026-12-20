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
