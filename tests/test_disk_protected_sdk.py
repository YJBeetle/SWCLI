import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "ci"))

from verify_disk_protected_sdk import BUDGET, IDENTITY, StlRegistration, WrongRegion, compare, measure


REGIONS = {name: name for name in ("bottom", "top", "wall", "lower", "upper")}


def query(points):
    names = tuple(REGIONS)
    rows = []
    for point in points:
        x, y, z = point
        height = 0 if z < 6 else 12
        target = [x, y, height]
        rows.append(dict(body_index=0, input_mm=point, face_index=names.index("top" if height else "bottom"),
                         point_mm=target, distance_mm=math.dist(point, target), tied_faces=1))
    return dict(candidates=[dict(face_index=index, face_id=name) for index, name in enumerate(names)], samples=rows)


class DiskProtectedSdkTests(unittest.TestCase):
    def test_detects_known_translation_using_fixed_sample_keys(self):
        samples = {name: [dict(source_triangle_id=triangle_id, source_mm=[i / 10, 3, z])
                          for i in range(BUDGET)] for name, z, triangle_id in (("bottom", 0, 0), ("top", 12, 1))}
        result = compare(samples, {0: "bottom", 1: "top"}, REGIONS, query)
        self.assertEqual(result["rejected"], {"expected_region": "top", "actual_region": "bottom",
                                              "classification": "cross-region"})
        for baseline, current in zip(result["baseline"], result["current"]):
            self.assertEqual(baseline["source_mm"], current["source_mm"])
            self.assertEqual(baseline["query_mm"], baseline["source_mm"])
            self.assertAlmostEqual(current["query_mm"][2] - current["source_mm"][2], 0.1)
        for region in result["protection"].values():
            self.assertEqual(len(region["newly_exceeded"]), BUDGET)
            self.assertEqual(region["unmatched"], [])

    def test_rejects_wrong_region_ties_and_uncorrelated_points(self):
        sample = [{"source_triangle_id": 1, "source_mm": [0, 0, 12]}]
        with self.assertRaises(WrongRegion):
            measure(sample, "top", StlRegistration(IDENTITY, (0, 0, -12)), REGIONS, query)
        for change in ({"tied_faces": 2}, {"input_mm": [1, 2, 3]}, {"distance_mm": 42}):
            def bad_query(points):
                result = query(points)
                result["samples"][0].update(change)
                return result

            with self.subTest(change=change), self.assertRaises(ValueError):
                measure(sample, "top", StlRegistration(IDENTITY, (0, 0, 0)), REGIONS, bad_query)
