"""Synthetic counterexamples for the hub receipt replay."""
import math
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import check_hub_cross as replay


class HubTests(unittest.TestCase):
    def test_missing_wall_or_projected_point_on_wrong_surface(self):
        samples = [dict(input_mm=[x, y, 5.5], point_mm=[2.75, y, 5.5], distance_mm=2.75-x)
                   for x in (2, 2.75) for y in (-5, -2, 4, 7)]
        replay.check_samples(samples)
        with self.assertRaises(ValueError):
            replay.check_samples(samples[:-1])
        samples[0]["point_mm"][0] = 3
        with self.assertRaises(ValueError):
            replay.check_samples(samples)

    def test_transverse_axis_cannot_move_or_rotate(self):
        faces = [dict(surface_kind="plane", surface_geometry=dict(
            plane=dict(point_mm=[2, 1, z], outward_normal=[0, 0, 1]))) for z in (10, 8, 3, 0)]
        for radius in (8, 1.5, 3, 3, .75, .75):
            c = dict(radius_mm=radius, axis_point_mm=[2, 1, 5.5],
                     axis_direction=[0, 1, 0] if radius < 1 else [0, 0, 1])
            faces.append(dict(surface_kind="cylinder", surface_geometry=dict(cylinder=c)))
        replay.check_faces(faces, 2)
        c["axis_point_mm"][2] += .01
        with self.assertRaises(ValueError):
            replay.check_faces(faces, 2)
        c.update(axis_point_mm=[2, 1, 5.5], axis_direction=[0, 0, 1])
        with self.assertRaises(ValueError):
            replay.check_faces(faces, 2)

    def test_chamfer_preserves_other_rims_and_rejects_partial_arcs(self):
        rings = [(8, 0), (1.5, 8), (3, 8), (3, 10), (1.5, 3), (3, 3), (3, 0), (8, 8), (6, 10)]
        rows = [dict(curve_kind="circle", parameter_data=dict(u_min_native=0, u_max_native=math.tau),
                     curve_geometry=dict(circle=dict(center_mm=[2, 1, z], radius_mm=r,
                                                     axis_direction=[0, 0, -1]))) for r, z in rings]
        top = [(8, 8), (6, 10)]
        replay.check_rims(rows[::-1], top)
        for wrong in (rows[1:], rows + rows[:1]):
            with self.assertRaises(ValueError):
                replay.check_rims(wrong, top)
        rows[-1]["parameter_data"]["u_max_native"] = math.pi
        with self.assertRaises(ValueError):
            replay.check_rims(rows, top)
