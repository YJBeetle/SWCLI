"""Portable protocol and geometry controls. No native pass is implied."""

import importlib.util
import json
import math
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest import mock

from swcli.hosts import windows_circle_positions as xy
from test_windows_dimensions import DiameterFixture
from dimension_configuration_values import single_configuration_values


def load_gate():
    script = Path(__file__).resolve().parents[1] / "scripts/ci/verify-circle-position.py"
    spec = importlib.util.spec_from_file_location("circle_position_gate", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CirclePositionTests(DiameterFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.radius = .003
        self.selection = []
        self.center = NS(X=.004, Y=.005, Z=0., GetSketch=self.sketch, GetID=(2, 3))
        self.arc.GetCenterPoint2 = self.center
        self.origin = NS(X=0., Y=0., Z=0., GetID=(0, 1))
        origin_sketch = self.origin.GetSketch = NS(GetSketchPoints2=[self.origin])
        for point in (self.origin, self.center):
            point.Select4 = lambda append, data, p=point: self.select(append, p)
        self.origin_feature = NS(GetID=1, GetTypeName2="OriginProfileFeature",
                                 GetSpecificFeature2=origin_sketch,
                                 GetNextFeature=self.feature, GetFirstSubFeature=None)
        self.feature.GetID = 2
        self.document.FirstFeature = self.origin_feature
        self.document.GetConfigurationNames = ("Default",)
        self.document.GetConfigurationCount = 1
        self.document.GetUpdateStamp = 11
        self.document.IsOpenedReadOnly = self.document.IsOpenedViewOnly = False
        self.document.GetPathName = ""
        self.document.SelectionManager = NS(
            GetSelectedObjectCount2=lambda mark: len(self.selection),
            GetSelectedObject6=lambda index, mark: self.selection[index-1],
        )
        self.document.ClearSelection2 = lambda all_: self.selection.clear()
        self.app.ActiveDoc = self.document
        self.app.GetDocumentCount = 1
        self.dimension.GetType = 0
        self.displays = [NS(Type2=6, GetDimension2=lambda index: self.dimension)]
        self.feature.GetFirstDisplayDimension = lambda: self.displays[0]
        self.feature.GetNextDisplayDimension = self.next_display
        self.writes = []
        self.document.AddHorizontalDimension2 = mock.Mock(side_effect=lambda *a: self.add("X", 11))
        self.document.AddVerticalDimension2 = mock.Mock(side_effect=lambda *a: self.add("Y", 12))
        self.document.EditRebuild3 = mock.Mock(spec=[], return_value=True)
        self.cut = NS(GetTypeName2="Cut")
        self.diagnostics = dict(healthy=True, truncated=False)
        for key, value in (("_variant", lambda k, v: None),
                           ("_annotation_location", lambda *a: (0., 0., 0.)),
                           ("_diagnose_features", lambda *a: self.diagnostics)):
            patch = mock.patch.object(xy, key, value)
            patch.start()
            self.addCleanup(patch.stop)

    def next_display(self, current):
        index = next(i for i, d in enumerate(self.displays) if d is current) + 1
        return self.displays[index] if index < len(self.displays) else None

    def select(self, append, point):
        self.assertEqual(append, bool(self.selection))
        self.selection.append(point)
        return True

    def add(self, axis, kind):
        self.assertEqual(self.selection, [self.origin, self.center])
        self.assertFalse(self.preference)
        self.assertIs(self.manager.ActiveSketch, self.sketch)

        def write(value, config, names):
            self.writes.append((axis, value, config))
            setattr(self.center, axis, value)
            self.document.GetUpdateStamp += 1
            return 0

        param = NS(GetType=0, GetFeatureOwner=self.feature, DrivenState=2,
                   IsDesignTableDimension=False, FullName="D" + axis + "@sketch@part",
                   ReadOnly=False, SetSystemValue3=mock.Mock(side_effect=write),
                   GetSystemValue3=single_configuration_values(lambda name: getattr(self.center, axis)))
        display = NS(Type2=kind, GetDimension2=lambda index: param)
        self.displays.append(display)
        return display

    def create(self):
        return xy.create_circle_position_dimensions(app=self.app, document=self.document,
                                                   sketch_feature=self.feature, diameter=self.dimension)

    def ready(self):
        result, self.handles = self.create()
        self.assertTrue(result["ok"], result)
        self.assertIsNone(self.manager.ActiveSketch)
        self.assertTrue(self.preference)
        self.assertFalse(self.selection)
        self.feature.GetOwnerFeature = self.cut
        self.displays.reverse()
        json.dumps(result)

    def move(self, **kwargs):
        args = dict(app=self.app, document=self.document, sketch_feature=self.feature,
                    handles=self.handles, axis="x", value_mm=8, expected_stamp=11,
                    expected_configuration="Default")
        return xy.move_circle_axis(**{**args, **kwargs})

    def inspect(self):
        return xy.inspect_reopened_circle(app=self.app, document=self.document,
                                          sketch_feature=self.feature)

    def test_create_cut_drive_each_axis_then_read_without_prior_handles(self):
        self.ready()
        first = self.move()
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["after"]["geometry_mm"],
                         {"center_x": 8, "center_y": 5, "diameter": 6})
        self.assertFalse(self.move(axis="y", value_mm=7)["ok"])  # old stamp
        second = self.move(axis="y", value_mm=7, expected_stamp=12)
        self.assertTrue(second["ok"], second)
        self.assertEqual(self.writes, [("X", .008, 1), ("Y", .007, 1)])
        self.assertEqual(self.document.EditRebuild3.call_count, 2)
        self.assertFalse(self.inspect()["ok"])
        self.document.IsOpenedReadOnly = True
        self.document.GetPathName = "generated.SLDPRT"
        self.handles.clear()
        self.displays.reverse()
        opened = self.inspect()
        self.assertTrue(opened["ok"], opened)
        self.assertEqual(opened["geometry_mm"], {"center_x": 8, "center_y": 7, "diameter": 6})
        self.assertEqual(len(self.writes), 2)
        json.dumps([first, second, opened])

    def test_second_creation_failure_restores_edit_prompt_and_reports_partial_result(self):
        self.document.AddVerticalDimension2.side_effect = RuntimeError("native failure")
        result, handles = self.create()
        self.assertFalse(result["ok"])
        self.assertEqual(set(result["created"]), {"center_x"})
        self.assertTrue(result["modification_may_have_happened"])
        self.assertFalse(handles)
        self.assertTrue(self.preference)
        self.assertFalse(self.selection)
        self.assertIsNone(self.manager.ActiveSketch)

    def test_cleanup_failure_keeps_first_error_and_withholds_handles(self):
        self.document.AddVerticalDimension2.side_effect = RuntimeError("first error")
        self.manager.InsertSketch.side_effect = RuntimeError("cleanup error")
        result, handles = self.create()
        self.assertIn("first error", result["error"]["message"])
        self.assertEqual(result["cleanup_errors"][0]["stage"], "exit-sketch")
        self.assertFalse(handles)
        self.assertTrue(self.preference)

    def test_wrong_selected_point_rejected_before_dimension_creation(self):
        self.document.SelectionManager.GetSelectedObject6 = lambda i, m: self.center
        result, handles = self.create()
        self.assertFalse(result["ok"])
        self.assertFalse(handles)
        self.document.AddHorizontalDimension2.assert_not_called()
        self.assertTrue(self.preference)

    def test_existing_selection_and_duplicate_dimensions_preserved(self):
        self.selection.append(self.center)
        self.assertFalse(self.create()[0]["ok"])
        self.assertEqual(self.selection, [self.center])
        self.selection.clear()
        self.ready()
        self.feature.GetOwnerFeature = None
        self.assertFalse(self.create()[0]["ok"])
        self.document.AddHorizontalDimension2.assert_called_once()

    def test_invalid_targets_or_stale_requests_never_write(self):
        self.ready()
        for value in (True, "8", None, 0, -1, 1e-9, math.inf, math.nan, 10**1000, 4, 17, 20):
            self.assertFalse(self.move(value_mm=value)["ok"])
        for args in (dict(axis="z"), dict(axis="y", value_mm=12), dict(expected_stamp=True),
                     dict(expected_stamp=12), dict(expected_configuration="Other"), dict(handles=None),
                     dict(handles={"center_x": self.handles["center_x"]}),
                     dict(handles=dict(self.handles, center_x=self.handles["center_y"]))):
            self.assertFalse(self.move(**args)["ok"])
        self.assertFalse(self.writes)

    def test_controlled_unrelated_and_ambiguous_states_never_write(self):
        self.ready()
        for obj, field, value in (
            (self.document, "GetConfigurationCount", 2),
            (self.document, "GetConfigurationNames", ["Other"]),
            (self.document.Extension, "NeedsRebuild2", 1),
            (self.document, "IsOpenedReadOnly", True), (self.document, "IsOpenedViewOnly", True),
            (self.document, "GetPathName", "existing.SLDPRT"), (self.app, "GetDocumentCount", 2),
            (self.app, "ActiveDoc", object()), (self.manager, "ActiveSketch", self.sketch),
            (self.feature, "GetOwnerFeature", None), (self.dimension, "DrivenState", 1),
            (self.arc, "ConstructionGeometry", True), (self.arc, "IsCircle", 0),
            (self.handles["center_x"], "ReadOnly", True),
            (self.handles["center_y"], "IsDesignTableDimension", True),
            (self.handles["center_y"], "GetFeatureOwner", object()),
            (self.handles["center_x"], "GetSystemValue3", lambda *a: (.003,)),
            (self.center, "X", -.004), (self.displays[0], "Type2", 11),
            (self.feature, "GetNextDisplayDimension", lambda d: d),
        ):
            with self.subTest(field=field), mock.patch.object(obj, field, value):
                self.assertFalse(self.move()["ok"])
        self.native_equations(1, '"DX@sketch" = 4')
        self.assertFalse(self.move()["ok"])
        self.assertFalse(self.writes)
        self.document.EditRebuild3.assert_not_called()

    def test_nonzero_and_boolean_status_no_retry_or_rebuild(self):
        self.ready()
        setter = self.handles["center_x"].SetSystemValue3
        for status in (False, 1, None):
            setter.side_effect = lambda *a: status
            result = self.move()
            self.assertFalse(result["ok"])
            self.assertTrue(result["modification_may_have_happened"])
            self.assertIs(result["native_status"], status)
        self.assertEqual(setter.call_count, 3)
        self.document.EditRebuild3.assert_not_called()

    def test_drift_rebuild_and_partial_diagnostics_fail_closed(self):
        self.ready()
        for effect in (
            lambda: False,
            lambda: setattr(self.center, "Y", .009) or True,
            lambda: setattr(self, "radius", .004) or True,
            lambda: setattr(self.document.Extension, "NeedsRebuild2", 1) or True,
            lambda: self.diagnostics.update(truncated=True) or True,
            lambda: self.diagnostics.update(healthy=False) or True,
        ):
            self.center.X, self.center.Y, self.radius = .004, .005, .003
            self.document.GetUpdateStamp = 11
            self.document.Extension.NeedsRebuild2 = 0
            self.diagnostics.update(healthy=True, truncated=False)
            self.document.EditRebuild3.side_effect = effect
            result = self.move()
            self.assertFalse(result["ok"])
            self.assertTrue(result["modification_may_have_happened"])
        self.assertEqual(len(self.writes), 6)


class GateTests(unittest.TestCase):
    def test_stale_or_mirrored_hole_fails_even_with_exact_volume_and_area(self):
        gate = load_gate()
        area = math.pi * 9
        ratio = -area / (1200 - area)
        metrics = dict(solid_body_count=1, volume_mm3=(1200 - area)*10,
                       surface_area_mm2=3800 - 2*area + 60*math.pi,
                       centroid_mm=dict(x=8*ratio, y=7*ratio, z=5))
        gate.verify_solid(metrics, 8, 7)
        for x, y in ((4, 5), (-8, 7), (8, -7), (7, 8)):
            with self.assertRaisesRegex(RuntimeError, "centroid"):
                gate.verify_solid(metrics, x, y)

    def test_gate_rejects_reused_output_before_launch(self):
        gate = load_gate()
        import tempfile
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(gate, "run") as launch:
            root = Path(directory)
            (root / "swconst.tlb").touch()
            (root / "SLDWORKS.exe").touch()
            with self.assertRaises(FileExistsError):
                gate.main(["--write-generated-part", "--swconst", str(root / "swconst.tlb"),
                           "--cad-image", str(root / "SLDWORKS.exe"), "--output-dir", directory])
            launch.assert_not_called()

    def test_reopen_requires_same_file_clean_real_readonly_and_unchanged_bytes(self):
        import tempfile
        gate = load_gate()
        for failure in ("wrong-file", "writable", "view-only", "dirty", "changed", None):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                path = root / "circle-position.SLDPRT"
                other = root / "other.SLDPRT"
                other.write_bytes(b"other")
                created = NS(GetTitle="generated")
                reopened = NS(GetTitle="generated", IsOpenedReadOnly=failure != "writable",
                              IsOpenedViewOnly=failure == "view-only", GetSaveFlag=failure == "dirty",
                              GetPathName=str(other if failure == "wrong-file" else path))
                app = NS(CloseDoc=mock.Mock(), GetDocumentCount=0, GetDocuments=None)

                def write(*args):
                    path.write_bytes(b"saved")
                    return "Default"

                def verify(*args):
                    if failure == "changed":
                        path.write_bytes(b"modified")

                case = {}
                with mock.patch.multiple(
                    gate,
                    create_part_windows_with_handle=lambda **kwargs: ({"ok": True}, created),
                    write_fixture=write,
                    open_windows_document_with_handle=lambda *a, **kw: (
                        {"ok": True, "api_errors": 0}, reopened),
                    _state=lambda doc: ({"configuration": "Default"}, None),
                    verify_stage=verify,
                ):
                    args = (app, root, {}, "front", False, lambda name, f: f(), case, {}, {})
                    if failure:
                        with self.assertRaises(RuntimeError):
                            gate.run_case(*args, profile_kind="circle")
                        self.assertFalse(case["success"])
                    else:
                        gate.run_case(*args, profile_kind="circle")
                        self.assertTrue(case["success"])
                        self.assertEqual(app.CloseDoc.call_count, 2)

    def test_one_native_axis_failure_stops_before_save(self):
        gate = load_gate()
        created = lambda **kw: ({"ok": True}, object())
        position = lambda **kw: ({"ok": True, "after": {"state": {"configuration": "Default"}}}, {})
        for failed_axis in ("x", "y", None):
            with self.subTest(failed_axis=failed_axis):
                moves = []
                stages = []

                def move(**kw):
                    moves.append((kw["axis"], kw["value_mm"]))
                    return {"ok": kw["axis"] != failed_axis}

                save = mock.Mock(return_value={"ok": True, "save_errors": 0, "save_warnings": 0})
                with mock.patch.multiple(
                    gate,
                    create_rectangle_sketch_windows_with_handle=created,
                    extrude_sketch_windows_with_handle=created,
                    create_circle_sketch_windows_with_handle=created,
                    create_circle_diameter_windows_with_handle=created,
                    create_circle_position_dimensions=position,
                    cut_extrude_sketch_windows_with_handle=created,
                    _state=lambda doc: ({"update_stamp": 1}, None),
                    move_circle_axis=move,
                    verify_stage=lambda *a, **kw: stages.append(a[-2:]),
                    save_as_native_windows=save,
                ):
                    args = (object(), NS(EditRebuild3=True), {}, lambda n, f: f(), {}, "test.SLDPRT")
                    if failed_axis:
                        with self.assertRaisesRegex(RuntimeError, "hole edit failed on " + failed_axis):
                            gate.write_fixture(*args)
                        save.assert_not_called()
                    else:
                        gate.write_fixture(*args)
                        save.assert_called_once()
                        self.assertEqual(stages, [(4, 5), (8, 5), (8, 7)])
                    self.assertEqual(moves, [("x", 8)] if failed_axis == "x" else [("x", 8), ("y", 7)])

    def test_cad_exit_is_independent_of_harness_result(self):
        import tempfile
        gate = load_gate()
        for status, rc, expected in ((0, 0, 0), (1, 0, 1), (None, 0, 1), (0, 1, 1)):
            handle = mock.Mock()
            def harness(*args, case_runner, **kwargs):
                case_runner(NS(GetProcessID=9))
                return rc

            with tempfile.TemporaryDirectory() as directory, mock.patch.dict(
                "sys.modules", win32process=NS(GetExitCodeProcess=lambda h: status)
            ), mock.patch.object(gate.harness, "run", harness), mock.patch.object(
                gate.owned, "capture", return_value=(handle, {"pid": 9})
            ), mock.patch.object(gate.owned, "exited", side_effect=[False, status is not None]), mock.patch.object(
                gate, "session", return_value=17
            ), mock.patch.object(
                gate, "run_case"
            ):
                root = Path(directory)
                self.assertEqual(gate.run(root, "swconst", "image"), expected)
                receipt = json.loads((root / "exit.json").read_text())
                self.assertEqual(receipt["cad_exit"], status)
                self.assertEqual(receipt["harness_exit"], rc)
                handle.Close.assert_called_once()
                admission = json.loads((root / "admission.json").read_text())
                self.assertEqual(admission["worker_session"], 17)
                self.assertEqual(admission["cad_session"], 17)
                trace = (root / "native-call.jsonl").read_text().splitlines()
                self.assertEqual([json.loads(row)["phase"] for row in trace],
                                 ["begin", "begin", "end", "end"])

    def test_foreign_session_never_admitted(self):
        import tempfile
        gate = load_gate()
        handle = mock.Mock()

        def harness(*args, case_runner, **kwargs):
            with self.assertRaisesRegex(RuntimeError, "session differs"):
                case_runner(NS(GetProcessID=9))
            return 1

        with tempfile.TemporaryDirectory() as directory, mock.patch.dict(
            "sys.modules", win32process=NS(GetExitCodeProcess=lambda h: 0)
        ), mock.patch.object(gate.harness, "run", harness), mock.patch.object(
            gate.owned, "capture", return_value=(handle, {"pid": 9})
        ), mock.patch.object(gate.owned, "exited", return_value=True), mock.patch.object(
            gate, "session", side_effect=(17, 2)
        ), mock.patch.object(gate, "run_case") as run_case:
            root = Path(directory)
            self.assertEqual(gate.run(root, "swconst", "image"), 1)
            run_case.assert_not_called()
            self.assertFalse((root / "admission.json").exists())
            handle.Close.assert_called_once()
