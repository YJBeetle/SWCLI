import math
import unittest

from swcli.stl_registration import StlRegistration
from swcli.stl_samples import StlMesh
import test_stl_samples

IDENTITY = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
Z90 = ((0, -1, 0), (1, 0, 0), (0, 0, 1))


class StlRegistrationTests(unittest.TestCase):
    def test_round_trip_and_input_snapshot(self):
        rotation = [list(row) for row in Z90]
        translation = [4, 5, 6]
        registration = StlRegistration(rotation, translation)
        rotation[0][0] = 1
        translation[0] = -1
        model = registration.to_model_mm((1, 2, 3))
        self.assertEqual(model, (2, 6, 9))
        self.assertEqual(registration.to_stl_mm(model), (1, 2, 3))
        cosine, sine = math.cos(1), math.sin(1)
        oblique = StlRegistration(((cosine, -sine, 0), (sine, cosine, 0), (0, 0, 1)), (5, 5, 5))
        for actual, expected in zip(oblique.to_stl_mm(oblique.to_model_mm((1, 2, 3))), (1, 2, 3)):
            self.assertAlmostEqual(actual, expected)

    def test_transformed_mesh_keeps_unit_provenance_order_and_hits(self):
        mesh = test_stl_samples.StlSamplesTests().read(test_stl_samples.binary(
            ((0, 0, 0), (1, 0, 0), (0, 1, 0)),
            ((2, 0, 0), (3, 0, 0), (2, 1, 0)),
        ), unit="in")
        registration = StlRegistration(Z90, (10, 20, 30))
        source_hit = mesh.closest_triangle((55, 2, 5))
        transformed = registration.transform_mesh(mesh)
        hit = transformed.closest_triangle(registration.to_model_mm((55, 2, 5)))
        self.assertEqual((transformed.input_unit, hit.triangle_id), ("in", 1))
        self.assertEqual((hit.triangle_id, hit.point_mm, hit.distance_mm),
                         (source_hit.triangle_id, registration.to_model_mm(source_hit.point_mm), 5))
        self.assertEqual(mesh.triangles_mm[0][0], (0, 0, 0))
        self.assertEqual(transformed.triangles_mm[0][0], (10, 20, 30))

    def test_invalid_registration_and_points(self):
        for rotation in [
            ((-1, 0, 0), (0, 1, 0), (0, 0, 1)),
            ((1, 0, 0), (0, 2, 0), (0, 0, 1)),
            ((1, 0, 0), (1, 1, 0), (0, 0, 1)),
            ((True, 0, 0), (0, 1, 0), (0, 0, 1)), ((1, 0, 0),),
            ((math.nan, 0, 0), (0, 1, 0), (0, 0, 1)),
        ]:
            with self.subTest(rotation=rotation), self.assertRaises(ValueError):
                StlRegistration(rotation, (0, 0, 0))
        for point in [(False, 0, 0), ("1", 0, 0), (math.inf, 0, 0), (1e10, 0, 0), (1, 2)]:
            with self.subTest(point=point), self.assertRaises(ValueError):
                StlRegistration(IDENTITY, point)
            with self.assertRaises(ValueError):
                StlRegistration(IDENTITY, (0, 0, 0)).to_stl_mm(point)

    def test_rejects_out_of_range_and_collapsed_transformed_facets(self):
        registration = StlRegistration(IDENTITY, (1e9, 1e9, 0))
        with self.assertRaises(ValueError):
            registration.to_model_mm((0.1, 0, 0))
        with self.assertRaisesRegex(ValueError, "triangle 0 became degenerate"):
            registration.transform_mesh(StlMesh((((0, 0, 0), (-1e-10, 0, 0), (0, -1e-10, 0)),), "mm"))
