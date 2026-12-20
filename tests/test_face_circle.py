import copy
import unittest

from swcli.face_circle import prepare_face_circle


class FaceCircleTests(unittest.TestCase):
    def setUp(self):
        self.request = {
            "surface": {
                "available": True,
                "coordinate_system": "part-model",
                "boundary": "untrimmed-surface",
                "plane": {"point_mm": [10, 0, 0], "outward_normal": [-1, 0, 0]},
            },
            "loops": [self.loop(outer=True, radius=12)],
            "center_mm": [10, 7, 11],
            "radius_mm": 5,
            "model_to_sketch": [0, 0, 1, 1, 0, 0, 0, 1, 0, -.002, -.003, -.010, 1, 0, 0, 0],
            "sketch_to_model": [0, 1, 0, 0, 0, 1, 1, 0, 0, .010, .002, .003, 1, 0, 0, 0],
        }

    def loop(self, *, outer, radius):
        return {
            "outer": outer,
            "full_circle_verified": True,
            "edge": {
                "kind": "edge",
                "curve_kind": "circle",
                "curve_geometry": {
                    "available": True,
                    "coordinate_system": "part-model",
                    "boundary": "untrimmed-curve",
                    "circle": {
                        "center_mm": [10, 7, 11],
                        "axis_direction": [1, 0, 0],
                        "radius_mm": radius,
                    },
                },
            },
        }

    def test_translated_non_front_disk(self):
        result = prepare_face_circle(**self.request)
        for actual, expected in zip(result["center_sketch_mm"], (5, 8, 0)):
            self.assertAlmostEqual(actual, expected)
        for actual, expected in zip(result["center_sketch_m"], (.005, .008, 0)):
            self.assertAlmostEqual(actual, expected)
        self.assertEqual(result["radius_m"], .005)
        self.assertEqual(result["radius_mm"], 5)

    def test_annulus_accepts_circumference_with_center_in_hole(self):
        self.request["loops"].insert(0, self.loop(outer=False, radius=3))
        self.assertEqual(prepare_face_circle(**self.request)["radius_mm"], 5)
        for tangent_or_outside_radius in (2, 3, 12, 13):
            with self.subTest(radius=tangent_or_outside_radius), self.assertRaisesRegex(ValueError, "clearance"):
                prepare_face_circle(**{**self.request, "radius_mm": tangent_or_outside_radius})

    def test_missing_loop_role_or_full_circle_proof(self):
        loop = self.request["loops"][0]
        for alternate in ({**loop, "full_circle_verified": False}, {**loop, "outer": 1}):
            with self.subTest(loop=alternate), self.assertRaises(ValueError):
                prepare_face_circle(**{**self.request, "loops": [alternate]})
        with self.assertRaisesRegex(ValueError, "duplicate"):
            prepare_face_circle(**{**self.request, "loops": [loop, loop]})

    def test_distinct_centers_and_tilted_boundaries_are_rejected(self):
        for key, value in (("center_mm", [10, 7, 11.01]), ("axis_direction", [0, 0, 1])):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "coplanar and concentric"):
                inner = self.loop(outer=False, radius=3)
                inner["edge"]["curve_geometry"]["circle"][key] = value
                prepare_face_circle(**{**self.request, "loops": [*self.request["loops"], inner]})

    def test_center_must_be_on_face_plane(self):
        with self.assertRaisesRegex(ValueError, "outside the support plane"):
            prepare_face_circle(**{**self.request, "center_mm": [10.001, 7, 11]})

    def test_frame_pair_must_match_beyond_center(self):
        request = copy.deepcopy(self.request)
        # Rotate the reverse frame 180 degrees in sketch XY about the same center.
        reverse = request["sketch_to_model"]
        reverse[:6] = [0, -1, 0, 0, 0, -1]
        reverse[10:12] = [.012, .019]
        with self.assertRaisesRegex(ValueError, "round-trip"):
            prepare_face_circle(**request)

    def test_invalid_frame_scale_and_translation_units(self):
        for index, value, message in ((12, 2, "rigid"), (11, -10, "sketch XY plane")):
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, message):
                request = copy.deepcopy(self.request)
                request["model_to_sketch"][index] = value
                prepare_face_circle(**request)

    def test_nonfinite_and_boolean_geometry_rejected(self):
        for radius in (float("nan"), float("inf"), False, 10**400):
            with self.subTest(radius=radius), self.assertRaises(ValueError):
                prepare_face_circle(**{**self.request, "radius_mm": radius})
