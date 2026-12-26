"""Analytic F17 geometry fakes exercise actual boundary/normal/identity checks."""
from contextlib import ExitStack
from copy import deepcopy
from itertools import permutations, product
import math
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from swcli.fillet_radius_contract import area, volume, expected_edges
from swcli.hosts import windows_fillet_geometry as geometry
from swcli.hosts.windows_feature_inspection import _FeatureError


class FilletGeometryTests(unittest.TestCase):
    def setUp(self):
        self.make_geometry(2)

    def make_geometry(self, radius, *, paired=False, first_corner=(1, 1), second_corner=(-1, -1)):
        self.first_corner = first_corner
        self.second_corner = second_corner
        self.paired = paired
        self.radius = radius
        center = [20 - radius, 15 - radius]
        self.app = NS(IsSame=lambda a, b: int(a is b))
        self.document = object()
        self.body = NS(GetMassProperties=lambda density: [
            0, 0, 0, volume(radius, paired=paired)/1e9, area(radius, paired=paired)/1e6])
        self.roles, self.face_rows, self.fb = {}, [], []
        for role, (normal, offset) in geometry.PLANES.items():
            surface = NS()
            face = NS(GetBody=self.body, GetSurface=surface, FaceInSurfaceSense=False)
            face.GetClosestPointOn = lambda x, y, z: [x, y, z, x, y]
            def evaluate(u, v, nu, nv, n=normal):
                # z set by the face's last closest-point observation below.
                return [u, v, self.sample_z, *n]
            surface.Evaluate = evaluate
            row = dict(surface_kind="plane", surface_geometry=dict(available=True, plane=dict(
                outward_normal=normal, point_mm=[v*offset for v in normal])))
            self.roles[role] = face
            self.face_rows.append(row)
            self.fb.append(NS(face=face, body=self.body))
        for role, (sx, sy) in (("round", first_corner), ("round-", second_corner)):
            if role == "round-" and not paired:
                continue
            surface = NS()
            face = NS(GetBody=self.body, GetSurface=surface, FaceInSurfaceSense=False)
            axis_point = [sx*center[0], sy*center[1], 0]
            surface.Evaluate = lambda u, v, a, b, axis=axis_point: [
                u, v, self.sample_z, (u*1000-axis[0])/radius, (v*1000-axis[1])/radius, 0]
            self.roles[role] = face
            self.face_rows.append(dict(surface_kind="cylinder", surface_geometry=dict(available=True,
                cylinder=dict(radius_mm=radius, axis_point_mm=axis_point, axis_direction=[0, 0, 1]))))
            self.fb.append(NS(face=face, body=self.body))
        for face in self.roles.values():
            def closest(x, y, z):
                self.sample_z = z
                return [x, y, z, x, y]
            face.GetClosestPointOn = closest
        self.vertices = {}
        self.edge_rows, self.eb = [], []
        for role, ends, adjacent, kind in expected_edges(
                radius, paired=paired, first_corner=first_corner, second_corner=second_corner):
            for end in ends:
                self.vertices.setdefault(tuple(end), NS(GetPoint=[v/1000 for v in end]))
            curve = dict(available=True)
            if kind == "line":
                delta = [b-a for a, b in zip(*ends)]
                length = math.hypot(*delta)
                curve["line"] = dict(root_point_mm=list(ends[0]), direction=[v/length for v in delta])
            else:
                sx, sy = second_corner if "round-" in adjacent else first_corner
                curve["circle"] = dict(center_mm=[sx*center[0], sy*center[1], ends[0][2]],
                                       radius_mm=radius, axis_direction=[0, 0, 1])
            row = dict(curve_kind=kind, parameter_data=dict(start_point_mm=list(ends[0]), end_point_mm=list(ends[1])),
                       curve_geometry=curve)
            edge = NS(GetBody=self.body, GetTwoAdjacentFaces2=[self.roles[r] for r in adjacent],
                      GetStartVertex=self.vertices[tuple(ends[0])], GetEndVertex=self.vertices[tuple(ends[1])],
                      GetClosestPointOn=lambda x, y, z: [x, y, z, 0, None])
            self.edge_rows.append(row)
            self.eb.append(NS(edge=edge, body=self.body))
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(geometry, "_single_body", return_value=self.body))
        self.faces = stack.enter_context(patch.object(geometry, "observe_part_faces_with_handles", return_value=(
            dict(ok=True, face_count=len(self.fb), faces=self.face_rows), self.fb)))
        self.edges = stack.enter_context(patch.object(geometry, "observe_part_edges_with_handles", return_value=(
            dict(ok=True, edge_count=len(self.eb), edges=self.edge_rows), self.eb)))
        self.state = stack.enter_context(patch.object(geometry, "_state", return_value=({"stamp": 1}, None, self.document)))

    def observe(self):
        return geometry.observe_fillet_geometry(self.app, self.document, self.radius, paired=self.paired,
                                                first_corner=self.first_corner, second_corner=self.second_corner)

    def test_paired_corners_at_source_and_target_radii(self):
        for radius, corner in product((2, 0.2, 0.17321, 3), ((-1, -1), (1, -1), (-1, 1))):
            with self.subTest(radius=radius, corner=corner):
                self.make_geometry(radius, paired=True, second_corner=corner)
                self.edge_rows.reverse()
                self.eb.reverse()
                self.face_rows.reverse()
                self.fb.reverse()
                observed = self.observe()
                self.assertEqual([observed[k + "_count"] for k in ("face", "edge", "vertex", "tangent_sample")],
                                 [8, 18, 12, 12])
                loss = 2 * (1 - math.pi/4) * radius**2
                self.assertAlmostEqual(observed["volume_mm3"], 12000 - 10*loss)
                self.assertAlmostEqual(observed["area_mm2"], 3800 - 2*loss - 10*(4-math.pi)*radius)
                with self.assertRaises(_FeatureError):
                    geometry.observe_fillet_geometry(self.app, self.document, radius)

    def test_all_ordered_pairs_have_exact_supports_and_reject_wrong_layouts(self):
        corners = tuple(product((-1, 1), repeat=2))
        for first, second in permutations(corners, 2):
            with self.subTest(first=first, second=second):
                self.make_geometry(2, paired=True, first_corner=first, second_corner=second)
                self.assertEqual(self.observe()["tangent_sample_count"], 12)
                self.fb.reverse()
                self.face_rows.reverse()
                proof, detected = geometry.observe_existing_pair(self.app, self.document, 2)
                self.assertEqual(frozenset((first, second)), detected)
                self.assertEqual(proof["edge_count"], 18)
                supports = []
                for role, (sx, sy) in (("round", first), ("round-", second)):
                    # Independently check both seams and their support faces.
                    seams = {}
                    for binding in self.eb:
                        adjacent = binding.edge.GetTwoAdjacentFaces2
                        if not any(face is self.roles[role] for face in adjacent):
                            continue
                        for plane in ("x+", "x-", "y+", "y-"):
                            if any(face is self.roles[plane] for face in adjacent):
                                seams[plane] = tuple(binding.edge.GetStartVertex.GetPoint)
                    self.assertEqual(seams, {
                        "x+" if sx > 0 else "x-": (sx*.020, sy*.013, 0),
                        "y+" if sy > 0 else "y-": (sx*.018, sy*.015, 0),
                    })
                    supports.append(set(seams))
                self.assertEqual(len(supports[0] & supports[1]), int(first[0] == second[0] or first[1] == second[1]))
                for wrong in set(corners) - {first, second}:
                    with self.assertRaisesRegex(_FeatureError, "cylinder"):
                        geometry.observe_fillet_geometry(self.app, self.document, 2, paired=True,
                                                         first_corner=wrong, second_corner=second)

    def test_invalid_first_corner_rejects_before_native_reads(self):
        for first in ((-1, -1), (True, 1), (1, 0), (-1,), [-1, 1], None):
            with self.subTest(first=first), self.assertRaisesRegex(_FeatureError, "corner"):
                geometry.observe_fillet_geometry(self.app, self.document, 2, paired=True, first_corner=first)
        with self.assertRaisesRegex(_FeatureError, "corner"):
            geometry.observe_fillet_geometry(self.app, self.document, 2, first_corner=(-1, 1))
        self.state.assert_not_called()

    def test_adjacent_rounds_share_exactly_one_support_and_trim_both_ends(self):
        for corner, support, ends in (((-1, 1), "y+", {(-18, 15, 0), (18, 15, 0)}),
                                      ((1, -1), "x+", {(20, -13, 0), (20, 13, 0)})):
            with self.subTest(corner=corner):
                self.make_geometry(2, paired=True, second_corner=corner)
                self.fb.reverse()
                self.face_rows.reverse()
                self.assertEqual(self.observe()["tangent_sample_count"], 12)
                shared = self.roles[support]
                edges = [b.edge for b in self.eb if any(f is shared for f in b.edge.GetTwoAdjacentFaces2)]
                self.assertEqual(len(edges), 4)
                for role in ("round", "round-"):
                    self.assertEqual(sum(any(f is self.roles[role] for f in edge.GetTwoAdjacentFaces2)
                                         for edge in edges), 1)
                bottom, = (edge for edge in edges if any(f is self.roles["z-"] for f in edge.GetTwoAdjacentFaces2))
                self.assertEqual({tuple(v*1000 for v in vertex.GetPoint)
                                  for vertex in (bottom.GetStartVertex, bottom.GetEndVertex)}, ends)
                with self.assertRaisesRegex(_FeatureError, "cylinder"):
                    geometry.observe_fillet_geometry(self.app, self.document, 2, paired=True)
                bottom.GetTwoAdjacentFaces2 = [self.roles[support[0]+"-"], self.roles["z-"]]
                with self.assertRaisesRegex(_FeatureError, "adjacency"):
                    self.observe()

    def test_invalid_second_corner_rejects_before_native_reads(self):
        for corner in ((1, 1), (-1, True), (0, 1), (1,), [1, -1], None):
            with self.subTest(corner=corner), self.assertRaisesRegex(_FeatureError, "corner"):
                geometry.observe_fillet_geometry(self.app, self.document, 2, paired=True, second_corner=corner)
        with self.assertRaisesRegex(_FeatureError, "corner"):
            geometry.observe_fillet_geometry(self.app, self.document, 2, second_corner=(-1, 1))
        self.state.assert_not_called()

    def test_paired_rejects_wrong_opposite_round_even_at_correct_volume(self):
        self.make_geometry(0.2, paired=True)
        cylinder = self.face_rows[-1]["surface_geometry"]["cylinder"]
        cylinder["radius_mm"] = 2
        with self.assertRaisesRegex(_FeatureError, "cylinder"):
            self.observe()
        cylinder["radius_mm"] = 0.2
        self.roles["round-"].FaceInSurfaceSense = True
        with self.assertRaisesRegex(_FeatureError, "normal"):
            self.observe()
        self.roles["round-"].FaceInSurfaceSense = False
        arc = next(binding.edge for row, binding in zip(self.edge_rows, self.eb)
                   if row["curve_kind"] == "circle" and row["curve_geometry"]["circle"]["center_mm"][0] < 0)
        arc.GetClosestPointOn = lambda x, y, z: [-x, -y, z, 0, None]
        with self.assertRaisesRegex(_FeatureError, "midpoint"):
            self.observe()
        arc.GetClosestPointOn = lambda x, y, z: [x, y, z, 0, None]
        arc.GetTwoAdjacentFaces2 = [self.roles["round"], self.roles["z-"]]
        with self.assertRaisesRegex(_FeatureError, "adjacency"):
            self.observe()

    def test_paired_rejects_split_vertex_or_duplicate_position(self):
        self.make_geometry(2, paired=True)
        edge = self.eb[-1].edge
        edge.GetStartVertex = deepcopy(edge.GetStartVertex)
        with self.assertRaisesRegex(_FeatureError, "split boundary vertex"):
            self.observe()
        edge.GetStartVertex = edge.GetEndVertex
        with self.assertRaisesRegex(_FeatureError, "vertex"):
            self.observe()

    def test_small_radii_verify_cylinder_arcs_tangency_and_mass(self):
        for radius in (0.1, 0.17321, 0.3):
            with self.subTest(radius=radius):
                self.make_geometry(radius)
                observed = self.observe()
                self.assertEqual(observed["radius_mm"], radius)
                self.assertEqual(observed["tangent_sample_count"], 6)
                self.assertAlmostEqual(observed["volume_mm3"], 12000 - 10 * (1 - math.pi / 4) * radius**2)
                arc = next(row for row in self.edge_rows if row["curve_kind"] == "circle")
                arc["curve_geometry"]["circle"]["radius_mm"] += 0.001
                with self.assertRaisesRegex(_FeatureError, "arc center/radius"):
                    self.observe()

    def test_complete_geometry_and_reordered_native_enumeration(self):
        first = self.observe()
        self.assertEqual(first["tangent_sample_count"], 6)
        self.assertTrue(first["adjacency_verified"])
        self.edge_rows.reverse(); self.eb.reverse()
        self.face_rows.reverse(); self.fb.reverse()
        self.assertEqual(self.observe(), first)

    def test_cylinder_axis_can_reverse_or_move_along_axis(self):
        cylinder = self.face_rows[-1]["surface_geometry"]["cylinder"]
        cylinder.update(axis_point_mm=[18, 13, 350], axis_direction=[0, 0, -1])
        self.observe()

    def test_equal_volume_wrong_adjacency_or_foreign_face_fails(self):
        first = self.eb[0].edge
        for adjacent in ([self.roles["x+"], self.roles["x-"]], [self.roles["x+"], self.roles["x+"]],
                         [self.roles["x+"], None], [self.roles["x+"], NS(GetBody=self.body)]):
            first.GetTwoAdjacentFaces2 = adjacent
            with self.subTest(adjacent=adjacent), self.assertRaises(_FeatureError):
                self.observe()

    def test_wrong_radius_axis_and_plane_detected_without_volume_fallback(self):
        for key, value in (("radius_mm", 3), ("axis_point_mm", [18, -13, 0]), ("axis_direction", [1, 0, 0])):
            cylinder = self.face_rows[-1]["surface_geometry"]["cylinder"]
            old = cylinder[key]
            cylinder[key] = value
            with self.subTest(key=key), self.assertRaises(_FeatureError):
                self.observe()
            cylinder[key] = old
        self.face_rows[0]["surface_geometry"]["plane"]["outward_normal"] = [1, 0, 0]
        with self.assertRaises(_FeatureError):
            self.observe()

    def test_complementary_arc_and_absent_vertex_reject(self):
        circle = next(binding.edge for row, binding in zip(self.edge_rows, self.eb) if row["curve_kind"] == "circle")
        circle.GetClosestPointOn = lambda x, y, z: [.020, .013, z, 0, None]
        with self.assertRaisesRegex(_FeatureError, "midpoint"):
            self.observe()
        circle.GetClosestPointOn = lambda x, y, z: [x, y, z, 0, None]
        circle.GetEndVertex = None
        with self.assertRaisesRegex(_FeatureError, "vertex"):
            self.observe()

    def test_face_sense_and_normal_sign_are_not_ignored(self):
        self.roles["round"].FaceInSurfaceSense = True
        with self.assertRaisesRegex(_FeatureError, "normal"):
            self.observe()
        self.roles["round"].FaceInSurfaceSense = 0
        with self.assertRaisesRegex(_FeatureError, "sense"):
            self.observe()

    def test_missing_or_malformed_evaluation_never_normalized(self):
        self.roles["round"].GetSurface.Evaluate = lambda *args: [0] * 6
        with self.assertRaises(_FeatureError):
            self.observe()

    def test_extra_faces_missing_edges_and_changed_state_rejected(self):
        self.faces.return_value[0]["face_count"] = 8
        with self.assertRaises(_FeatureError):
            self.observe()
        self.faces.return_value[0]["face_count"] = 7
        self.edges.return_value[0]["edge_count"] = 14
        with self.assertRaises(_FeatureError):
            self.observe()
        self.edges.return_value[0]["edge_count"] = 15
        self.state.side_effect = [({"stamp": 1}, None, self.document), ({"stamp": 2}, None, self.document)]
        with self.assertRaisesRegex(_FeatureError, "state"):
            self.observe()

    def test_mass_or_area_boolean_nonfinite_or_wrong_reject(self):
        for mass in ([0, 0, 0, True, area(2)/1e6], [0, 0, 0, volume(2)/1e9, float("nan")],
                     [0, 0, 0, volume(2)/1e9, .001]):
            self.body.GetMassProperties = lambda density: mass
            with self.subTest(mass=mass), self.assertRaises(_FeatureError):
                self.observe()


if __name__ == "__main__":
    unittest.main()
