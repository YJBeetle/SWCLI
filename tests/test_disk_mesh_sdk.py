from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    from verify_disk_mesh_sdk import NAMES, check_report, prepare


def binary(rows):
    data = struct.pack("<80sI", b"disk", len(rows))
    for z, end, radius, other in rows:
        data += struct.pack("<12fH", 0, 0, 1, 10+radius, 10, z, 10, 10+radius, z,
                            10+other, 10, end, 0)
    return data


class DiskMeshTests(unittest.TestCase):
    def test_sections(self):
        rows = [(0, 0, 8, 0), (0, 2, 8, 10), (2, 10, 10, 10), (10, 12, 10, 8), (12, 12, 8, 0)]
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "disk.stl"
            path.write_bytes(binary(rows))
            mesh, labels = prepare(path)
            self.assertEqual(mesh.triangles_mm[0][0], (4, 3, 0))
            self.assertEqual(set(labels.values()), set(NAMES.values()))
            for invalid in ([], [(12, 12, 7, 0)], [(13, 13, 8, 0)]):
                path.write_bytes(binary(rows[:-1] + invalid))
                with self.assertRaises(ValueError):
                    prepare(path)

    def test_report(self):
        report = {key: {region: dict(sample_count=n, matched_count=n, max_mm=.015)
                        for region in NAMES.values()}
                  for key, n in (("mesh_to_brep", 24), ("brep_to_mesh", 8))}
        check_report(report)
        for key in report:
            for change in (dict(matched_count=0), dict(max_mm=.021), dict(max_mm=float("nan"))):
                with patch.dict(report[key]["wall"], change), self.assertRaises(ValueError):
                    check_report(report)
