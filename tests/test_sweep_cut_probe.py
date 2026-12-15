"""Offline checks for the isolated no-commit S14 probe."""
import importlib.util
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

from test_sweep_cut import geometry

SPEC = importlib.util.spec_from_file_location(
    "probe", Path(__file__).resolve().parents[1] / "scripts/ci/probe-sweep-cut-definition.py")
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)


class ProbeTest(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.profile, self.path, self.lengths = geometry()
        self.report = {"cleanup_errors": []}
        self.selected = {}
        self.doc = NS()
        self.app = NS(IsSame=lambda a, b: int(a is b))
        self.p, self.q = NS(), NS()
        for feature in (self.p, self.q):
            feature.Select2 = lambda append, mark, f=feature: self.select(f, append, mark)
        self.p.GetSpecificFeature2 = object()
        self.q.GetSpecificFeature2 = object()
        self.doc.SelectionManager = NS(
            GetSelectedObjectCount2=lambda m: len(self.selected) if m == -1 else int(m in self.selected),
            GetSelectedObject6=lambda i, m: self.selected[m])
        self.doc.ClearSelection2 = lambda flag: self.selected.clear()
        self.raw = Mock()
        self.raw.GetIDsOfNames.side_effect = lambda name: probe.READS[name][0]
        self.raw.InvokeTypes.side_effect = lambda disp, lcid, kind, result, args: (
            False if result == (11, 0) else int(disp == 43))
        self.doc.FeatureManager = NS(CreateDefinition=Mock(return_value=NS(_oleobj_=self.raw)))
        self.body = object()
        for name, value in [
            ("_state", ({}, None, self.doc)), ("_unabsorbed_profile", True),
            ("inspect_sketch_windows", None), ("read_path", None),
            ("verify_box", (self.body, 48000.0)), ("_healthy", None),
        ]:
            context = patch.object(probe, name, return_value=value)
            setattr(self, name, context.start())
            self.addCleanup(context.stop)
        self.inspect_sketch_windows.side_effect = [self.profile, self.path]
        self.read_path.return_value = (self.path["segments"], self.lengths)

    def select(self, feature, append, mark):
        self.assertEqual((append, mark), (False, 1) if feature is self.p else (True, 4))
        self.selected[mark] = feature
        return True

    def run_probe(self):
        probe.calibration(self.app, self.doc, self.p, self.q, self.root, self.report)

    def test_exact_path_and_box(self):
        manager = Mock()
        probe.path_segments(manager)
        manager.CreateLine.assert_called_once_with(0., 0., 0., 0., .020, 0.)
        manager.CreateArc.assert_called_once_with(.030, .020, 0., 0., .020, 0., .030, .050, 0., -1)
        manager.reset_mock()
        probe.stock_segments(manager)
        self.assertEqual(manager.CreateLine.call_count, 4)

    def test_line_error_no_arc(self):
        manager = Mock()
        manager.CreateLine.return_value = None
        with self.assertRaisesRegex(RuntimeError, "line creation"):
            probe.path_segments(manager)
        manager.CreateArc.assert_not_called()

    def test_defaults_only(self):
        self.run_probe()
        self.doc.FeatureManager.CreateDefinition.assert_called_once_with(18)
        self.assertEqual(self.raw.InvokeTypes.call_count, 10)
        for call in self.raw.InvokeTypes.call_args_list:
            self.assertIn(call.args[2], (1, 2))
        self.assertTrue(self.report["matches_profile_option"])
        self.assertFalse(self.selected)

    def test_no_guess_on_major_arc(self):
        self.lengths[1] = 45 * math.pi
        with self.assertRaisesRegex(ValueError, "minor arc"):
            self.run_probe()
        self.doc.FeatureManager.CreateDefinition.assert_not_called()

    def test_no_guess_on_wrong_selection(self):
        self.doc.SelectionManager.GetSelectedObject6 = lambda i, m: object()
        with self.assertRaisesRegex(RuntimeError, "selection identity"):
            self.run_probe()
        self.doc.FeatureManager.CreateDefinition.assert_not_called()
        self.assertFalse(self.selected)

    def test_existing_selection_not_cleared(self):
        self.selected[4] = self.p
        with self.assertRaisesRegex(RuntimeError, "pre-existing"):
            self.run_probe()
        self.assertIs(self.selected[4], self.p)

    def test_wrong_dispid(self):
        self.raw.GetIDsOfNames.side_effect = lambda name: 999
        with self.assertRaisesRegex(RuntimeError, "DISPID"):
            self.run_probe()
        self.raw.InvokeTypes.assert_not_called()
        self.assertFalse(self.selected)

    def test_first_error_and_cleanup_separate(self):
        self.raw.InvokeTypes.side_effect = RuntimeError("getter")
        self.doc.ClearSelection2 = Mock(side_effect=RuntimeError("cleanup"))
        with self.assertRaisesRegex(RuntimeError, "getter"):
            self.run_probe()
        self.assertEqual(self.report["stage"], "Direction")
        self.assertIn("cleanup", self.report["cleanup_errors"][0])
        self.doc.FeatureManager.CreateDefinition.assert_called_once_with(18)

    def test_changed_state(self):
        self._state.side_effect = [({}, None, self.doc)] * 2 + [({"changed": True}, None, self.doc)]
        with self.assertRaisesRegex(RuntimeError, "fixture changed"):
            self.run_probe()

    def test_refuse_nonempty_host(self):
        with self.assertRaisesRegex(RuntimeError, "unexpected host"):
            probe.run(NS(GetDocumentCount=1), self.root)
        report = json.loads((self.root / "fixture-report.json").read_bytes())
        self.assertFalse(report["native_acceptance"])
        self.assertFalse(report["success"])

    def test_owned_close_on_preparation_error(self):
        app = NS(GetDocumentCount=0, Visible=False, RevisionNumber="33.5.0",
                 IsSame=self.app.IsSame)
        def new(*args):
            app.GetDocumentCount = 1
            app.ActiveDoc = NS(GetType=1, GetPathName="", GetTitle="only")
            return app.ActiveDoc
        app.NewDocument = new
        app.CloseDoc = Mock(side_effect=lambda name: setattr(app, "GetDocumentCount", 0))
        with patch.object(probe, "template_path", return_value="mock"), patch.object(
                probe, "sketch", side_effect=RuntimeError("sketch failure")):
            with self.assertRaisesRegex(RuntimeError, "sketch failure"):
                probe.run(app, self.root)
        app.CloseDoc.assert_called_once_with("only")
        report = json.loads((self.root / "fixture-report.json").read_bytes())
        self.assertEqual(report["first_error"]["stage"], "base")
        self.assertFalse(report["success"])
