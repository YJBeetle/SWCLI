"""Offline controls for the private drawing sheet observer."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

path = Path(__file__).resolve().parents[1] / "scripts/ci/gate_support/drawing_sheet_inventory.py"
spec = importlib.util.spec_from_file_location("sheet_probe", path)
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class SheetInventoryTests(unittest.TestCase):
    def setUp(self):
        self.sheet = SimpleNamespace(GetName="图纸2")
        self.doc = SimpleNamespace(
            GetType=3, GetPathName="example.SLDDRW", GetUpdateStamp=7,
            IsOpenedReadOnly=True, IsOpenedViewOnly=False, IsDetailingMode=False,
            GetSaveFlag=False, GetCurrentSheet=self.sheet,
            GetSheetCount=3, GetSheetNames=("B", "图纸2", "A"))
        self.app = SimpleNamespace(ActiveDoc=self.doc, IsSame=lambda a, b: int(a is b))

    def observe(self):
        return probe.observe(self.app, self.doc, expected_path="example.SLDDRW", expected_stamp=7)

    def test_native_order_and_unicode_survive_json(self):
        self.assertEqual(json.loads(json.dumps(self.observe())), {
            "sheet_names": ["B", "图纸2", "A"], "current_sheet": "图纸2", "update_stamp": 7})

    def test_reject_unsafe_or_changing_state(self):
        for name, value in (
            ("GetType", 1), ("GetPathName", "other.SLDDRW"), ("IsOpenedReadOnly", False),
            ("IsOpenedViewOnly", True), ("IsDetailingMode", True), ("GetSaveFlag", True),
            ("GetUpdateStamp", Mock(side_effect=[7, 8])), ("GetSheetCount", True),
            ("GetSheetCount", 257), ("GetSheetNames", "ABC"), ("GetSheetNames", ("图纸2",)),
            ("GetSheetNames", ("B", "图纸2", "b")), ("GetSheetNames", ("A", "B", "C")),
            ("GetSheetNames", ("", "图纸2", "B")),
            ("GetSheetNames", Mock(side_effect=[("A", "图纸2", "B"), ("B", "图纸2", "A")])),
            ("GetCurrentSheet", Mock(side_effect=[self.sheet, SimpleNamespace(GetName="图纸2")]))):
            with self.subTest(name=name), unittest.mock.patch.object(self.doc, name, value):
                with self.assertRaises(ValueError):
                    self.observe()

    def test_reject_changed_active_document(self):
        self.app.ActiveDoc = Mock(side_effect=[self.doc, object()])
        with self.assertRaisesRegex(ValueError, "active document"):
            self.observe()
