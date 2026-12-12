"""Analytic positive-Z polygon extrusion estimates, independent of native APIs."""

from copy import deepcopy
import math
import unittest

from swcli._model_metrics import polygon_boss


ELL = [(-10, -5), (10, -5), (10, 0), (-5, 0), (-5, 10), (-10, 10)]


def vertices(points):
    return [dict(x=x, y=y) for x, y in points]


class PolygonMetricsTests(unittest.TestCase):
    def test_concave_ell_both_windings_all_start_points(self):
        # The original ell consists of a 20x5 base and a 5x10 upright.
        for cycle in (ELL, ELL[::-1]):
            for start in range(len(cycle)):
                loop = vertices(cycle[start:] + cycle[:start])
                original = deepcopy(loop)
                result = polygon_boss(plane="front", vertices_mm=loop, depth_mm=10)
                self.assertEqual(loop, original)
                self.assertEqual(result, {
                    "section_area_mm2": 150, "volume_mm3": 1500, "surface_area_mm2": 1000,
                    "centroid_mm": dict(x=-2.5, y=0, z=5),
                })

    def test_translated_triangle_with_fractional_depth(self):
        origin = 100_000_000
        loop = vertices([(origin, 1), (origin, 5), (origin + 3, 1)])
        result = polygon_boss(plane="front", vertices_mm=loop, depth_mm=2.5)
        self.assertEqual(result["section_area_mm2"], 6)
        self.assertEqual(result["volume_mm3"], 15)
        self.assertEqual(result["surface_area_mm2"], 42)
        self.assertEqual(result["centroid_mm"]["x"], origin + 1)
        self.assertAlmostEqual(result["centroid_mm"]["y"], 7 / 3)
        self.assertEqual(result["centroid_mm"]["z"], 1.25)

    def test_bad_contours_are_not_repaired(self):
        for points in (ELL[:2], ELL + ELL[:1], ELL * 11, [(0, 0), (3, 3), (0, 3), (3, 0)],
                       [(0, 0), (1, 0), (2, 0)], [(0, 0), (1, 0), (0, 1e-6)],
                       [(0, 0), (1, 0), (0, math.inf)]):
            with self.subTest(points=points), self.assertRaises(ValueError):
                polygon_boss(plane="front", vertices_mm=vertices(points), depth_mm=10)

    def test_only_front_and_resolvable_positive_depth(self):
        loop = vertices(ELL)
        with self.assertRaises(ValueError):
            polygon_boss(plane="top", vertices_mm=loop, depth_mm=10)
        for depth in (None, "10", True, -1, 0, 2e-6, math.nan, math.inf, math.nextafter(1e6, math.inf), 10**400):
            with self.subTest(depth=depth), self.assertRaises(ValueError):
                polygon_boss(plane="front", vertices_mm=loop, depth_mm=depth)
        self.assertEqual(polygon_boss(plane="front", vertices_mm=loop, depth_mm=1e6)["volume_mm3"], 150e6)
