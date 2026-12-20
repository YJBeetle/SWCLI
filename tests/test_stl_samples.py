import math
import struct
import tempfile
import unittest
from pathlib import Path

from swcli.mesh_sample_errors import summarize_mesh_sample_errors
from swcli.stl_samples import read_stl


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
