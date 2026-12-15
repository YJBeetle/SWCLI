"""Offline controls for the private R13 direct worker. No CAD activation."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from swcli import revcut


SPEC = importlib.util.spec_from_file_location("revcut_workstation",
    Path(__file__).resolve().parents[1] / "scripts/ci/gate_support/revcut_workstation.py")
gate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gate)


class RevCutWorkstation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "fresh"
        self.root.mkdir()
        self.source = Path(temp.name) / "source.SLDPRT"
        self.source.write_bytes(b"synthetic")
        self.digest = gate.sha(self.source)
        self.app = SimpleNamespace(GetProcessID=456)

    def test_analytic_stock(self):
        caps = [dict(plane=dict(point_mm=[0, y, 0], outward_normal=[0, n, 0]))
                for y, n in ((20, 1), (-10, -1))]
        wall = dict(cylinder=dict(axis_point_mm=[0, 5, 0], axis_direction=[0, -1, 0], radius_mm=15))
        rows = [*caps, wall]
        metrics = revcut.reference_metrics()
        gate.verify_stock(rows, metrics)
        for field, value in (("radius_mm", 14), ("radius_mm", True), ("axis_point_mm", [.1, 0, 0]),
                             ("axis_direction", [0, 0, 1])):
            with self.subTest(field=field, value=value), patch.dict(wall["cylinder"], {field: value}):
                with self.assertRaises(RuntimeError):
                    gate.verify_stock(rows, metrics)
        for bad in (rows + [wall], [caps[0], caps[0], wall], caps + [caps[0]]):
            with self.assertRaises(RuntimeError):
                gate.verify_stock(bad, metrics)
        with self.assertRaises(ValueError):
            gate.verify_stock(rows, revcut.reference_metrics(after=True))

    def test_sketch_native_readback_and_axis_order(self):
        def segment(x, y, z, u, v, w, construction=False):
            return SimpleNamespace(GetType=0, ConstructionGeometry=construction,
                                   GetStartPoint2=SimpleNamespace(X=x, Y=y, Z=z),
                                   GetEndPoint2=SimpleNamespace(X=u, Y=v, Z=w))
        manager = SimpleNamespace(CreateLine=segment, CreateCenterLine=lambda *a: segment(*a, construction=True))
        edges = gate.draw(manager)
        sketch = SimpleNamespace(GetSketchSegments=edges)
        result = gate.profile(sketch)
        self.assertEqual(list(result["bounds_mm"]), [2, -5, 12, 15])
        self.assertEqual(result["segments"], 7)
        self.assertEqual(result["construction"], 3)
        axis = edges[-1]
        axis.GetStartPoint2, axis.GetEndPoint2 = axis.GetEndPoint2, axis.GetStartPoint2
        with self.assertRaisesRegex(RuntimeError, "construction"):
            gate.profile(sketch)

    def test_failed_segment_stops_immediately(self):
        manager = Mock()
        manager.CreateLine.return_value = None
        with self.assertRaisesRegex(RuntimeError, "line creation"):
            gate.draw(manager)
        manager.CreateLine.assert_called_once()
        manager.CreateCenterLine.assert_not_called()

    def test_protect_frozen_file(self):
        with self.assertRaisesRegex(RuntimeError, "digest"):
            gate.copy_source(self.source, "0"*64, self.root/"copy.SLDPRT")
        with self.assertRaises(FileExistsError):
            gate.copy_source(self.source, self.digest, self.source)
        self.assertEqual(gate.sha(self.source), self.digest)

    def test_refuse_missing_source_and_old_root(self):
        with self.assertRaisesRegex(RuntimeError, "missing approved"):
            gate.run_probe(self.app, self.root, source=None, expected_sha256="")
        (self.root / "old").touch()
        with self.assertRaisesRegex(RuntimeError, "fresh"):
            gate.run(self.app, self.root)

    def test_existing_document_blocks_entry(self):
        with patch.object(gate, "_native_constants", return_value={}):
            with self.assertRaisesRegex(RuntimeError, "isolated"):
                gate.admit(SimpleNamespace(GetDocumentCount=1, Visible=False))

    def test_fixture_never_probes(self):
        doc, feature = object(), object()
        with patch.object(gate, "admit", return_value={}), patch.object(gate, "make_stock", return_value=(doc, feature)), \
                patch.object(gate, "check_document", return_value=feature), patch.object(gate, "_same", return_value=True), \
                patch.object(gate, "save_close") as save, patch.object(gate, "probe") as probe:
            report = gate.run(self.app, self.root)
        save.assert_called_once()
        probe.assert_not_called()
        self.assertTrue(report["success"])
        self.assertFalse(report["native_acceptance"])

    def run_writer(self, passed, readonly=False):
        doc = SimpleNamespace(GetPathName=str(self.root/"copy.SLDPRT"), GetSaveFlag=False)
        opened = dict(ok=True, api_errors=0, api_warnings=0, open_mode=dict(
            actual="resolved", actual_read_only=readonly, view_only=False))
        receipt = dict(ok=False, probe_passed=passed, cleanup_errors=[],
                       error=dict(type="RevCutEvidenceIncomplete" if passed else "RevCutDefinitionMismatch"),
                       mutation=dict(attempted=True, creation_returned=True, may_have_changed=True))
        before = os.environ.get("SWCLI_TRACE_NATIVE_CALLS")
        with patch.object(gate, "admit", return_value={}), \
                patch.object(gate, "open_windows_document_with_handle", return_value=(opened, doc)), \
                patch.object(gate, "check_document"), patch.object(gate, "_state", return_value=({"update_stamp": 10},)), \
                patch.object(gate, "_probe_revcut_windows_with_handle", return_value=(receipt, object())) as probe, \
                patch.object(gate, "save_close") as save:
            def invoke():
                return gate.run_probe(self.app, self.root, source=self.source, expected_sha256=self.digest)
            if passed and not readonly:
                self.assertFalse(invoke()["native_acceptance"])
                save.assert_called_once()
            else:
                with self.assertRaises(RuntimeError):
                    invoke()
                save.assert_not_called()
                failure = json.loads((self.root/"fixture-report.json").read_bytes())
                self.assertFalse(failure["success"])
                self.assertIn("first_error", failure)
                if not readonly:
                    self.assertEqual(failure["probe"], receipt)
        self.assertEqual(probe.call_count, 0 if readonly else 1)
        self.assertEqual(os.environ.get("SWCLI_TRACE_NATIVE_CALLS"), before)
        self.assertEqual(gate.sha(self.source), self.digest)

    def test_bounded_writer(self):
        self.run_writer(True)

    def test_probe_failure_no_second_attempt(self):
        self.run_writer(False)

    def test_unexpected_readonly_no_probe(self):
        self.run_writer(True, readonly=True)


class SelectionInspection(unittest.TestCase):
    def setUp(self):
        self.features = [Mock(), Mock()]
        self.features[0].Select2.return_value = True
        self.features[1].Select4.return_value = True
        self.manager = SimpleNamespace(
            GetSelectedObjectCount2=Mock(side_effect=[0, 2, 1, 1, 0]),
            GetSelectedObjectMark=Mock(side_effect=[0, 4]),
            GetSelectedObjectType3=Mock(side_effect=[9, 10]),
            CreateSelectData=SimpleNamespace(),
            GetSelectedObject6=lambda i, mark: self.features[i-1] if mark == -1 else self.features[int(mark == 4)])
        self.doc = SimpleNamespace(SelectionManager=self.manager, ClearSelection2=Mock())
        self.app = SimpleNamespace(IsSame=lambda a, b: int(a is b))
        self.constants = {"swSelSKETCHES": 9, "swSelSKETCHSEGS": 10}
        self.report = {"cleanup_errors": []}

    def inspect(self):
        with patch.object(gate, "_state", return_value=({"modified": False, "editing": False}, None, self.doc)), \
                patch.object(gate, "_running_command", return_value={"ui_active": False}), \
                patch.object(gate, "_probe_revcut_windows_with_handle") as cut:
            try:
                gate._inspect_selection(self.app, self.doc, *self.features, self.constants, self.report)
            finally:
                cut.assert_not_called()

    def test_selection_with_exact_marks_and_types(self):
        self.inspect()
        self.assertEqual(self.manager.CreateSelectData.Mark, 4)
        self.assertEqual([r["by_mark"] for r in self.report["items"]], [[1, 1], [1, 1]])
        self.doc.ClearSelection2.assert_called_once_with(True)

    def test_bad_mark_retains_raw_values(self):
        self.manager.GetSelectedObjectMark.side_effect = [4, 0]
        with self.assertRaisesRegex(RuntimeError, "bidirectional"):
            self.inspect()
        self.assertEqual([r["mark"] for r in self.report["items"]], [4, 0])
        self.doc.ClearSelection2.assert_called_once_with(True)

    def test_unexpected_type(self):
        self.manager.GetSelectedObjectType3.side_effect = [9, 1]
        with self.assertRaisesRegex(RuntimeError, "bidirectional"):
            self.inspect()

    def test_non_symmetric_identity(self):
        self.app.IsSame = Mock(side_effect=[1, 1, 1, 1, 1, 1, 1, 1, 0])
        with self.assertRaisesRegex(RuntimeError, "bidirectional"):
            self.inspect()
        self.assertEqual(self.report["items"][1]["by_mark"], [1, 0])

    def test_existing_selection_untouched(self):
        self.manager.GetSelectedObjectCount2.side_effect = [1]
        with self.assertRaisesRegex(RuntimeError, "occupied"):
            self.inspect()
        self.doc.ClearSelection2.assert_not_called()
        self.features[0].Select2.assert_not_called()

    def test_first_error_is_not_masked_by_cleanup(self):
        self.features[1].Select4.side_effect = ValueError("axis")
        self.doc.ClearSelection2.side_effect = RuntimeError("cleanup")
        with self.assertRaisesRegex(ValueError, "axis"):
            self.inspect()
        self.assertEqual(self.report["cleanup_errors"], ["cleanup"])

    def test_success_never_reaches_writer(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "fresh"
            root.mkdir()
            source = Path(tmp) / "stock.SLDPRT"
            source.write_bytes(b"fixed")
            self.app.GetProcessID = 10
            self.app.GetDocumentCount = 0
            self.app.CloseDoc = Mock()
            self.doc.GetPathName = str(root / "copy.SLDPRT")
            self.doc.GetSaveFlag = False
            self.doc.IsOpenedReadOnly = True
            self.doc.GetTitle = "copy"
            self.features[0].GetSpecificFeature2 = object()
            opened = dict(ok=True, api_errors=0, api_warnings=0,
                          open_mode=dict(actual="resolved", actual_read_only=True, view_only=False))
            with patch.object(gate, "STOCK_SHA256", gate.sha(source)), \
                    patch.object(gate, "admit", return_value=self.constants), \
                    patch.object(gate, "open_windows_document_with_handle", return_value=(opened, self.doc)) as opener, \
                    patch.object(gate, "check_document", return_value=self.features[0]), \
                    patch.object(gate, "observe_offset_rectangle_axis", return_value=self.features[1]), \
                    patch.object(gate, "observe_rectangle_profile"), patch.object(gate, "_inspect_selection"), \
                    patch.object(gate, "_probe_revcut_windows_with_handle") as cut, patch.object(gate, "save_as3") as save:
                result = gate.run_selection(self.app, root, source=source)
                self.assertTrue(result["success"])
                self.assertFalse(result["native_acceptance"])
                opener.assert_called_once_with(str(root / "copy.SLDPRT"), app=self.app, read_only=True, mode="resolved")
                cut.assert_not_called()
                save.assert_not_called()


if __name__ == "__main__":
    unittest.main()
