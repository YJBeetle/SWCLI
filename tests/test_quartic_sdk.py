from pathlib import Path
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    from verify_quartic_sdk import samples, verify_faces


class QuarticSampleTests(unittest.TestCase):
    def test_six_batches(self):
        self.assertEqual(samples(.5, True)[0], [3.075, 15., 0.])
        self.assertEqual(samples(.5, False)[0], [3.2, 15., 0.])
        verify_faces(self.probe())

    def test_twelfth_uses_quartic_as_control(self):
        def query(points):
            t = points[0][1]/30
            old = points == samples(t, True)
            if not old:
                bend = t*(1-t)
                self.assertAlmostEqual(points[0][0], 2.7 + 2*bend*(1-.03*(4*bend)**5))
            return [dict(input_mm=p, body_index=0, face_index=i, tied_faces=1,
                         distance_mm=.08 if old else .005) for i, p in enumerate(points)]

        verify_faces(query, twelfth=True)

    def test_variable_uses_old_quartic_as_control(self):
        batches = []

        def query(points):
            batches.append(points)
            return [dict(input_mm=p, body_index=0, face_index=i, tied_faces=1,
                         distance_mm=.005 if len(batches) % 2 else .06) for i, p in enumerate(points)]

        verify_faces(query, variable=True)
        self.assertAlmostEqual(batches[0][0][0], 2.928515625)
        self.assertAlmostEqual(batches[2][0][0], 2.98125)
        self.assertEqual(batches[3], samples(.5, True))

    def probe(self, change=None):
        def closest(points):
            target = points == samples(points[0][1]/30, True)
            result = [dict(input_mm=p, body_index=0, face_index=i, tied_faces=1,
                           distance_mm=.005 if target else .06) for i, p in enumerate(points)]
            if change:
                change(result, target)
            return result
        return closest

    def test_partial_duplicate_or_unchanged_surface(self):
        for change in (lambda rows, target: rows.pop(),
                       lambda rows, target: rows[0].update(face_index=1),
                       lambda rows, target: rows[0].update(tied_faces=2),
                       lambda rows, target: rows[0].update(distance_mm=.005),
                       lambda rows, target: rows[0].update(distance_mm=.02)):
            with self.assertRaises(ValueError):
                verify_faces(self.probe(change))
