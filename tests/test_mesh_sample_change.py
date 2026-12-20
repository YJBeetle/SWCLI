import unittest

from swcli.mesh_sample_change import compare_mesh_sample_rounds


def row(triangle, x, distance=0, status="within"):
    return {"source_triangle_id": triangle, "source_mm": [x, 0, 0],
            "distance_mm": distance, "status": status}


class MeshSampleChangeTests(unittest.TestCase):
    def compare(self, baseline, current, **options):
        return compare_mesh_sample_rounds(
            baseline=baseline, current=current, triangle_regions={0: "flank", 1: "tip", 2: "unprotected"},
            protected_tolerances_mm={"flank": 0.5, "tip": 1}, **options,
        )

    def test_detects_new_exceedance_deterioration_and_stable_peak_positions(self):
        baseline = [row(0, 0, 0.4), row(0, 1, 0), row(1, 2, 0.1)]
        current = [row(1, 2, 0.2), row(0, 1, 0.4), row(0, 0, 0.6, "exceeded")]
        report = self.compare(baseline, current, deterioration_mm=0.2)
        flank = report["flank"]
        self.assertEqual(flank["status"], "failed")
        self.assertEqual(flank["comparable_count"], 2)
        self.assertEqual([point["source_mm"] for point in flank["newly_exceeded"]], [[0, 0, 0]])
        self.assertEqual([point["source_mm"] for point in flank["deteriorated"]], [[1, 0, 0]])
        self.assertEqual(flank["current_peak"]["source_mm"], [0, 0, 0])
        self.assertEqual(flank["delta_peak"]["source_mm"], [1, 0, 0])
        self.assertEqual(report["tip"]["status"], "passed")

    def test_same_triangle_different_coordinate_is_never_compared(self):
        result = self.compare([row(0, 0, 0)], [row(0, 0.001, 0.7)])["flank"]
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["comparable_count"], 0)
        self.assertEqual(result["disappeared"], [{"source_triangle_id": 0, "source_mm": [0, 0, 0]}])
        self.assertEqual(result["added"], [{"source_triangle_id": 0, "source_mm": [0.001, 0, 0]}])
        self.assertNotIn("current_peak", result)
        self.assertEqual(result["newly_exceeded"], [])

    def test_unmatched_and_new_locations_are_distinct(self):
        before = [row(0, 1, status="ambiguous"), row(1, 5, 0.2), row(1, 6, 1.5)]
        after = [row(0, 1), row(0, 2), row(1, 5, status="cross-region"), row(1, 6, 1.5)]
        result = self.compare(before, after)
        self.assertEqual(result["flank"]["status"], "incomplete")
        self.assertEqual(result["flank"]["unmatched"][0]["baseline_status"], "ambiguous")
        self.assertEqual(result["tip"]["status"], "failed")
        self.assertEqual(result["tip"]["unmatched"][0]["current_status"], "cross-region")
        self.assertEqual(result["tip"]["newly_exceeded"], [])

    def test_duplicate_invalid_and_empty_protected_measurements(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.compare([row(0, 1), row(0, 1)], [])
        with self.assertRaisesRegex(ValueError, "mapped source_triangle_id"):
            self.compare([], [row(3, 1)])
        with self.assertRaisesRegex(ValueError, "distance_mm"):
            self.compare([], [row(0, 1, float("nan"))])
        self.assertEqual(self.compare([], [])["flank"]["status"], "incomplete")
