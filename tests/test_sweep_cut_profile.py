import math
import unittest
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

spec = spec_from_file_location("outlet", Path(__file__).resolve().parents[1] /
                               "scripts/ci/gate_support/sweep_cut_profile.py")
profile = module_from_spec(spec)
spec.loader.exec_module(profile)


def ring(offset=0):
    return dict(is_circle=False, samples=[
        dict(xyz_mm=[30, 50 + offset + 3 * math.cos(t), 3 * math.sin(t)])
        for t in (i * math.tau / 128 for i in range(129))])


class Outlet(unittest.TestCase):
    def test_shift_is_not_form_error(self):
        edge = ring(-.0023)
        edge["samples"].reverse()
        result = profile.analyze_outlet(edge)
        self.assertAlmostEqual(result["design_peak_mm"], .0023)
        self.assertAlmostEqual(result["center_offset_yz_mm"][0], -.0023)
        self.assertAlmostEqual(result["residual_peak_mm"], 0)
        self.assertFalse(result["native_circle"])
        self.assertFalse(result["native_acceptance"])

    def test_local_defect_remains_visible(self):
        edge = ring()
        edge["samples"][32]["xyz_mm"][2] += .001
        self.assertGreater(profile.analyze_outlet(edge)["residual_peak_mm"], .0009)

    def test_bad_points_and_order(self):
        for index, point in [(128, [30, 50, 3]), (8, [30, 53, 0]), (5, [30, 53, True]),
                             (9, [31, 53, 0]), (1, [30, math.nan, 0])]:
            edge = ring()
            edge["samples"][index]["xyz_mm"] = point
            with self.assertRaises(ValueError):
                profile.analyze_outlet(edge)
