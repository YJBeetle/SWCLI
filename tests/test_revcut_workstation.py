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


if __name__ == "__main__":
    unittest.main()
