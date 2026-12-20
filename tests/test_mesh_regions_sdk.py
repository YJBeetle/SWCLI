import math
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    from verify_mesh_regions_sdk import compare


def query(points):
    rows = []
    for p in points:
        x, y, z = p
        r = math.hypot(x+4, y-3)
        delta = (20-r-z)/2 if z > 10 else 10-r
        dst = [x + delta*(x+4)/r, y + delta*(y-3)/r, z + (delta if z > 10 else 0)]
        rows.append(dict(input_mm=p, point_mm=dst, body_index=0, tied_faces=1,
                         face_index=3 if z > 10 else 1, distance_mm=math.dist(p, dst)))
    return dict(samples=rows, candidates=[dict(face_index=3, face_id="bevel"), dict(face_index=1, face_id="wall")])


class RegionsTests(unittest.TestCase):
    def test_two_regions(self):
        report, control = compare(query, {"bevel": "bevel", "wall": "wall"})
        self.assertEqual(report["mesh_to_brep"]["wall"]["matched_count"], 8)
        self.assertNotIn("rms_mm", control["brep_to_mesh"]["bevel"])

    def test_refuse_tie(self):
        def tied(points):
            result = query(points)
            result["samples"][0]["tied_faces"] = 2
            return result
        with self.assertRaises(ValueError):
            compare(tied, {"bevel": "bevel", "wall": "wall"})
