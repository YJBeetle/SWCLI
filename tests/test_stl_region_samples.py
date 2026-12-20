import math
import unittest

from swcli.stl_region_samples import sample_stl_regions
from swcli.stl_samples import StlMesh


def triangle(x, base, y=0):
    return ((x, y, 0), (x + base, y, 0), (x, y + 2, 0))


SMALL = triangle(0, 1)
LARGE = triangle(10, 9)
OTHER = triangle(-4, 2, 5)
MESH = StlMesh((SMALL, LARGE, OTHER), "mm")


class StlRegionSamplesTests(unittest.TestCase):
    def test_stratified_area_weight_and_source_triangle_points(self):
        report = sample_stl_regions(MESH, triangle_regions={0: "flank", 1: "flank", 2: "tip"},
                                    samples_per_region={"flank": 100, "tip": 3}, seed=552)
        flank = report["flank"]
        self.assertEqual(flank["sample_count"], 100)
        self.assertEqual(sum(row["source_triangle_id"] == 0 for row in flank["samples"]), 10)
        self.assertEqual((flank["triangle_count"], flank["covered_triangle_count"]), (2, 2))
        self.assertEqual((flank["total_area_mm2"], flank["covered_triangle_area_fraction"]), (10, 1))
        self.assertEqual(report["tip"]["sample_count"], 3)
        for section in report.values():
            for row in section["samples"]:
                a, b, c = MESH.triangles_mm[row["source_triangle_id"]]
                x, y, z = row["source_mm"]
                u, v = (x - a[0]) / (b[0] - a[0]), (y - a[1]) / (c[1] - a[1])
                self.assertGreaterEqual(min(u, v), 0)
                self.assertLessEqual(u + v, 1 + 1e-12)
                self.assertEqual(z, 0)

    def test_repeatable_seed_and_exact_partial_coverage(self):
        mapping = {0: "part", 1: "part", 2: "part"}
        first = sample_stl_regions(MESH, triangle_regions=mapping, samples_per_region={"part": 1}, seed=4)
        self.assertEqual(first, sample_stl_regions(MESH, triangle_regions=dict(reversed(list(mapping.items()))),
                                                  samples_per_region={"part": 1}, seed=4))
        self.assertNotEqual(first, sample_stl_regions(MESH, triangle_regions=mapping,
                                                     samples_per_region={"part": 1}, seed=5))
        report = first["part"]
        triangle_id = report["samples"][0]["source_triangle_id"]
        expected_area = (1, 9, 2)[triangle_id]
        self.assertEqual((report["covered_triangle_count"], report["uncovered_triangle_count"]), (1, 2))
        self.assertEqual(report["covered_triangle_area_mm2"], expected_area)
        self.assertEqual(report["covered_triangle_area_fraction"], expected_area / 12)

    def test_invalid_metadata_or_degenerate_geometry_is_rejected(self):
        cases = [
            (MESH, {0: "a"}, {"a": 1}, 9, "triangle 1 requires"),
            (MESH, {0: "a", 1: "a", 2: "a"}, {"a": 1, "b": 1}, 9, "region 'b'"),
            (MESH, {True: "a"}, {"a": 1}, 9, "invalid STL triangle ID"),
            (MESH, {3: "a"}, {"a": 1}, 9, "invalid STL triangle ID"),
            (MESH, {0: "a"}, {"a": 0}, 9, "positive integer"),
            (MESH, {0: "a"}, {"a": True}, 9, "positive integer"),
            (MESH, {0: "a"}, {"a": 1}, False, "seed must"),
            (StlMesh(((SMALL[0],) * 3,), "mm"), {0: "a"}, {"a": 1}, 9, "invalid or zero area"),
            (StlMesh((((math.inf, 0, 0), *SMALL[1:]),), "mm"), {0: "a"}, {"a": 1}, 9, "finite"),
        ]
        for mesh, regions, budget, seed, error in cases:
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                sample_stl_regions(mesh, triangle_regions=regions, samples_per_region=budget, seed=seed)
