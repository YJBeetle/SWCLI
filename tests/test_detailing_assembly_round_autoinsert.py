"""Portable controls for the private assembly hole and fillet probes."""

from argparse import ArgumentParser
from copy import deepcopy
from math import pi
from unittest import TestCase, mock

from tests.test_detailing_slot_runner import load


worker = load("verify-detailing-assembly-round-autoinsert.py")


def sample_rim(kind, z):
    hole = kind == "hole"
    x, y, radius = (0, 0, 3) if hole else (-18, -13, 2)
    angle = 2 * pi if hole else pi / 2
    start = [x - radius, y, z]
    end = start if hole else [x, y - radius, z]
    return {
        "geometry": {
            "curve_geometry": {"circle": {"center_mm": [x, y, z], "axis_direction": [0, 0, -1],
                                          "radius_mm": radius}},
            "parameter_data": {"start_point_mm": start, "end_point_mm": end,
                               "u_min_native": 0, "u_max_native": angle},
        },
        "native_edge_length_m": radius * angle / 1000,
    }


class AssemblyRoundGateTests(TestCase):
    def test_exact_enum_and_no_other_annotation_source(self):
        for profile, token, number in ((worker.HOLE, "Holes", 447), (worker.FILLET, "Fillets", 448)):
            with self.subTest(feature=profile.kind):
                self.assertEqual(worker.part.PREFERENCES[profile.switch],
                                 f"swDetailingAutoInsertCenterMarksFor{token}Asm")
                self.assertEqual(profile.references[worker.part.PREFERENCES[profile.switch]], number)
                self.assertEqual(profile.enum, number)
                off, on = (worker.part.desired_options(state, switch=profile.switch) for state in (False, True))
                self.assertFalse(any(off.values()))
                self.assertEqual({key for key, value in on.items() if value}, {profile.switch})

    def test_hole_requires_two_complete_circles(self):
        rims = {"hole-base": sample_rim("hole", 0), "hole-top": sample_rim("hole", 10)}
        worker.check_rims("hole", rims)
        partial = deepcopy(rims)
        partial["hole-top"]["geometry"]["parameter_data"]["u_max_native"] = pi
        with self.assertRaisesRegex(RuntimeError, "trimmed edge geometry"):
            worker.check_rims("hole", partial)
        shortened = deepcopy(rims)
        shortened["hole-top"]["native_edge_length_m"] /= 2
        with self.assertRaisesRegex(RuntimeError, "trimmed edge geometry"):
            worker.check_rims("hole", shortened)

    def test_fillet_requires_two_coaxial_quarter_arcs_with_front_axis(self):
        rims = {"fillet-base": sample_rim("fillet", 0), "fillet-bottom": sample_rim("fillet", -10)}
        worker.check_rims("fillet", rims)
        rotate = deepcopy(rims)
        rotate["fillet-bottom"]["geometry"]["curve_geometry"]["circle"]["axis_direction"] = [0, 1, 0]
        with self.assertRaisesRegex(RuntimeError, "trimmed edge geometry"):
            worker.check_rims("fillet", rotate)
        other_corner = deepcopy(rims)
        circle = other_corner["fillet-bottom"]["geometry"]["curve_geometry"]["circle"]
        circle["center_mm"][0] += 36
        for key in ("start_point_mm", "end_point_mm"):
            other_corner["fillet-bottom"]["geometry"]["parameter_data"][key][0] += 36
        with self.assertRaisesRegex(RuntimeError, "share an axis"):
            worker.check_rims("fillet", other_corner)

    def test_worker_preserves_explicit_feature_in_report_validation(self):
        parser = ArgumentParser()
        worker.feature_argument(parser)
        for profile in (worker.HOLE, worker.FILLET):
            args = parser.parse_args(["--feature", profile.kind])
            with mock.patch.object(worker.assembly, "verify_report") as verify:
                worker.verify_report("retained-output", {}, args)
            verify.assert_called_once_with("retained-output", {}, args, profile=profile)
