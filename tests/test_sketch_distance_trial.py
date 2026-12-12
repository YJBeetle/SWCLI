"""Synthetic generated part, no Windows process or preference writes."""
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest import mock

from swcli.hosts.windows_dimensions import _DimensionError
from test_line_constraints_native import Fixture, call

spec = importlib.util.spec_from_file_location(
    "distance", Path(__file__).resolve().parents[1] / "scripts/ci/verify-sketch-distance.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class Part(Fixture):
    def __init__(self):
        super().__init__()
        self.create()
        self.h, self.v = self.lines
        self.h.GetEndPoint2.X = (2 + gate.INITIAL) / 1000
        self.v.GetEndPoint2.Y = gate.SOLVED["vertical"][1][1] / 1000
        self.h.Select4 = lambda *args: True
        self.sketch.ModelToSketchTransform = NS(ArrayData=[1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0])
        self.feature = NS(GetTypeName2="ProfileFeature", GetNextFeature=None, GetOwnerFeature=None,
                          GetSpecificFeature2=self.sketch, Select2=lambda *args: True,
                          GetFirstDisplayDimension=None, GetNextDisplayDimension=lambda d: None)
        self.value = gate.INITIAL / 1000
        self.dimension = NS(GetFeatureOwner=self.feature, GetType=0, DrivenState=2, ReadOnly=0,
                            FullName="D1@Sketch1", IsDesignTableDimension=False,
                            GetSystemValue3=lambda *args: [self.value],
                            SetSystemValue3=mock.Mock(side_effect=self.set_value))
        self.display = NS(GetDimension2=lambda i: self.dimension, Type2=11)
        self.drawing.ActiveSketch = None
        self.drawing.InsertSketch = lambda flag: setattr(self.drawing, "ActiveSketch", None)
        self.selection = NS(GetSelectedObjectCount2=lambda mark: int(self.drawing.ActiveSketch is not None),
                            GetSelectedObject6=lambda i, mark: self.h)
        self.doc = NS(GetType=1, GetPathName="", IsOpenedReadOnly=False, IsOpenedViewOnly=False,
                      GetUpdateStamp=1, GetConfigurationNames=["Default"], GetConfigurationCount=1,
                      ConfigurationManager=NS(ActiveConfiguration=NS(Name="Default")),
                      SketchManager=self.drawing, SelectionManager=self.selection,
                      FirstFeature=self.feature, Extension=NS(NeedsRebuild2=0), GetEquationMgr=NS(GetCount=0),
                      ClearSelection2=lambda flag: None, EditRebuild3=True,
                      EditSketch=lambda: setattr(self.drawing, "ActiveSketch", self.sketch),
                      AddHorizontalDimension2=mock.Mock(side_effect=self.add_dimension),
                      GetSaveFlag=False, GetTitle="SketchDistance")
        self.app.ActiveDoc = self.doc
        self.app.GetUserPreferenceToggle = mock.Mock(return_value=False)
        self.app.GetProcessID = 42
        self.app.GetDocuments = lambda: [self.app.ActiveDoc] if self.app.ActiveDoc else []
        self.app.GetDocumentCount = lambda: len(self.app.GetDocuments())
        self.app.CloseDoc = lambda title: setattr(self.app, "ActiveDoc", None)
        state = gate._guard(self.app, self.doc, readonly=False)
        self.case = {"initial": dict(before=state, after=state, transform=gate._profile_transform(self.sketch))}
        gate.observe(self.app, self.sketch, gate.KINDS, self.case["initial"])

    def add_dimension(self, *args):
        self.feature.GetFirstDisplayDimension = self.display
        return self.display

    def set_value(self, value, which, options):
        self.value = value
        self.h.GetEndPoint2.X = self.h.GetStartPoint2.X + value
        return 0

    def drive(self):
        gate.drive(self.app, self.doc, self.case, call)


class DistanceTrial(unittest.TestCase):
    def setUp(self):
        for name, value in (("_variant", lambda kind, value: value),
                            ("_annotation_location", lambda app, sketch, x, y: (x, y, 0)),
                            ("_diagnose_features", lambda *args: dict(healthy=True, truncated=False))):
            patch = mock.patch.object(gate, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_new_output_and_retained_exit_propagation(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(gate.lines.runner, "run", return_value=1) as run:
            image = Path(tmp) / "SLDWORKS.exe"
            image.touch()
            image.with_name("swconst.tlb").touch()
            output = image.parent / "new"
            args = ["--write-generated-part", "--output-dir", str(output)]
            with mock.patch.object(gate.lines.runner.owned, "EXPECTED_CI_IMAGE", str(image)):
                self.assertEqual(gate.main(args), 1)
                with self.assertRaises(FileExistsError):
                    gate.main(args)
            run.assert_called_once_with(output.resolve(), image.with_name("swconst.tlb"), image,
                                        scenario=gate.run_case, label="sketch-distance")

    def trial(self, part, output):
        gate.run_case(part.app, output, {}, "front", False, call, part.case,
                      {"host": dict(process_id=42, revision="33.5.0")}, {"document": None})

    def test_prompt_refusal_before_creation(self):
        part = Part()
        part.app.ActiveDoc = None
        part.app.GetUserPreferenceToggle.return_value = True
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(gate, "create_part_windows_with_handle") as make:
            with self.assertRaisesRegex(RuntimeError, "prompt enabled"):
                self.trial(part, Path(tmp))
            make.assert_not_called()

    def test_single_write_and_independent_read_only_reopen(self):
        part = Part()
        part.app.ActiveDoc = None

        def make(app):
            app.ActiveDoc = part.doc
            return dict(ok=True, created=True), part.doc

        def save(path, document):
            Path(path).write_bytes(b"x" * 512)
            document.GetPathName = path
            return dict(ok=True, api_saved=True, save_errors=0, save_warnings=0)

        def reopen(path, app, read_only):
            other = Part()
            other.add_dimension()
            other.value = .011
            other.h.GetEndPoint2.X = .013
            other.h.GetID = (99, 0)
            other.lines.reverse()
            other.doc.GetPathName = path
            other.doc.IsOpenedReadOnly = read_only
            app.ActiveDoc = other.doc
            return dict(ok=True, api_errors=0, api_warnings=0), other.doc

        with tempfile.TemporaryDirectory() as tmp, mock.patch.multiple(
                gate, create_part_windows_with_handle=make, _require_empty_part=lambda doc: None,
                save_as_native_windows=save, open_windows_document_with_handle=reopen), mock.patch.multiple(
                gate.lines, check_enums=lambda: {}, build=lambda *args: None):
            self.trial(part, Path(tmp))
        part.doc.AddHorizontalDimension2.assert_called_once()
        part.dimension.SetSystemValue3.assert_called_once_with(.011, 1, None)
        self.assertTrue(part.case["success"])
        self.assertEqual(part.case["sha256"], part.case["reader_close_sha256"])
        self.assertEqual(part.case["reopened"]["parameter"]["value"], 11)
        json.dumps(part.case, allow_nan=False)

    def test_unsafe_edit_stops_before_add(self):
        for issue in ("prompt", "wrong-selection", "saved", "already-dimensioned"):
            with self.subTest(issue=issue):
                p = Part()
                if issue == "prompt":
                    p.app.GetUserPreferenceToggle.return_value = True
                elif issue == "wrong-selection":
                    p.selection.GetSelectedObject6 = lambda *args: p.v
                elif issue == "saved":
                    p.doc.GetPathName = "user.SLDPRT"
                else:
                    p.add_dimension()
                with self.assertRaises((RuntimeError, _DimensionError)):
                    p.drive()
                p.doc.AddHorizontalDimension2.assert_not_called()

    def test_failed_add_preserves_first_error_and_never_retries_exit(self):
        p = Part()
        p.doc.AddHorizontalDimension2.side_effect = RuntimeError("add failed")
        p.drawing.InsertSketch = mock.Mock(side_effect=RuntimeError("exit failed"))
        with self.assertRaisesRegex(RuntimeError, "add failed"):
            p.drive()
        self.assertEqual(p.case["edit_cleanup_error"], "exit failed")
        p.drawing.InsertSketch.assert_called_once_with(True)
        p.dimension.SetSystemValue3.assert_not_called()

        p = Part()
        p.drawing.InsertSketch = mock.Mock(side_effect=RuntimeError("indeterminate exit"))
        with self.assertRaisesRegex(RuntimeError, "indeterminate exit"):
            p.drive()
        p.drawing.InsertSketch.assert_called_once_with(True)
        p.dimension.SetSystemValue3.assert_not_called()

    def test_wrong_parameter_stops_before_set(self):
        for issue in ("wrong-type", "wrong-owner", "driven", "controlled", "duplicate", "prompt", "stale"):
            with self.subTest(issue=issue):
                p = Part()
                if issue == "wrong-type":
                    p.display.Type2 = 12
                elif issue == "wrong-owner":
                    p.dimension.GetFeatureOwner = object()
                elif issue == "driven":
                    p.dimension.DrivenState = 1
                elif issue == "controlled":
                    p.dimension.IsDesignTableDimension = True
                elif issue == "duplicate":
                    p.feature.GetNextDisplayDimension = lambda d: d
                elif issue == "prompt":
                    p.app.GetUserPreferenceToggle.side_effect = [False, True]
                else:
                    other = NS(**vars(p.dimension))
                    p.display.GetDimension2 = mock.Mock(side_effect=[p.dimension, other])
                with self.assertRaises(RuntimeError):
                    p.drive()
                p.dimension.SetSystemValue3.assert_not_called()

    def test_no_retry_and_no_false_positive_on_solver_drift(self):
        for issue in ("status", "bool", "vertical", "angle", "suppressed", "length", "rebuild"):
            with self.subTest(issue=issue):
                p = Part()

                def mutate(*args):
                    p.set_value(*args)
                    if issue == "vertical":
                        p.v.GetEndPoint2.Y += .0001
                    elif issue == "angle":
                        p.h.GetEndPoint2.Y += .0001
                    elif issue == "suppressed":
                        p.relations[1].Suppressed = True
                    elif issue == "length":
                        p.h.GetEndPoint2.X -= .0001
                    elif issue == "rebuild":
                        p.doc.EditRebuild3 = False
                    return {"status": 1, "bool": False}.get(issue, 0)

                p.dimension.SetSystemValue3.side_effect = mutate
                with self.assertRaises(RuntimeError):
                    p.drive()
                p.dimension.SetSystemValue3.assert_called_once()

    def test_reopen_rejects_position_shift_and_writable_document(self):
        p = Part()
        p.drive()
        with self.assertRaisesRegex(_DimensionError, "access mode"):
            gate.snapshot(p.app, p.doc, p.case, "reopened", 11, readonly=True)
        p.doc.IsOpenedReadOnly = True
        p.h.GetStartPoint2.X -= .0001
        p.h.GetEndPoint2.X -= .0001
        with self.assertRaisesRegex(RuntimeError, "persisted geometry"):
            gate.snapshot(p.app, p.doc, p.case, "reopened", 11, readonly=True)
