"""No CAD. Exercise the generated-only private move admission and readback."""
from copy import deepcopy
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

import test_drawing_view_preflight as fixture
import test_drawing_view_hosted as hosted

with patch.object(sys, "path", [str(fixture.CI), *sys.path]):
    from gate_support import drawing_view_move as move


class TrialTests(unittest.TestCase):
    def setUp(self):
        f = self.f = fixture.ViewStudy()
        f.setUp()
        self.proof = f.run_study()
        f.doc.IsOpenedReadOnly = False
        f.doc.Extension.GetOLEObjectCount = lambda _: 0
        f.doc.EditRebuild3 = True
        sheet = f.doc.GetCurrentSheet
        sheet.TitleBlock = None
        sheet.GetTemplateSketch = None
        pseudo = f.doc.GetFirstView = f.doc.GetViews[0][0]
        pseudo.Type = 1
        pseudo.GetSketch = Obj(GetSketchBlockInstanceCount=0, GetSketchPictureCount=0, GetSketchSegments=None)
        for view in f.doc.GetViews[0]:
            view.GetTableAnnotationCount = view.GetAnnotationCount = view.GetSketchPictureCount = 0
        self.events = []
        self.put = Mock(side_effect=self.position)
        self.save = Mock(side_effect=self.saved)

    def position(self, handle, coords):
        self.assertIs(handle, self.f.views[2])
        self.assertAlmostEqual(coords[0], .181)
        handle.Position = list(coords)
        handle.GetOutline[0] += .001
        handle.GetOutline[2] += .001
        handle.ModelToViewTransform.ArrayData[9] += .001
        self.f.doc.GetSaveFlag = True
        self.f.doc.GetUpdateStamp += 1

    def saved(self, output, *, document):
        self.assertEqual(Path(output), self.f.path.parent / move.MOVED)
        document.GetPathName = output
        document.GetSaveFlag = False
        return dict(ok=True, api_saved=True, save_warnings=0, save_errors=0)

    def execute(self, reopen=False, guard=lambda: None):
        f = self.f
        with patch.object(move, "_put", self.put), patch.object(move, "save_as_native_windows", self.save), \
                patch.object(move, "digest", return_value="a"*64):
            move.execute(f.app, f.doc, f.part, Path(f.doc.GetPathName), f.generated, self.proof,
                         lambda event, **data: self.events.append(event), reopen=reopen, check_files=guard)

    def test_one_put_save_as_and_read_only_reopen(self):
        self.execute()
        self.f.doc.IsOpenedReadOnly = True
        self.execute(reopen=True)
        self.put.assert_called_once()
        self.save.assert_called_once()
        self.assertEqual([e for e in self.events if e != "view-read"], [
            "position-put-intent", "position-put-return", "moved-save-intent", "moved-save-return",
            "moved-artifact", "moved-read-only"])

    def test_sheet_scale_alone_is_not_a_move_blocker_and_must_be_preserved(self):
        self.f.doc.IsOpenedReadOnly = True
        self.f.views[2].UseSheetScale = 1
        self.proof = self.f.run_study()
        self.assertEqual(self.proof["targets"][5]["blocked_by"], ["inherited-scale"])
        self.f.doc.IsOpenedReadOnly = False
        self.execute()
        self.f.doc.IsOpenedReadOnly = True
        self.execute(reopen=True)
        self.f.views[2].UseSheetScale = 0
        with self.assertRaisesRegex(RuntimeError, "scale changed"):
            self.execute(reopen=True)
        self.put.assert_called_once()
        self.save.assert_called_once()

    def test_unqualified_layout_or_context_never_moves_or_saves(self):
        f = self.f
        doc, sheet, view = f.doc, f.doc.GetCurrentSheet, f.views[2]
        for obj, attr, value in (
                (sheet, "TitleBlock", object()), (sheet, "GetTemplateName", "embedded.slddrt"),
                (sheet, "GetTemplateSketch", Obj(GetSketchBlockInstanceCount=1)),
                (doc.GetFirstView, "GetAnnotationCount", 1), (doc.GetFirstView, "GetTableAnnotationCount", 1),
                (doc.GetFirstView.GetSketch, "GetSketchSegments", [object()]),
                (view, "GetAnnotationCount", False), (view, "GetSketchPictureCount", 1),
                (doc.Extension, "GetOLEObjectCount", lambda _: 1), (view, "GetAlignment", 2),
                (view, "GetBaseView", f.views[0]), (view, "GetDependentViewCount", lambda *_: 1),
                (view, "PositionLocked", True), (view, "UseSheetScale", 1),
                (view, "ReferencedDocument", deepcopy(f.part)), (doc, "IsOpenedReadOnly", True),
                (doc, "IsDetailingMode", True), (doc, "GetSaveFlag", True), (f.part, "IsOpenedReadOnly", False),
                (doc, "GetUpdateStamp", Mock(spec=[], side_effect=[7, 7, 8]))):
            with self.subTest(attr=attr), patch.object(obj, attr, value), self.assertRaises((ValueError, RuntimeError)):
                self.execute()
        with self.assertRaisesRegex(RuntimeError, "bytes changed"):
            self.execute(guard=Mock(side_effect=[None, RuntimeError("bytes changed")]))
        self.put.assert_not_called()
        self.save.assert_not_called()

    def test_no_retry_or_save_on_ambiguous_put_or_other_view_motion(self):
        self.put.side_effect = RuntimeError("unconfirmed")
        with self.assertRaisesRegex(RuntimeError, "unconfirmed"):
            self.execute()
        self.put.assert_called_once()
        self.save.assert_not_called()

        def coupled(handle, coords):
            self.position(handle, coords)
            self.f.views[1].GetOutline[1] += .00001

        self.put.reset_mock()
        self.put.side_effect = coupled
        with self.assertRaisesRegex(RuntimeError, "outline"):
            self.execute()
        self.put.assert_called_once()
        self.save.assert_not_called()

    def test_overflow_overlap_and_clearance(self):
        for bounds, reason in (([.16, .06, .2965, .1], "outside-sheet"),
                               ([.16, .054, .20, .10], "title strip"),
                               ([.0915, .06, .20, .10], "clearance"),
                               ([.08, .06, .20, .10], "overlap")):
            frame = deepcopy(self.proof["snapshot"])
            frame["views"][2]["outline"] = bounds
            with self.subTest(bounds=bounds), self.assertRaisesRegex(RuntimeError, reason):
                move.plan(frame)

    def test_save_failure_has_one_attempt_and_no_success_claim(self):
        self.save.side_effect = None
        self.save.return_value = dict(ok=False, api_saved=False, save_errors=1, save_warnings=0)
        with self.assertRaisesRegex(RuntimeError, "save failed"):
            self.execute()
        self.put.assert_called_once()
        self.save.assert_called_once()
        self.assertIn("moved-save-return", self.events)
        self.assertNotIn("moved-artifact", self.events)

    def test_preexisting_output_changed_source_and_second_attempt_refused_before_open(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(move, "prior", return_value=({}, {})), \
                patch.object(move, "open_explicit_document") as opened:
            root = Path(directory).resolve()
            fixtures = root / "fixtures"
            fixtures.mkdir()
            args = Obj(case="view-move", fixtures=fixtures, output=root / "view-move")
            for name in (move.PART, move.DRAWING):
                (fixtures / name).write_bytes(name.encode()*100)
            hashes = {name: move.digest(fixtures / name) for name in (move.PART, move.DRAWING)}
            saved = fixtures / move.MOVED
            saved.write_bytes(b"preserve")
            with self.assertRaisesRegex(RuntimeError, "output exists"):
                move.run(args, self.f.app, Mock(), hashes)
            self.assertEqual(saved.read_bytes(), b"preserve")
            with self.assertRaises(FileExistsError):
                move.run(args, self.f.app, Mock(), hashes)
            args.output = root / "fresh" / "view-move"
            args.output.parent.mkdir()
            (fixtures / move.PART).write_bytes(b"x"*1024)
            with self.assertRaisesRegex(RuntimeError, "original bytes changed"):
                move.run(args, self.f.app, Mock(), hashes)
            opened.assert_not_called()

    def test_reopen_refuses_new_scale_and_original_position(self):
        self.f.doc.GetPathName = str(self.f.path.parent / move.MOVED)
        self.f.doc.IsOpenedReadOnly = True
        with self.assertRaisesRegex(RuntimeError, "position"):
            self.execute(reopen=True)
        self.position(self.f.views[2], [.181, .08])
        self.f.doc.GetSaveFlag = False
        view = self.f.views[1]
        view.ScaleRatio = [3, 1]
        view.ScaleDecimal = view.ModelToViewTransform.ArrayData[12] = 3
        with self.assertRaisesRegex(RuntimeError, "transform"):
            self.execute(reopen=True)
        self.put.assert_not_called()
        self.save.assert_not_called()

    def test_replay_requires_the_original_clean_reader_and_generation(self):
        sample = hosted.HostedViewTests()
        sample.setUp()
        self.addCleanup(sample.doCleanups)
        sample.fixture.views[0].PositionLocked = False
        sample.fixture.views[2].UseSheetScale = 0
        root, head, _, _ = sample.sample()
        evidence, fixtures = root.resolve() / "evidence", root.resolve() / "fixtures"
        matrix = hosted.audit.read(evidence / "matrix.json")
        matrix["scope"] = "generated-drawing-view-move-trial"
        hosted.save(evidence / "matrix.json", matrix)
        data = hosted.audit.read(evidence / "generate/worker.json")
        for row in data["events"]:
            if row["event"] in ("save-part", "save-drawing"):
                row["result"]["output"] = str(fixtures / row["result"]["output"])
        hosted.save(evidence / "generate/worker.json", data)
        hashes = hosted.audit.read(evidence / "fixture-sha256.json")
        with patch.dict(os.environ, GITHUB_SHA=head):
            move.prior(evidence, fixtures, hashes)
            data = hosted.audit.read(evidence / "view-reader/worker.json")
            data["cad_exit_code"] = 1
            hosted.save(evidence / "view-reader/worker.json", data)
            with self.assertRaisesRegex(ValueError, "cad_exit_code"):
                move.prior(evidence, fixtures, hashes)

    def test_phases_are_explicit_and_stop_after_first_failure(self):
        runner = fixture.runner
        with tempfile.TemporaryDirectory() as d, patch.object(
                runner, "sys", Obj(platform="win32", version_info=(3, 14), version="3.14")), patch.dict(
                os.environ, RUNNER_ARCH="X64", GITHUB_SHA="a"*40), patch.object(
                runner, "machine_type", return_value=(0, 0x8664)), patch.object(
                runner, "cad_processes", return_value=[]), patch.object(runner, "run_case") as run:
            root = Path(d).resolve()
            image = root / "SLDWORKS.exe"
            image.touch()
            template = root / "a.drwdot"
            template.touch()
            args = ["--view-move-trial", "--expected-image", str(image), "--drawing-template", str(template),
                    "--fixtures", str(root / "fixtures"), "--output"]
            phases = ("generate", "view-reader", "view-move", "view-reopen")
            for stop in range(5):
                run.reset_mock()
                run.side_effect = [dict(observation_complete=True, success=i != stop) for i in range(4)]
                self.assertEqual(runner.main([*args, str(root / str(stop))]), int(stop != 4))
                self.assertEqual(tuple(c.args[1] for c in run.call_args_list), phases[:stop+1])
