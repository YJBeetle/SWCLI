import math
import random
import struct
import tempfile
import unittest
from pathlib import Path

from swcli.mesh_sample_errors import summarize_mesh_sample_errors
from swcli.stl_samples import StlMesh, TriangleHit, _closest, read_stl


TRIANGLE = ((0, 0, 0), (2, 0, 0), (0, 2, 0))
SECOND = ((10, 0, 0), (12, 0, 0), (10, 2, 0))


def binary(*triangles, count=None):
    return (b"solid binary".ljust(80, b" ") + struct.pack("<I", len(triangles) if count is None else count)
            + b"".join(struct.pack("<12fH", 0, 0, 1, *[v for point in triangle for v in point], 0)
                       for triangle in triangles))


def ascii_stl(*triangles):
    rows = ["solid sample"]
    for triangle in triangles:
        rows += ["facet normal 0 0 1", "outer loop"]
        rows += ["vertex " + " ".join(map(str, point)) for point in triangle]
        rows += ["endloop", "endfacet"]
    return ("\n".join(rows + ["endsolid sample"]) + "\n").encode("ascii")


def exhaustive_hit(mesh, point, boxes=None):
    if boxes is None:
        boxes = tuple((tuple(map(min, zip(*triangle))), tuple(map(max, zip(*triangle))))
                      for triangle in mesh.triangles_mm)
    candidates = [_closest(point, triangle, box) for triangle, box in zip(mesh.triangles_mm, boxes)]
    distances = [math.dist(point, candidate) for candidate in candidates]
    best = min(distances)
    index = distances.index(best)
    return TriangleHit(index, candidates[index], best, distances.count(best))


class StlSamplesTests(unittest.TestCase):
    def read(self, contents, unit="mm"):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.stl"
            path.write_bytes(contents)
            return read_stl(path, unit=unit)

    def test_ascii_binary_complete_index_and_explicit_units(self):
        for payload in (binary(TRIANGLE, SECOND), ascii_stl(TRIANGLE, SECOND)):
            mesh = self.read(payload, "in")
            self.assertEqual(len(mesh.triangles_mm), 2)
            hit = mesh.closest_triangle((11 * 25.4, 0, 2))
            self.assertEqual(hit.triangle_id, 1)
            self.assertEqual(hit.point_mm, (11 * 25.4, 0, 0))
            self.assertEqual(hit.distance_mm, 2)
        with self.assertRaisesRegex(ValueError, "explicitly"):
            self.read(binary(TRIANGLE), "implicit")

    def test_projection_face_edge_vertex_and_tie(self):
        mesh = self.read(binary(TRIANGLE))
        for query, expected in (
            ((0.25, 0.25, 3), (0.25, 0.25, 0)),
            ((2, 2, 0), (1, 1, 0)),
            ((-5, -1, 0), (0, 0, 0)),
        ):
            with self.subTest(query=query):
                hit = mesh.closest_triangle(query)
                self.assertEqual(hit.point_mm, expected)
                self.assertEqual(hit.distance_mm, math.dist(query, expected))
        tied = self.read(binary(TRIANGLE, TRIANGLE))
        row = tied.brep_sample("face", (0.5, 0.5, 0), tolerance_mm=0, match_limit_mm=1)
        self.assertEqual((row["status"], row["target_triangle_id"], row["target_ties"]), ("ambiguous", 0, 2))

    def test_samples_integrate_with_regional_report(self):
        mesh = self.read(ascii_stl(TRIANGLE, SECOND))
        rows = [mesh.brep_sample("face", point, tolerance_mm=0.5, match_limit_mm=2)
                for point in ((10.25, 0.25, 1), (10.25, 0.25, 3))]
        self.assertEqual([row["status"] for row in rows], ["exceeded", "outside-limit"])
        result = summarize_mesh_sample_errors(
            mesh_to_brep=(), brep_to_mesh=rows, triangle_regions={0: "A", 1: "A"},
            face_regions={"face": "A"}, coordinate_system="part-model",
        )["brep_to_mesh"]["A"]
        self.assertEqual(result["peak"]["target_triangle_id"], 1)
        self.assertEqual(result["rms_mm"], 1)
        self.assertEqual(result["unmatched_by_status"], {"outside-limit": 1})

    def test_rejects_damaged_or_degenerate_faces(self):
        invalid = (
            binary(TRIANGLE, count=2), binary(TRIANGLE)[:-1], binary(TRIANGLE) + b"X",
            binary(), ascii_stl(), ascii_stl(TRIANGLE).replace(b"endfacet", b""),
            ascii_stl(TRIANGLE) + b"trailing\n", binary(TRIANGLE, ((0, 0, 0),) * 3),
            binary(((math.nan, 0, 0), *TRIANGLE[1:])),
        )
        for data in invalid:
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.read(data)


    def test_index_matches_exhaustive_for_seeded_queries(self):
        rng = random.Random(552)
        triangles = [tuple(tuple(rng.uniform(-100, 100) for _ in range(3)) for _ in range(3))
                     for _ in range(71)]
        mesh = StlMesh(tuple(triangles), "mm")
        for point in [triangles[15][0]] + [tuple(rng.uniform(-200, 200) for _ in range(3)) for _ in range(80)]:
            with self.subTest(point=point):
                self.assertEqual(mesh.closest_triangle(point), exhaustive_hit(mesh, point))

    def test_index_keeps_ties_across_branches_and_extreme_boundaries(self):
        def translated(x, width, z):
            return ((x, 0, z), (x + width, 0, z), (x, width, z))

        left = translated(-1e9, math.ulp(1e9), -1e9)
        right = translated(1e9 - 2, 2, 1e9)
        fillers = [translated(index * 100, 5, 0) for index in range(-12, 13)]
        # Place the earliest equal hit in the higher-x subtree.
        first = translated(0, 2, 1)
        second = ((0, 0, -1), (0, 2, -1), (-2, 0, -1))
        mesh = StlMesh(tuple([first, left, right, *fillers[:12], second, *fillers[13:], first]), "mm")
        for point in [(-1e9, 0, -1e9), (1e9, 0, 1e9), (0, 0, 0), (0, 0, 1e9),
                      (-1e9, 1e9, 1e9), (0, 2, -1)]:
            with self.subTest(point=point):
                self.assertEqual(mesh.closest_triangle(point), exhaustive_hit(mesh, point))
        hit = mesh.closest_triangle((0, 0, 0))
        self.assertEqual((hit.triangle_id, hit.ties, hit.point_mm), (0, 3, (0, 0, 1)))

    def test_query_rejects_bool_numeric_strings_and_string_sequences(self):
        mesh = StlMesh((TRIANGLE,), "mm")
        for point in [(True, 0, 0), ("1", 0, 0), "123", (math.inf, 0, 0), (1e9 + 1, 0, 0)]:
            with self.subTest(point=point):
                with self.assertRaises(ValueError):
                    mesh.closest_triangle(point)
                with self.assertRaises(ValueError):
                    mesh.brep_sample("face", point, tolerance_mm=1, match_limit_mm=2)
        for tolerance in (True, "1"):
            with self.assertRaises(ValueError):
                mesh.brep_sample("face", (0, 0, 0), tolerance_mm=tolerance, match_limit_mm=2)
