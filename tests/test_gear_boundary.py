from pathlib import Path
import sys
from unittest import TestCase, mock

with mock.patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    from check_gear_boundary import BOUND, diagnose, section


class GearBoundaryTests(TestCase):
    def test_both_sides_of_contact(self):
        for sign in (-1, 1):
            gap, width, volume = section(sign*BOUND)
            self.assertAlmostEqual(gap, 0, places=12)
            self.assertGreater(width, 1.76)
            self.assertLess(volume, 1e-15)
            self.assertGreater(section(sign*(BOUND-.001))[2], 0)
            self.assertGreater(section(sign*(BOUND+.001))[0], 0)
            self.assertEqual(section(sign*(BOUND+.001))[2], 0)

    def test_resolution(self):
        for sign in (-1, 1):
            self.assertAlmostEqual(section(sign*2.443359375)[0]*1e6, .605712431, places=7)
            self.assertAlmostEqual(section(sign*2.4345703125)[2], 5.219934e-9, places=14)
        with self.assertRaises(ValueError):
            section(18)

    def test_rejection_cannot_supply_native_samples(self):
        error = dict(message="inconsistent interference response: hit=True, faces=(0, 0), bodies=0 "
                     "(travel_deg=-2.443359375, driver_deg=-2.443359375, follower_deg=1.62890625)")
        reply = dict(success=False, error=error, result=dict(ok=False, error=error))
        self.assertEqual(diagnose(reply)["native_status"], "rejected")
        for bad in (dict(reply, success=True), dict(reply, result=dict(reply["result"], samples=[]))):
            with self.assertRaises(ValueError):
                diagnose(bad)
        error["message"] = error["message"].replace("1.62890625", "1.6")
        with self.assertRaises(ValueError):
            diagnose(reply)
