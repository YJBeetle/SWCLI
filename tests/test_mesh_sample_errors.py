import math
import unittest

from swcli.mesh_sample_errors import summarize_mesh_sample_errors


def forward(distance, triangle=0, status="within"):
    return {
        "source_triangle_id": triangle, "target_face_id": "e-target",
        "source_mm": [0, 0, 0], "target_mm": [distance, 0, 0],
        "distance_mm": distance, "status": status,
    }


class MeshSampleErrorsTests(unittest.TestCase):
    def summarize(self, forward, reverse=()):
        return summarize_mesh_sample_errors(
            mesh_to_brep=forward, brep_to_mesh=reverse,
            triangle_regions={0: "flank", 1: "tip"}, face_regions={"e-source": "flank", "e-other": "root"},
            coordinate_system="part-model",
        )

    def test_independent_directions_and_partial_regions(self):
        reverse = [{
            "source_face_id": "e-source", "target_triangle_id": 1,
            "source_mm": [1, 0, 0], "target_mm": [4, 0, 0],
            "distance_mm": 3, "status": "exceeded",
        }]
        result = self.summarize([
            forward(1), forward(2, status="exceeded"),
            forward(50, status="outside-limit"), {"source_triangle_id": 1, "status": "no-match"},
        ], reverse)
        self.assertEqual((result["units"], result["coordinate_system"]), ("mm", "part-model"))
        flank = result["mesh_to_brep"]["flank"]
        self.assertEqual((flank["sample_count"], flank["matched_count"], flank["unmatched_count"]), (3, 2, 1))
        self.assertEqual(flank["unmatched_by_status"], {"outside-limit": 1})
        self.assertEqual(flank["rms_mm"], math.sqrt(2.5))
        self.assertEqual((flank["p95_mm"], flank["max_mm"]), (2, 2))
        self.assertEqual(flank["peak"], {
            "sample_index": 1, "source_triangle_id": 0, "target_face_id": "e-target",
            "source_mm": [0, 0, 0], "target_mm": [2, 0, 0], "distance_mm": 2,
        })
        self.assertNotIn("peak", result["mesh_to_brep"]["tip"])
        self.assertEqual(result["brep_to_mesh"]["root"]["sample_count"], 0)
        self.assertEqual(result["brep_to_mesh"]["flank"]["peak"]["target_triangle_id"], 1)
        self.assertEqual(result["brep_to_mesh"]["flank"]["rms_mm"], 3)

    def test_nearest_rank_p95_and_first_peak_on_tie(self):
        rows = [forward(3)] + [forward(1)] * 18 + [forward(2), forward(3)]
        result = self.summarize(iter(rows))["mesh_to_brep"]["flank"]
        self.assertEqual(result["max_mm"], 3)
        self.assertEqual(result["p95_mm"], 3)
        self.assertEqual(result["peak"]["sample_index"], 0)
        result = self.summarize(rows[:-1])["mesh_to_brep"]["flank"]
        self.assertEqual(result["p95_mm"], 2)

    def test_rejects_inconsistent_correspondences(self):
        cases = [
            (forward(1, triangle=4), "mapped source_triangle_id"),
            (forward(1, triangle=False), "mapped source_triangle_id"),
            (dict(forward(1), target_face_id=None), "requires target_face_id"),
            (dict(forward(1), distance_mm=2), "inconsistent distance_mm"),
            (dict(forward(1), target_mm=[0, False, 0]), "finite coordinates"),
            (dict(forward(1), status="unknown"), "unsupported correspondence status"),
        ]
        for row, error in cases:
            with self.subTest(row=row), self.assertRaisesRegex(ValueError, error):
                self.summarize([row])
