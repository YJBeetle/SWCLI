"""Tests for the independent synthetic tooth intersection integral."""
import math
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    from toothed_pair import _width, overlap, profile


class ToothedPairTests(unittest.TestCase):
    def test_distinct_profiles_and_prism_volumes(self):
        for count, expected in [(20, 602.2726904), (30, 1379.7757151)]:
            p = profile(count)
            self.assertEqual(len(p), count*2)
            self.assertAlmostEqual(sum(x*v-y*u for (x, y), (u, v) in zip(p, p[1:]+p[:1])), expected)
        with self.assertRaises(ValueError):
            profile(24)

    def test_split_scanline_and_clipping(self):
        polygon = [(0,0), (5,0), (5,4), (4,4), (4,1), (2,1), (2,4), (0,4)]
        self.assertEqual(_width(polygon, (1,4.5), 2), 1.5)
        self.assertEqual(_width(polygon, (1,4.5), .5), 3.5)

    def test_period_phase_direction_and_separation(self):
        self.assertAlmostEqual(overlap(0, 3), overlap(18, 3-12))
        self.assertGreater(abs(overlap(4, 3-8/3)-overlap(4, 3+8/3)), .1)
        self.assertEqual(overlap(3, 4, (12, 14)), 0)

    def test_equal_clear_endpoints_hide_mid_pitch_overlap(self):
        from swcli.assembly_motion import scan

        def measure(angle):
            volume = overlap(angle, -angle*2/3, (10.99, 12.99))
            return [volume] if volume else []

        coarse = scan([-9, 9], measure, volume_limit_mm3=602, transition_divisions=8)
        self.assertIsNone(coarse["first_hit_index"])
        self.assertEqual(coarse["added_sample_count"], 0)
        sampled = scan([-9, 0, 9], measure, volume_limit_mm3=602)
        self.assertEqual(sampled["first_hit_index"], 1)
        self.assertAlmostEqual(sampled["samples"][1]["overlap_mm3"], .000104319, places=8)
        self.assertEqual(sampled["hit_runs"][0]["entry_deg"], [-9, 0])
        self.assertEqual(sampled["hit_runs"][0]["exit_deg"], [0, 9])

    def test_adaptive_midpoint_finds_both_brackets(self):
        from swcli.assembly_motion import scan

        def measure(angle):
            volume = overlap(angle, -angle*2/3, (10.99, 12.99))
            return [volume] if volume else []

        report = scan([-9, 9], measure, volume_limit_mm3=602, adaptive_depth=4)
        run, = report["hit_runs"]
        self.assertEqual(run["entry_deg"], [-2.8125, -2.25])
        self.assertEqual(run["exit_deg"], [2.25, 2.8125])
        self.assertEqual(report["added_sample_count"], 9)
        self.assertEqual(report["samples"][report["peak_index"]]["angle_deg"], 0)
        self.assertAlmostEqual(report["samples"][run["first_index"]]["overlap_mm3"], .00000238018, places=10)
