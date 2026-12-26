"""Check zero-distance native witnesses against both sampled cylinders."""

import math
import unittest
from unittest.mock import Mock, patch

from swcli.assembly_motion import scan
from swcli.cylinder_gap import check_gap
from swcli.hosts import windows_assembly_motion as motion
from swcli.result_schemas import OperationResultInvalid
import test_assembly_motion_api as api
import test_windows_assembly_motion as host


def contact(point):
    return dict(angle_deg=180, gap_mm=0., points_mm=[point, point])


class CylinderContactTests(unittest.TestCase):
    def test_crossing_faces_rejected_by_host_and_result_contract(self):
        crossing = contact([math.sqrt(12.), 2., 2.])
        f = host.MotionHostTests()
        self.addCleanup(f.doCleanups)
        f.setUp()
        gaps = {}
        with patch.object(motion.volume, "_transform", side_effect=lambda app, params: params), \
             patch.object(motion.volume, "_intersections", return_value=[]), \
             patch.object(motion, "_gap", return_value=crossing), \
             self.assertRaisesRegex(ValueError, "common supporting plane"):
            motion._sample(None, None, f.census, motion.volume._mass(f.source, False),
                           f.pair, 180, gaps=gaps)
        self.assertEqual(gaps, {})

        client = api.ScanApiTests()
        self.addCleanup(client.doCleanups)
        client.setUp()
        client.params.update(angles_deg=[180], measure_gap=True)
        client.host.return_value = dict(scan([180], lambda _: [], volume_limit_mm3=503.),
                                        min_gap_index=0, gaps=[crossing])
        with self.assertRaisesRegex(OperationResultInvalid, "common supporting plane"):
            client.run_scan()

    def test_native_hit_without_faces_or_bodies_does_not_establish_contact(self):
        # Recorded side tangency: the kernel reported a hit but supplied no
        # intersection bodies. Do not infer zero overlap or fall back to a gap.
        f, client = host.MotionHostTests(), api.ScanApiTests()
        for fixture in (f, client):
            self.addCleanup(fixture.doCleanups)
            fixture.setUp()
        client.params.update(angles_deg=[180], rotation_axis=[1, 0, 0], pivot_mm=[0, 4, 15],
                             transition_divisions=1, measure_gap=True)
        kernel = Mock()
        kernel.CheckInterferenceBetweenTwoBodies.return_value = True
        outputs = [Mock(value=()) for _ in range(3)]
        gaps = {}

        def measure(app, document, part, angles, **options):
            angle, = angles
            return motion._sample(app, kernel, f.census, motion.volume._mass(f.source, False),
                                  f.pair, angle, rotation_axis=options["rotation_axis"],
                                  pivot_mm=options["pivot_mm"], gaps=gaps)

        client.host.side_effect = measure
        with patch.object(motion.volume, "_transform", side_effect=lambda app, params: params), \
             patch.object(motion.volume, "_outputs", return_value=outputs), \
             patch.object(motion, "_gap") as gap:
            refusal = client.run_scan()
        kernel.CheckInterferenceBetweenTwoBodies.assert_called_once()
        gap.assert_not_called()
        self.assertEqual(gaps, {})
        self.assertIs(refusal["ok"], False)
        self.assertEqual(refusal["error"]["message"],
                         "inconsistent interference response: hit=True, faces=(0, 0), bodies=0 "
                         "(travel_deg=180, driver_deg=180.0)")
        self.assertFalse({"samples", "gaps", "first_hit_index", "peak_index", "hit_runs",
                          "min_gap_index"} & refusal.keys())

    def test_coincident_bodies_and_missing_witnesses_rejected(self):
        for point in ([4., 0., 0.], [0., 0., 5.], [4., 0., 5.]):
            with self.assertRaisesRegex(ValueError, "common supporting plane"):
                check_gap(contact(point), False, pivot_mm=[0., 0., 15.])
        with self.assertRaisesRegex(ValueError, "two finite"):
            check_gap(dict(angle_deg=180, gap_mm=0., points_mm=[]), False)

    def test_external_tangent_cap_and_rim_contact(self):
        check_gap(contact([0., 4., 0.]), False, pivot_mm=[0., 4., 15.])
        check_gap(contact([1., 2., 5.]), False, pivot_mm=[0., 0., 20.])
        check_gap(contact([0., 4., 5.]), False, pivot_mm=[0., 4., 20.])

    def test_two_skew_rims_share_only_an_oblique_support(self):
        # Common outward normal (1,0,1) on the first body. Neither body's
        # individual side nor cap normal supports the other cylinder.
        s = math.sqrt(.5)
        radial, tangent, axis = [-.5, s, -.5], [s, 0., -s], [-.5, -s, -.5]
        point = [4., 0., 5.]
        origin = [(p - 4*x - 10*z)/1000 for p, x, z in zip(point, radial, axis)]
        pose = [*radial, *tangent, *axis, *origin, 1., 0., 0., 0.]
        check_gap(dict(contact(point), angle_deg=0), False, poses=[motion.pose._ANCHOR, pose])

    def test_named_pair_with_coupled_follower(self):
        # Rotate the two end-to-end cylinders by 90 and 270 degrees about
        # their respective centers. Their axes align along Y and touch at y=5.
        moving = list(motion.pose._ANCHOR)
        moving[10] = .010
        follower = dict(follower_axis=[1., 0., 0.], follower_pivot_mm=[0., 0., 0.],
                        follower_phase_deg=0., follower_ratio=.5)
        check_gap(contact([0., 5., 0.]), False, poses=[motion.pose._ANCHOR, moving],
                  pivot_mm=[0., 10., 0.], phase_deg=90., follower=follower)
