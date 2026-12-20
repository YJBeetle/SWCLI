from types import SimpleNamespace
from unittest import TestCase, mock

from swcli.assembly_pose_profiles import LEGACY
from swcli.hosts import windows_assembly_motion as motion
from swcli.hosts import windows_gear_gap as gap
from swcli.hosts.windows_assembly_target_observation import AssemblyTargetObservationError


class GearGapTests(TestCase):
    def setUp(self):
        self.closest = mock.Mock(return_value=dict(angle_deg=0, gap_mm=.2,
                                                   points_mm=[[11.2, 0., 15.], [11., 0., 15.]]))
        self.pair = [SimpleNamespace(facts=dict(pose=LEGACY.final)) for _ in range(2)]
        self.follower = dict(follower_axis=[1, 0, 0], follower_pivot_mm=[0, 0, 0],
                             follower_ratio=-2/3, follower_phase_deg=0)
        self.observations = {}

    def sample(self, pieces, offset=2.):
        with mock.patch.object(motion, "_placed", side_effect=[("fixed", {}), ("moving", {})]), \
             mock.patch.object(motion, "_rotate") as rotate, \
             mock.patch.object(motion.volume, "_intersections", return_value=pieces), \
             mock.patch.object(motion.volume, "_mass", return_value={}), \
             mock.patch.object(motion.volume, "_verify") as verify, \
             mock.patch.object(motion, "_gap", self.closest):
            volumes = motion._sample(None, None, "fixed census", {}, self.pair, 0, rotation_axis=[0, 0, 1],
                                     pivot_mm=[0, 0, 0], follower=self.follower, moving_source=("moving census", {}),
                                     observations=self.observations, follower_offset_mm=offset)
        self.assertEqual(rotate.call_args_list[0].args[-1]["translation_mm"], [offset, 0., 0.])
        self.assertEqual(rotate.call_args_list[1].args[-1]["translation_mm"], [0., 0., 0.])
        self.assertEqual(verify.call_count, 2)
        self.assertEqual(volumes, [p["volume_mm3"] for p in pieces])
        return self.observations[0]

    def test_positive_witness_returns_source_frame_checks(self):
        with mock.patch.object(gap, "sample_faces", return_value=[dict(distance_mm=0), dict(distance_mm=.2)]) as query:
            row = self.sample([])
        self.assertEqual(row["state"], "positive_witness")
        self.assertEqual(row["distance_mm"], .2)
        self.assertEqual(row["points_mm"], self.closest.return_value["points_mm"])
        fixed, moving = query.call_args_list
        self.assertEqual(fixed.args[0], "fixed census")
        # Undo +2 X translation, then the +90 Z placement with origin (5,-2,26).
        self.assertAlmostEqual(fixed.args[1][0][1], -4.2)
        self.assertEqual(moving.args[0], "moving census")
        self.assertEqual(moving.args[1][0], [2., -6., -11.])
        self.assertAlmostEqual(moving.args[1][1][1], -6.2)

    def test_contact_distinct_from_overlap(self):
        self.closest.return_value.update(gap_mm=0., points_mm=[[11., 0., 15.]]*2)
        with mock.patch.object(gap, "sample_faces", return_value=[dict(distance_mm=0)]*2):
            row = self.sample([], 1.8)
        self.assertEqual(row["state"], "zero_witness")
        self.assertEqual(row["distance_mm"], 0)
        self.closest.reset_mock()
        row = self.sample([dict(volume_mm3=.5)], 0)
        self.assertEqual(row["state"], "overlap")
        self.assertIsNone(row["distance_mm"])
        self.closest.assert_not_called()

    def test_unknown_not_zero(self):
        for bad in (dict(gap_mm=-1), dict(gap_mm=float("nan")), dict(gap_mm=0),
                    dict(points_mm=[]), dict(points_mm=[[float("inf"), 0, 0]]*2)):
            with self.subTest(bad=bad), mock.patch.object(gap, "sample_faces") as query:
                self.closest.return_value = dict(gap_mm=.2, points_mm=[[11.2, 0., 15.], [11., 0., 15.]])
                self.closest.return_value.update(bad)
                row = self.sample([])
                self.assertEqual(row["state"], "unknown")
                self.assertIsNone(row["distance_mm"])
                query.assert_not_called()
        self.closest.side_effect = RuntimeError("distance unavailable")
        self.assertEqual(self.sample([])["stage"], "ClosestDistance")

    def test_reject_off_face_or_closer_opposite_face(self):
        for own, other in ((.01, .2), (0, .15), (0, .25)):
            with mock.patch.object(gap, "sample_faces", side_effect=[
                    [dict(distance_mm=0), dict(distance_mm=.2)],
                    [dict(distance_mm=own), dict(distance_mm=other)]]):
                row = self.sample([])
            self.assertEqual(row["state"], "unknown")
            self.assertEqual(row["stage"], "moving")
            self.assertEqual(row["native"]["gap_mm"], .2)
            self.assertIsNone(row["distance_mm"])

    def test_fixed_witness_without_follower_uses_only_assembly_placement(self):
        self.assertEqual(gap._unplace([5, -2, 26], LEGACY.final, None), [0., 0., 0.])

    def test_undo_rotation_after_translation(self):
        motion_params = dict(rotation_axis=[0, 0, 1], pivot_mm=[5, -2, 26],
                             translation_mm=[2, 0, 0], angle_deg=90)
        point = gap._unplace([5, -5, 30], LEGACY.final, motion_params)
        for actual, expected in zip(point, [2, 3, 4]):
            self.assertAlmostEqual(actual, expected)

    def test_invalid_gap_mode_or_offset_rejected(self):
        for enabled, offset in ((False, -1001), (1, 0), (True, True), (True, float("nan")), (True, 1001)):
            with self.assertRaises(AssemblyTargetObservationError):
                motion.scan_gear_pair(None, None, None, [0], stamp=1, part_stamp=2, moving_part=None,
                                      moving_stamp=3, fixed_component="A", moving_component="B", driver=None,
                                      follower=None, observe_gap=enabled, follower_offset_mm=offset)
