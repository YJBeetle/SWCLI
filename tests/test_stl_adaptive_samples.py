import math
import unittest

from swcli.stl_adaptive_samples import refine_stl_regions
from swcli.stl_samples import StlMesh


MESH = StlMesh((
    ((0, 0, 0), (1, 0, 0), (0, 1, 0)),
    ((0, 1, 0), (1, 0, 0), (1, 1, 0)),
    ((0, 0, 0), (1, 0, 0), (0, -1, 0)),
    ((9, 9, 0), (10, 9, 0), (9, 10, 0)),
    ((0, 0, 0), (-1, 0, 0), (0, -2, 0)),
), "mm")
REGIONS = {0: "flank", 1: "flank", 2: "other", 3: "flank", 4: "flank"}


class StlAdaptiveSamplesTests(unittest.TestCase):
    def refine(self, distances, budgets, seed=7, regions=REGIONS):
        return refine_stl_regions(MESH, triangle_regions=regions, deviations_mm=distances,
                                  samples_per_region=budgets, seed=seed)

    def test_peak_neighbor_and_next_measured_under_budget(self):
        result = self.refine({0: 0.8, 3: 0.3, 2: 2}, {"flank": 4, "other": 1})
        rows = result["flank"]["samples"]
        self.assertEqual([row["source_triangle_id"] for row in rows], [0, 1, 3, 0])
        self.assertEqual([row["reason"] for row in rows], ["measured", "edge-neighbor", "measured", "measured"])
        self.assertEqual((rows[1]["anchor_triangle_id"], rows[1]["anchor_deviation_mm"]), (0, 0.8))
        self.assertEqual(result["flank"]["sampled_triangle_count"], 3)
        self.assertEqual(result["other"]["samples"][0]["source_triangle_id"], 2)
        x, y, z = rows[1]["source_mm"]
        self.assertTrue(0 <= x <= 1 and 0 <= y <= 1 and x + y >= 1 and z == 0)
        self.assertEqual(self.refine({3: 1, 0: 1}, {"flank": 1})["flank"]["samples"][0]["source_triangle_id"], 0)

    def test_seed_is_reproducible_and_region_independent(self):
        one = self.refine({0: 1, 3: 2}, {"flank": 4})
        both = self.refine({3: 2, 2: 1, 0: 1}, {"other": 3, "flank": 4},
                           regions=dict(reversed(list(REGIONS.items()))))
        self.assertEqual(one["flank"], both["flank"])
        self.assertNotEqual(one, self.refine({0: 1, 3: 2}, {"flank": 4}, seed=8))

    def test_invalid_inputs_are_rejected(self):
        cases = [
            ({0: 1}, {"other": 1}, REGIONS, "measured deviation"),
            ({0: 1}, {"flank": 0}, REGIONS, "positive integer"),
            ({False: 1}, {"flank": 1}, REGIONS, "invalid STL triangle ID"),
            ({0: math.nan}, {"flank": 1}, REGIONS, "finite deviation"),
            ({0: -1}, {"flank": 1}, REGIONS, "finite deviation"),
            ({0: 1}, {"flank": 1}, {0: "flank"}, "triangle 1 requires"),
        ]
        for distances, budgets, regions, error in cases:
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                self.refine(distances, budgets, regions=regions)
