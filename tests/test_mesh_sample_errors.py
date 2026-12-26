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


class RegionalCorrespondenceTests(unittest.TestCase):
    def summarize(self, forward, reverse, **options):
        return summarize_mesh_sample_errors(
            mesh_to_brep=forward, brep_to_mesh=reverse,
            triangle_regions={0: "cylinder", 1: "chamfer"},
            face_regions={"e-main": "cylinder", "e-bevel": "chamfer"},
            coordinate_system="part-model", **options,
        )

    def test_reclassified_rows_keep_region_evidence_and_never_become_matches(self):
        rows = [dict(forward(.2), target_face_id="e-bevel", status="cross-region"),
                dict(forward(.4), target_face_id="e-missing", status="target-region-unmapped")]
        for strict in (False, True):
            stats = self.summarize(rows, [], require_same_region=strict)["mesh_to_brep"]["cylinder"]
            self.assertEqual(stats["unmatched_by_status"], {"cross-region": 1, "target-region-unmapped": 1})
            self.assertEqual([r["target_region"] for r in stats["region_mismatches"]], ["chamfer", None])
            self.assertEqual(stats["matched_count"], 0)
            self.assertNotIn("rms_mm", stats)
            for row in (dict(rows[0], target_face_id="e-main"), dict(rows[0], target_ties=2),
                        dict(rows[1], target_face_id="e-bevel"), dict(rows[0], distance_mm=0),
                        dict(rows[0], target_face_id=None)):
                with self.subTest(strict=strict, row=row), self.assertRaises(ValueError):
                    self.summarize([row], [], require_same_region=strict)

    def test_cross_region_in_both_directions_and_default_compatibility(self):
        rows = [dict(forward(0.5), target_face_id="e-main"),
                dict(forward(1), target_face_id="e-bevel"),
                dict(forward(2), target_face_id="e-missing")]
        reverse = [{"source_face_id": "e-bevel", "target_triangle_id": 0,
                    "source_mm": [0, 0, 0], "target_mm": [0, 0, 0],
                    "distance_mm": 0, "status": "within"}]
        default = self.summarize(rows, reverse)
        self.assertEqual(default, self.summarize(rows, reverse, require_same_region=False))
        self.assertEqual(default["mesh_to_brep"]["cylinder"]["matched_count"], 3)
        self.assertEqual(default["brep_to_mesh"]["chamfer"]["matched_count"], 1)
        strict = self.summarize(rows, reverse, require_same_region=True)
        cylinder = strict["mesh_to_brep"]["cylinder"]
        self.assertEqual(cylinder["peak"]["sample_index"], 0)
        self.assertEqual(cylinder["rms_mm"], 0.5)
        self.assertEqual(cylinder["unmatched_by_status"], {"cross-region": 1, "target-region-unmapped": 1})
        self.assertEqual(cylinder["region_mismatches"], [
            {"sample_index": 1, "source_triangle_id": 0, "target_face_id": "e-bevel",
             "target_region": "chamfer", "status": "cross-region"},
            {"sample_index": 2, "source_triangle_id": 0, "target_face_id": "e-missing",
             "target_region": None, "status": "target-region-unmapped"},
        ])
        chamfer = strict["brep_to_mesh"]["chamfer"]
        self.assertEqual(chamfer["unmatched_by_status"], {"cross-region": 1})
        self.assertEqual(chamfer["region_mismatches"][0]["target_triangle_id"], 0)
        self.assertNotIn("peak", chamfer)

    def test_ties_take_precedence_and_report_legacy_unmatched_statuses(self):
        rows = [dict(forward(0), target_ties=2, target_face_id="e-bevel"),
                dict(forward(0), source_ties=2, target_face_id="e-main"),
                {"source_triangle_id": 0, "status": "ambiguous"},
                {"source_triangle_id": 0, "status": "outside-limit"}]
        cylinder = self.summarize(rows, (), require_same_region=True)["mesh_to_brep"]["cylinder"]
        self.assertEqual(cylinder["matched_count"], 0)
        self.assertEqual(cylinder["unmatched_by_status"], {"ambiguous": 3, "outside-limit": 1})
        self.assertNotIn("region_mismatches", cylinder)

    def test_invalid_tie_counts_and_missing_source_mapping_still_reject(self):
        with self.assertRaisesRegex(ValueError, "requires a mapped source_triangle_id"):
            self.summarize([forward(0, triangle=2)], (), require_same_region=True)
        for invalid in (0, -1, False, "1", None):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "invalid target_ties"):
                self.summarize([dict(forward(0), target_ties=invalid)], (), require_same_region=True)
