"""Do not accept matching labels without persistent edge and attachment evidence."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import check_linked_drawing as linked


class LinkedDrawingTests(unittest.TestCase):
    def setUp(self):
        self.token = "swref1.test"
        self.capture = dict(reference_scope=dict(document_path="C:/part.sldprt", configuration="Default"),
                            captured_update_stamp=146)
        self.stage = dict(stage="reopen", reference=linked.digest(self.token.encode()), stamp=149, entity="e-new")
        self.dim = dict(dimension=12, override=False, modified=False)
        self.rows = [dict(bounds=[-5, 7, -3, 3]), self.stage, self.dim]
        self.points = dict(start_point_mm=[7, -3, 3], end_point_mm=[-5, -3, 3])
        self.result = dict(self.capture, ok=True, action="entity.reference-resolve",
                           face_count=6, edge_count=12, kind="edge", topology_verified=True,
                           native_status=0, observation=dict(unchanged=True),
                           entity=dict(entity_id="e-new", curve_kind="line", parameter_data=self.points),
                           document=dict(path="C:/part.sldprt", update_stamp=149))
        self.link = dict(model=[1, 1], view=[1, 1])
        self.records = {"reopen": self.result, "drawing-final-override": dict(value=False),
                        "drawing-final-value": dict(value_m=.012), "drawing-final-attachment-0": self.link}

    def verify(self):
        linked.check_step(self.records.__getitem__, self.rows, self.token, self.capture)

    def test_reversed_endpoints(self):
        self.verify()

    def test_stale_or_unbound(self):
        for obj, key, bad in (
            (self.rows[0], "bounds", [-6, 6, -3, 3]),
            (self.points, "start_point_mm", [7, 3, 3]),
            (self.result, "topology_verified", False),
            (self.result, "native_status", False),
            (self.result, "edge_count", 13),
            (self.result, "captured_update_stamp", 149),
            (self.stage, "reference", "different"),
            (self.stage, "entity", "e-old"),
            (self.link, "model", [1, 0]),
            (self.link, "view", [True, True]),
            (self.dim, "modified", True),
            (self.records["drawing-final-override"], "value", True),
            (self.records["drawing-final-value"], "value_m", .010),
        ):
            with self.subTest(key=key), patch.dict(obj, {key: bad}), self.assertRaises(ValueError):
                self.verify()
