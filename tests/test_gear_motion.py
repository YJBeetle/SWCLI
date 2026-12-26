from dataclasses import replace
from types import SimpleNamespace
from unittest import TestCase, mock

from swcli.assembly_pose_profiles import ECCENTRIC, LEGACY
from swcli.gear_motion import LocalGear, gear_motion
from swcli.hosts import windows_assembly_motion as motion


# ECCENTRIC maps (x,y,z) to (1+x,17-z,23+y) mm, LEGACY to (5-y,-2+x,26+z).
# The transformed lines meet at (4, 7, 26), away from both supplied pivots.
DRIVER = LocalGear(20, (0, 0, 1), (3, 3, 4), 11)
FOLLOWER = LocalGear(30, (0, -1, 0), (9, 5, 0), -7)


class GearMotionTests(TestCase):
    def resolve(self, driver=DRIVER, follower=FOLLOWER, moving=ECCENTRIC.final):
        return gear_motion(driver=driver, follower=follower, moving_pose=moving, fixed_pose=LEGACY.final)

    def test_axis_direction_and_pivot_are_transformed_differently(self):
        self.assertEqual(self.resolve(), dict(
            rotation_axis=[0, -1, 0], pivot_mm=[4, 13, 26], phase_deg=11,
            follower=dict(follower_axis=[1, 0, 0], follower_pivot_mm=[0, 7, 26],
                          follower_phase_deg=-7, follower_ratio=-2/3)))

    def test_intersection_in_assembly_frame_required(self):
        with self.assertRaisesRegex(ValueError, "parallel"):
            self.resolve(replace(DRIVER, axis=(1, 0, 0)))
        with self.assertRaisesRegex(ValueError, "intersect"):
            self.resolve(replace(DRIVER, pivot_mm=(3, 3.001, 4)))
        with self.assertRaisesRegex(ValueError, "unit scale"):
            self.resolve(moving=(*ECCENTRIC.final[:12], 2, 0, 0, 0))

    def test_invalid_inputs(self):
        for change in [dict(teeth=True), dict(teeth=0), dict(teeth=20.5), dict(phase_deg=float('nan')),
                       dict(axis=(0, 0, 2)), dict(axis=(0, True, 0)), dict(pivot_mm=(1, 2)),
                       dict(pivot_mm=(0, 0, float('inf'))), dict(pivot_mm=(1000, 0, 0))]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.resolve(replace(DRIVER, **change))
        with self.assertRaisesRegex(ValueError, "ratio"):
            self.resolve(replace(DRIVER, teeth=101), replace(FOLLOWER, teeth=1))

    def run_scan(self, angles, divisions=1, driver=DRIVER, observe_gap=False, adaptive_depth=0, offset=0.):
        assembly, fixed, moving = object(), object(), object()
        states = {doc: dict(update_stamp=i, path=str(i)) for i, doc in enumerate((assembly, fixed, moving))}
        pair = [SimpleNamespace(native=object(), facts=dict(name=name, pose=matrix, reference_sha256=name,
                                                           state=dict(configuration="Default")))
                for name, matrix in (("large", LEGACY.final), ("small", ECCENTRIC.final))]
        app = SimpleNamespace(GetModeler=mock.Mock())
        self.rotations = []

        def observe(app, body, initial, params):
            self.rotations.append((body, params))

        def inputs(app, native, name, limit, *, pairwise_limit):
            doc = fixed if name == "large" else moving
            return dict(source=doc, state=states[doc], source_body=doc, source_faces=[])

        def intersections(modeler, large, small):
            # One synthetic hit at input 9 degrees, missed by sampling only 0 and 18.
            return [dict(volume_mm3=2.)] if self.rotations[-1][1]["angle_deg"] == 20 else []

        mass = dict(volume_mm3=10., centroid_mm=[4., 7., 26.])
        def read_mass(body, temporary):
            if temporary and body == "large":
                return dict(mass, centroid_mm=[4.+offset, 7., 26.])
            return mass

        with mock.patch.object(motion, "require_clean_readonly", side_effect=states.__getitem__), \
             mock.patch.object(motion.pose, "require_active_assembly"), \
             mock.patch.object(motion.pose.mates, "_require_idle_edit"), \
             mock.patch.object(motion.pose.mates, "same", side_effect=lambda app, a, b: a is b), \
             mock.patch.object(motion.pose, "_named_pair", return_value=pair), \
             mock.patch.object(motion.pose, "_component_inputs", side_effect=inputs), \
             mock.patch.object(motion.pose, "_check_refs"), \
             mock.patch.object(motion, "confirm_enumerated_solid_faces", return_value=[motion.BodyCensus(1, (object(),), ())]), \
             mock.patch.object(motion, "confirm_census"), \
             mock.patch.object(motion.volume, "_mass", side_effect=read_mass), \
             mock.patch.object(motion, "_placed", side_effect=lambda c, m, item: (item.facts["name"], m)), \
             mock.patch.object(motion, "_rotate", side_effect=observe), \
             mock.patch.object(motion.volume, "_intersections", side_effect=intersections):
            return motion.scan_gear_pair(app, assembly, fixed, angles, stamp=0, part_stamp=1, moving_part=moving,
                                         moving_stamp=2, fixed_component="large", moving_component="small",
                                         driver=driver, follower=FOLLOWER, transition_divisions=divisions,
                                         observe_gap=observe_gap, adaptive_depth=adaptive_depth,
                                         follower_offset_mm=offset)

    def test_host_applies_absolute_angles_and_refines_in_scan_order(self):
        result = self.run_scan([18, 9, 0], 3)
        self.assertEqual(result["driver_angles_deg"], [29, 26, 23, 20, 17, 14, 11])
        self.assertEqual(result["follower_angles_deg"], [-19, -17, -15, -13, -11, -9, -7])
        self.assertEqual(result["first_hit_index"], 3)
        self.assertEqual(result["gear_motion"]["driver_teeth"], 20)
        self.assertEqual(len(self.rotations), 14)
        for i, angle in enumerate([18, 9, 0, 15, 12, 6, 3]):
            large, small = self.rotations[2*i:2*i+2]
            self.assertEqual((large[0], large[1]["angle_deg"], large[1]["rotation_axis"]),
                             ("large", -7-2*angle/3, [1, 0, 0]))
            self.assertEqual((small[0], small[1]["angle_deg"], small[1]["rotation_axis"]),
                             ("small", 11+angle, [0, -1, 0]))

    def test_coarse_miss_and_unwrapped_ratio(self):
        result = self.run_scan([0, 18, 1080], 4)
        self.assertEqual(result["driver_angles_deg"], [11, 29, 1091])
        self.assertEqual(result["follower_angles_deg"], [-7, -19, -727])
        self.assertIsNone(result["first_hit_index"])
        self.assertEqual(result["added_sample_count"], 0)

    def test_skew_rejected_before_sampling(self):
        with self.assertRaisesRegex(ValueError, "intersect"):
            self.run_scan([0], driver=replace(DRIVER, pivot_mm=(3, 4, 4)))
        self.assertEqual(self.rotations, [])

    def test_gap_observations_follow_refined_scan_order(self):
        with mock.patch.object(motion, "_gap", side_effect=ValueError("missing points")) as query:
            result = self.run_scan([18, 9, 0], 2, observe_gap=True)
        rows = result["gap_observations"]
        self.assertEqual([r["angle_deg"] for r in rows], [18, 13.5, 9, 4.5, 0])
        self.assertEqual([r["state"] for r in rows], ["unknown", "unknown", "overlap", "unknown", "unknown"])
        self.assertEqual(query.call_count, 4)
        self.assertNotIn("min_gap_index", result)
        self.assertNotIn("gap_observations", self.run_scan([0, 9, 18]))

    def test_adaptive_sampling_keeps_gap_and_angles_aligned(self):
        with mock.patch.object(motion, "_gap", side_effect=ValueError("missing points")) as query:
            result = self.run_scan([18, 0], observe_gap=True, adaptive_depth=2)
        angles = [18, 13.5, 11.25, 9, 6.75, 4.5, 0]
        self.assertEqual([r["angle_deg"] for r in result["samples"]], angles)
        self.assertEqual([r["angle_deg"] for r in result["gap_observations"]], angles)
        self.assertEqual(result["driver_angles_deg"], [a + 11 for a in angles])
        self.assertEqual(result["follower_angles_deg"], [-7 - 2*a/3 for a in angles])
        self.assertEqual(query.call_count, 6)
        self.assertEqual(len(self.rotations), 14)

    def test_signed_offset_does_not_enable_distance_measurement(self):
        with mock.patch.object(motion, "_gap") as query:
            result = self.run_scan([0, 18], adaptive_depth=2, offset=-1.79)
        query.assert_not_called()
        self.assertNotIn("gap_observations", result)
        self.assertEqual(result["follower_offset_mm"], -1.79)
        for role, params in self.rotations:
            self.assertEqual(params["translation_mm"], [-1.79 if role == "large" else 0., 0., 0.])
