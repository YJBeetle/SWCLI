import math
import unittest

from scripts.ci.verify_stl_wall_sdk import compare


def radial(points):
    for point in points:
        x, y, z = point
        r = math.hypot(x+4, y-3)
        yield dict(input_mm=point, tied_faces=1, point_mm=[-4+10*(x+4)/r, 3+10*(y-3)/r, z],
                   distance_mm=abs(r-10))


class WallTests(unittest.TestCase):
    def test_refinement_and_offset(self):
        reports = [compare(lambda pts: list(radial(pts)), "disk", n, delta)
                   for n, delta in [(24, 0), (96, 0), (96, .1)]]
        for direction in ("mesh_to_brep", "brep_to_mesh"):
            coarse, fine, shifted = [r[direction]["wall"]["rms_mm"] for r in reports]
            self.assertTrue(fine < .01 < coarse < shifted and coarse > 15*fine)

    def test_registered_independent_samples(self):
        from swcli.stl_registration import StlRegistration
        rotation = ((1, 0, 0), (0, 0, -1), (0, 1, 0))
        registration = StlRegistration(rotation=rotation, translation_mm=(-4, 3, 2))
        batches = []

        def query(points):
            batches.append(points)
            return list(radial(points))

        for n, delta in [(24, 0), (96, 0), (96, .1)]:
            report = compare(query, "disk", n, delta, registration=registration)
            self.assertEqual(report["brep_to_mesh"]["wall"]["matched_count"], 12)
            self.assertEqual({p[2] for p in batches[-2]}, {6.})
            self.assertEqual({p[2] for p in batches[-1]}, {4.1})
        wrong = StlRegistration(rotation=rotation, translation_mm=(-4, 3.1, 2))
        with self.assertRaises(ValueError):
            compare(query, "disk", 24, 0, registration=wrong)

    def test_bad_correspondence(self):
        for query in (lambda pts: [], lambda pts: list(radial(pts))[::-1],
                      lambda pts: [dict(row, tied_faces=2) for row in radial(pts)]):
            with self.assertRaises(ValueError):
                compare(query, "disk", 24, 0)
