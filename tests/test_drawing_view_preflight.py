"""Portable controls for the private generated-plate observation."""
from copy import copy
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

CI = Path(__file__).resolve().parents[1] / "scripts" / "ci"
with patch.object(sys, "path", [str(CI), *sys.path]):
    from gate_support.drawing_view_preflight import study, preflight
    spec = importlib.util.spec_from_file_location("view_runner", CI / "diagnose-drawing-exit-x64.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)


class ViewStudy(unittest.TestCase):
    def setUp(self):
        self.path = Path.cwd() / runner.DRAWING
        self.part_path = Path.cwd() / runner.PART
        self.part = Obj(GetType=1, GetPathName=str(self.part_path), GetSaveFlag=False,
                        GetUpdateStamp=5, Extension=Obj(NeedsRebuild2=0),
                        ConfigurationManager=Obj(ActiveConfiguration=Obj(Name="默认")),
                        IsOpenedReadOnly=True, IsOpenedViewOnly=False)
        sheet = Obj(GetName="图纸1", GetProperties2=[6, 12, 2, 1, 0, .297, .21, 1], GetTemplateName="")
        self.views = []
        self.generated = dict(sheet=dict(name="图纸1"), source=dict(configuration="默认"), views=[])
        for role, x, y, matrix in (
                ("front", .07, .08, [1,0,0,0,1,0,0,0,1]),
                ("top", .07, .16, [1,0,0,0,0,1,0,-1,0]),
                ("right", .18, .08, [0,0,1,0,1,0,-1,0,0])):
            transform = matrix + [x, y, 0, 2, 0, 0, 0]
            self.generated["views"].append(dict(name=role, role=role, configuration="默认",
                                                 transform=transform[:]))
            self.views.append(Obj(_oleobj_=True, GetName2=role, GetReferencedModelName=str(self.part_path),
                IsLightweight=False, IsModelLoaded=True,
                ReferencedDocument=self.part, ReferencedConfiguration="默认", Position=[x, y],
                GetOutline=[x-.02, y-.02, x+.02, y+.02], ScaleRatio=[2, 1],
                ModelToViewTransform=Obj(ArrayData=transform), Type=6, GetBaseView=None,
                GetDependentViewCount=lambda all_views, category: 0, GetAlignment=0, PositionLocked=False,
                UseSheetScale=0, UseParentScale=False, ScaleDecimal=2.))
        pseudo = Obj(_oleobj_=True, GetReferencedModelName="")
        self.doc = Obj(GetType=3, Extension=Obj(NeedsRebuild2=0), GetPathName=str(self.path), GetSaveFlag=False, GetUpdateStamp=7,
                       IsOpenedReadOnly=True, IsOpenedViewOnly=False, IsDetailingMode=False,
                       GetCurrentSheet=sheet, GetSheetNames=["图纸1"], GetSheetCount=1, GetEditSheet=True,
                       ActiveDrawingView=None, SelectionManager=Obj(GetSelectedObjectCount2=lambda _: 0),
                       SketchManager=Obj(ActiveSketch=None), GetViews=[[pseudo, *self.views]])
        self.app = Obj(ActiveDoc=self.doc, GetDocumentCount=2, IsSame=lambda a, b: int(a is b))

    def run_study(self):
        events = {}
        study(self.app, self.doc, self.part, self.path, self.part_path, self.generated,
              lambda event, **data: events.update({event: json.loads(json.dumps(data, allow_nan=False))}))
        return events["view-preflight"]

    def test_positions_sheet_meters_and_independent_equal_ratio(self):
        result = self.run_study()
        self.assertEqual(len(result["targets"]), 6)
        self.assertEqual(result["off_sheet_rejections"], 3)
        self.assertAlmostEqual(result["targets"][0]["position_m"][0], .071)
        self.assertEqual(result["targets"][1]["ratio"], [1.8, 1])
        self.assertTrue(all(not row["blocked_by"] and not row["write_authorized"]
                            for row in result["targets"]))
        self.assertEqual(self.views[0].Position, [.07, .08])
        self.assertEqual(self.views[0].ScaleRatio, [2, 1])

    def test_sheet_scale_native_boolean_and_integer_bindings(self):
        # Hosted 48989239460 returned a boolean for the 2:1 front view.
        front = self.views[0]
        front.Type, front.GetAlignment = 7, 1
        front.GetDependentViewCount = lambda *args: 2
        for flag in (True, False, 1, 0):
            with self.subTest(flag=repr(flag)):
                front.UseSheetScale = flag
                move, scale = self.run_study()["targets"][:2]
                self.assertEqual(move["blocked_by"], ["dependent-views", "alignment"])
                self.assertEqual("inherited-scale" in scale["blocked_by"], bool(flag))
                self.assertFalse(scale["write_authorized"])
        for flag in (1.0, -1, 2, "true", None):
            with self.subTest(flag=repr(flag)), self.assertRaises(RuntimeError):
                front.UseSheetScale = flag
                self.run_study()

        front.UseSheetScale = True
        front.ScaleDecimal, front.ScaleRatio = 1., [1, 1]
        front.ModelToViewTransform.ArrayData[12] = 1.
        with self.assertRaisesRegex(RuntimeError, "sheet scale differs"):
            self.run_study()

    def test_locked_inherited_and_derived_are_observable_but_blocked(self):
        front, top, right = self.views
        front.GetAlignment = 1
        top.Type, top.GetBaseView, top.UseParentScale, top.GetAlignment = 4, front, True, 2
        right.PositionLocked, right.UseSheetScale = True, 1
        rows = self.run_study()["targets"]
        self.assertEqual(rows[0]["blocked_by"], ["dependent-views", "alignment"])
        self.assertEqual(rows[3]["blocked_by"], ["derived-or-unsupported", "alignment", "inherited-scale"])
        self.assertEqual(rows[5]["blocked_by"], ["position-locked", "inherited-scale"])

    def test_identity_state_constraints_and_scale_fail_closed(self):
        view, other, _ = self.views
        for obj, name, bad in (
                (self.doc, "IsOpenedReadOnly", False), (self.doc, "IsDetailingMode", True),
                (self.doc, "GetSheetNames", ["wrong"]), (self.doc, "GetSaveFlag", True),
                (self.part, "GetSaveFlag", True), (self.part, "IsOpenedReadOnly", False),
                (self.app, "ActiveDoc", self.part), (view, "ReferencedDocument", copy(self.part)),
                (view, "ReferencedConfiguration", "Other"), (view, "GetReferencedModelName", "unknown"),
                (view, "IsLightweight", True), (view, "IsModelLoaded", False),
                (self.doc.Extension, "NeedsRebuild2", 1), (view, "GetName2", "TOP"), (view, "GetBaseView", copy(other)), (view, "PositionLocked", None),
                (view, "GetAlignment", True), (view, "ScaleDecimal", 1.99), (view, "ScaleRatio", [1, 0]),
                (view, "UseSheetScale", 2), (view, "UseParentScale", True),
                (view, "Position", [float("inf"), 1]), (view, "GetDependentViewCount", lambda *_: -1),
                (view, "PositionLocked", Mock(spec=[], side_effect=[False, True])),
                (self.doc, "GetUpdateStamp", Mock(spec=[], side_effect=[7, 7, 7, 7, 8]))):
            with self.subTest(name=name), patch.object(obj, name, bad):
                with self.assertRaises((RuntimeError, ValueError)):
                    self.run_study()

    def test_same_name_view_substitution_and_cycle(self):
        group = self.doc.GetViews[0]
        with patch.object(self.doc, "GetViews", Mock(spec=[], side_effect=[[group], [[*group[:-1], copy(group[-1])]]])):
            with self.assertRaisesRegex(RuntimeError, "drift"):
                self.run_study()
        self.views[0].GetBaseView, self.views[1].GetBaseView = self.views[1], self.views[0]
        with self.assertRaisesRegex(RuntimeError, "cyclic"):
            self.run_study()

    def test_target_identity_overlap_nonfinite_and_zero_ratio(self):
        frame = self.run_study()["snapshot"]
        key = dict(sheet="图纸1", view="front")
        for args in (dict(view="Front", ratio=[1, 2]), dict(sheet="other", ratio=[1, 1]),
                     dict(position_m=[float("nan"), 1]), dict(ratio=[1, True]), dict(ratio=[1, 0]),
                     dict(ratio=[1, 2], position_m=[1, 2]), {}):
            with self.subTest(args=args), self.assertRaises(RuntimeError):
                preflight(frame, **{**key, **args})
        self.assertEqual(preflight(frame, **key, position_m=[.18, .08])["blocked_by"], ["overlap"])
        self.assertIn("outside-sheet", preflight(frame, **key, ratio=[100, 1])["blocked_by"])

    def test_shutdown_log_never_supplies_or_overrides_exit_evidence(self):
        for log in ({"status": "unavailable"}, {"status": "time_correlated", "pen_shutdown_rcw": True}):
            for code in (0, 1):
                record = dict(naturally_signaled=True, worker_pid=17, cad_exit_code=code, worker_exit_code=code)
                worker = dict(worker_pid=17, business_complete=True, cad_exit_code=code, shutdown_log=log)
                self.assertTrue(runner.complete_observation(record, worker))
                self.assertFalse(runner.complete_observation(dict(record, forced=True), worker))
                self.assertFalse(runner.complete_observation(record, dict(worker, cad_exit_code=1-code)))
                self.assertFalse(runner.complete_observation(record, dict(worker, business_complete=False)))

    def test_separate_supervised_cases_stop_after_bad_generator_exit(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
                runner, "sys", Obj(platform="win32", version_info=(3, 14), version="3.14")), patch.dict(
                os.environ, RUNNER_ARCH="X64", GITHUB_SHA="a"*40), patch.object(
                runner, "machine_type", return_value=(0, 0x8664)), patch.object(
                runner, "cad_processes", return_value=[]), patch.object(runner, "run_case") as run:
            root = Path(directory).resolve()
            image = root / "SLDWORKS.exe"
            image.touch()
            template = root / "a.drwdot"
            template.touch()
            args = ["--view-preflight", "--expected-image", str(image), "--drawing-template", str(template),
                    "--fixtures", str(root / "fixtures"), "--output"]
            for ok in (True, False):
                run.reset_mock()
                run.return_value = {"observation_complete": True, "success": ok}
                self.assertEqual(runner.main([*args, str(root / str(ok))]), int(not ok))
                self.assertEqual([call.args[1] for call in run.call_args_list],
                                 ["generate", "view-reader"] if ok else ["generate"])
