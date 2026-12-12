"""Portable negative controls for private receipt verification."""

import importlib.util
from pathlib import Path
import unittest


spec = importlib.util.spec_from_file_location(
    "line_audit", Path(__file__).resolve().parents[1] / "scripts/ci/audit-line-constraints.py")
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def frame():
    return dict(passed=True, constraint_status=2, relations=["horizontal", "vertical"],
                counts=dict(swAll=2, swDangling=0, swExternal=0, swOverDefining=0),
                lines=dict(horizontal=dict(line_id=[1, 0], point_ids=[[0, 0], [1, 0]],
                                           points_mm=[[2, 3, 0], [12.049875621, 3, 0]]),
                           vertical=dict(line_id=[2, 0], point_ids=[[2, 0], [3, 0]],
                                         points_mm=[[22, 13, 0], [22, 24.045361017, 0]])))


class ReceiptTests(unittest.TestCase):
    def test_untrusted_zip_rejected_before_parsing(self):
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            audit.unpack(b"invalid", audit.ARCHIVE)

    def test_census_and_geometry(self):
        audit.verify_frame(frame(), 2)
        for mutate in (
            lambda row: row.update(constraint_status=4),
            lambda row: row.update(relations=["horizontal", "horizontal"]),
            lambda row: row["counts"].update(swExternal=1),
            lambda row: row["counts"].update(swOverDefining=1),
            lambda row: row["lines"]["vertical"].update(line_id=[1, 0]),
            lambda row: row["lines"]["vertical"].update(points_mm=audit.SEEDS["vertical"]),
            lambda row: row["lines"]["horizontal"].update(points_mm=[[2, 3, 0], [12, 3, 0]]),
        ):
            candidate = frame()
            mutate(candidate)
            with self.assertRaises(ValueError):
                audit.verify_frame(candidate, 2)

    def test_native_pairs(self):
        def event(phase, sequence, worker=7):
            return dict(worker_pid=worker, request_id="line-constraints", operation="private.line-constraints",
                        sequence=sequence, call=str(sequence), stage="read", phase=phase)

        start, finish = event("begin", 0), event("end", 0)
        self.assertEqual(audit.paired([start, event("begin", 1), event("end", 1), finish], 7), ["0", "1"])
        for rows in ([start], [start, event("end", 1)], [start, event("end", 0, 8)],
                     [start, event("error", 0)], [start, event("begin", 1), finish, event("end", 1)]):
            with self.assertRaises(ValueError):
                audit.paired(rows, 7)
