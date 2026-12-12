import importlib.util
import json
import math
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest import mock

from swcli.contour_geometry import validate_contour
from swcli.hosts import windows_contours as adapter


spec = importlib.util.spec_from_file_location(
    "contour_native", Path(__file__).resolve().parents[1] / "scripts/ci/gate_support/contour_native.py")
native = importlib.util.module_from_spec(spec)
spec.loader.exec_module(native)


def call(name, action):
    return action()


def point(x, y):
    return NS(X=x / 1000, Y=y / 1000, Z=0.0)


def fixture():
    # Native order and both arc and line directions differ from the input.
    def line(a, b):
        return NS(_oleobj_=True, GetType=0, ConstructionGeometry=False, GetLength=0.02,
                  GetStartPoint2=point(*a), GetEndPoint2=point(*b))

    def arc(x):
        sign = 1 if x > 0 else -1
        return NS(_oleobj_=True, GetType=1, ConstructionGeometry=False, GetLength=0.005 * math.pi,
                  GetStartPoint2=point(x, 5 * sign), GetEndPoint2=point(x, -5 * sign),
                  IsCircle=0, GetRotationDir=-1, GetRadius=0.005, GetCenterPoint2=point(x, 0))

    return NS(Is3D=False, GetSketchContours=[NS(_oleobj_=True, IsClosed=True)],
              GetSketchSegments=[arc(-10), arc(10), line((-10, 5), (10, 5)), line((-10, -5), (10, -5))])


class ContourNativeTests(unittest.TestCase):
    def test_native_identity_ignores_order_but_requires_correct_direction(self):
        for clockwise in (True, False):
            expected = validate_contour(**native.capsule(clockwise))
            result = native.observe_contour(fixture(), expected)
            self.assertTrue(result["passed"])
            self.assertEqual([row["kind"] for row in result["segments"]], [0, 1, 0, 1])
            json.dumps(result, allow_nan=False)

    def test_bad_observation_cannot_pass_closed_loop(self):
        for change in (
            lambda s: setattr(s, "Is3D", True),
            lambda s: setattr(s, "GetSketchContours", []),
            lambda s: setattr(s.GetSketchContours[0], "IsClosed", 1),
            lambda s: s.GetSketchSegments.pop(),
            lambda s: s.GetSketchSegments.__setitem__(0, s.GetSketchSegments[1]),
            lambda s: setattr(s.GetSketchSegments[0], "GetRotationDir", 1),
            lambda s: setattr(s.GetSketchSegments[0], "IsCircle", 1),
            lambda s: setattr(s.GetSketchSegments[0], "GetRadius", 0.006),
            lambda s: setattr(s.GetSketchSegments[0], "GetLength", 0.1),
            lambda s: setattr(s.GetSketchSegments[0], "GetType", True),
            lambda s: setattr(s.GetSketchSegments[0], "ConstructionGeometry", True),
            lambda s: setattr(s.GetSketchSegments[0].GetCenterPoint2, "X", math.nan),
            lambda s: setattr(s.GetSketchSegments[0].GetCenterPoint2, "X", -0.011),
            lambda s: setattr(s.GetSketchSegments[0].GetStartPoint2, "Z", 0.001),
            lambda s: setattr(s.GetSketchSegments[0].GetEndPoint2, "Y", 0.003),
        ):
            sketch = fixture()
            change(sketch)
            with self.subTest(change=change), self.assertRaises(ValueError):
                native.observe_contour(sketch, validate_contour(**native.capsule(False)))

    def test_sketch_local_meters_direction_and_first_failure(self):
        for clockwise, sign in ((False, 1), (True, -1)):
            manager = mock.Mock()
            expected = validate_contour(**native.capsule(clockwise))
            adapter._create_segments(manager, expected, call)
            self.assertEqual(manager.CreateArc.call_count, 2)
            self.assertEqual(manager.CreateLine.call_count, 2)
            self.assertEqual(manager.CreateArc.call_args_list[0], mock.call(
                .01, 0, 0, .01, -.005 * sign, 0, .01, .005 * sign, 0, sign))
        manager = NS(AddToDB=False, CreateLine=mock.Mock(), CreateArc=mock.Mock(return_value=None))
        with self.assertRaisesRegex(ValueError, "CreateArc"):
            adapter._create_without_inference(manager, lambda: adapter._create_segments(manager, expected, call),
                                             [], native_method="CreateArc", shape="contour")
        self.assertFalse(manager.AddToDB)
        self.assertEqual(manager.CreateLine.call_count, 1)
        self.assertEqual(manager.CreateArc.call_count, 1)

    def test_restoration_failure_retains_handle_and_blocks_extrusion(self):
        feature = object()

        def lifecycle(**kwargs):
            kwargs["create_segments"](object())
            return dict(ok=True), feature

        def restore_error(manager, action, warnings, **kwargs):
            warnings.append(dict(code="sketch-creation-mode-restore-failed"))

        with mock.patch.object(adapter, "_create_without_inference", side_effect=restore_error), \
             mock.patch.object(adapter, "_create_profile_sketch_windows_with_handle", side_effect=lifecycle):
            result, actual = native._create_profile(None, None, "front", validate_contour(**native.capsule(True)), call)
        self.assertIs(actual, feature)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["type"], "SketchStateRestoreFailed")

    def test_no_part_or_write_for_bad_host_and_input(self):
        with mock.patch.object(native, "create_part_windows_with_handle") as create:
            for pid, count, plane in ((12, 0, "front"), (13, 1, "top"), (13, 0, "invalid")):
                with self.assertRaises(ValueError):
                    native.probe_capsule(app=NS(GetProcessID=pid, GetDocumentCount=count),
                                         admitted_pid=13, plane=plane, clockwise=True,
                                         call=call, case={}, live=dict(document=None))
            create.assert_not_called()

    def test_capsule_probe_checks_absorption_and_independent_solid_measurements(self):
        app = NS(GetProcessID=13, GetDocumentCount=0, IsSame=lambda a, b: int(a is b))
        doc, profile, boss = object(), object(), object()
        for error in (None, "owner", "volume", "surface", "count"):
            case, live = {}, dict(document=None)
            metrics = dict(volume_mm3=2000 + 250 * math.pi, surface_area_mm2=800 + 150 * math.pi,
                           solid_body_count=1)
            if error in ("volume", "surface", "count"):
                metrics[dict(volume="volume_mm3", surface="surface_area_mm2", count="solid_body_count")[error]] += 1
            with mock.patch.multiple(native,
                create_part_windows_with_handle=mock.Mock(return_value=(dict(ok=True), doc)),
                _create_profile=mock.Mock(return_value=(dict(ok=True), profile)),
                extrude_sketch_windows_with_handle=mock.Mock(return_value=(dict(ok=True), boss)),
                _owned_profile=mock.Mock(return_value=(object() if error == "owner" else profile, [], fixture())),
                measure_part_windows=mock.Mock(return_value=dict(ok=True, metrics=metrics)),
            ):
                kwargs = dict(app=app, admitted_pid=13, plane="front", clockwise=False,
                              call=call, case=case, live=live)
                if error:
                    with self.subTest(error=error), self.assertRaises(ValueError):
                        native.probe_capsule(**kwargs)
                else:
                    native.probe_capsule(**kwargs)
                self.assertEqual(case["geometry_verified"], error is None)
                self.assertFalse(case["full_acceptance_eligible"])
                self.assertIs(live["document"], doc)
                json.dumps(case, allow_nan=False)


class ContourSmokeTests(unittest.TestCase):
    def test_wrong_host_and_existing_output_refused_before_creation(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(native, "probe_capsule") as probe:
            with self.assertRaisesRegex(ValueError, "PID changed"):
                native.run_smoke(NS(GetProcessID=99), root, admitted_pid=10)
            with self.assertRaises(FileExistsError):
                native.run_smoke(None, root, admitted_pid=10)
            probe.assert_not_called()

    def test_save_close_reopen_controls(self):
        for error in (None, "save", "close", "read_only", "direction", "bytes", "metric", "cleanup"):
            with self.subTest(error=error), tempfile.TemporaryDirectory() as root:
                self.exercise(Path(root).resolve(), error)

    def exercise(self, root, error):
        output = root / "contour-smoke"
        target = output / "Contour.SLDPRT"
        docs = []
        transform = [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0]
        sketch = fixture()
        sketch.ModelToSketchTransform = NS(ArrayData=transform)
        if error == "direction":
            sketch.GetSketchSegments[0].GetRotationDir = 1
        boss = NS(GetTypeName2="Extrusion", GetNextFeature=None,
                  GetDefinition=NS(GetDepth=lambda forward: .01, GetEndCondition=lambda forward: 0,
                                   ReverseDirection=False, BothDirections=False))

        def document():
            return NS(GetTitle="Contour", GetUpdateStamp=42, ConfigurationManager=NS(
                ActiveConfiguration=NS(Name="Default")), SketchManager=NS(ActiveSketch=None),
                FirstFeature=boss, Extension=NS(NeedsRebuild2=0), GetSaveFlag=False,
                IsOpenedReadOnly=error != "read_only", IsOpenedViewOnly=False, GetPathName=str(target))

        def create(case, live, **kwargs):
            docs.append(document())
            live["document"] = docs[0]
            case.update(profile=dict(model_to_sketch_transform=transform), input=native.capsule(False))

        def save(path, *, document):
            self.assertIs(document, docs[0])
            self.assertEqual(Path(path), target)
            target.write_bytes(b"X" * 1024)
            return dict(ok=True, api_saved=True, save_errors=0, save_warnings=int(error in ("save", "cleanup")))

        def close(title):
            self.assertEqual(title, "Contour")
            if error == "cleanup":
                raise RuntimeError("secondary error")
            if error != "close":
                docs.pop()
            if error == "bytes" and opened.called:
                target.write_bytes(b"Y" * 1024)

        def reopen(path, *, app, read_only):
            self.assertFalse(docs)
            self.assertTrue(read_only)
            self.assertEqual(Path(path), target)
            docs.append(document())
            return dict(ok=True, api_errors=0, api_warnings=2), docs[0]

        app = NS(GetProcessID=13, GetDocumentCount=lambda: len(docs), GetDocuments=lambda: docs,
                 IsSame=lambda a, b: int(a is b), CloseDoc=mock.Mock(side_effect=close))
        metrics = dict(volume_mm3=2000 + 250 * math.pi + int(error == "metric"),
                       surface_area_mm2=800 + 150 * math.pi, solid_body_count=1)
        opened = mock.Mock(side_effect=reopen)
        with mock.patch.multiple(native, probe_capsule=create, save_as_native_windows=mock.Mock(side_effect=save),
            open_windows_document_with_handle=opened,
            _owned_profile=mock.Mock(return_value=(object(), [1], sketch)),
            _diagnose_features=mock.Mock(return_value=dict(healthy=True, truncated=False)),
            measure_part_windows=mock.Mock(return_value=dict(ok=True, metrics=metrics))):
            if error:
                with self.assertRaises(ValueError):
                    native.run_smoke(app, root, admitted_pid=13)
            else:
                result = native.run_smoke(app, root, admitted_pid=13)
                self.assertTrue(result["success"])
                self.assertFalse(result["full_acceptance_eligible"])
                self.assertEqual(result["case"]["sha256"], result["case"]["final_sha256"])
                self.assertEqual(result["case"]["open"]["api_warnings"], 2)
                self.assertTrue(result["case"]["readback"]["contour"]["native_closed"])
                self.assertFalse(docs)
            native.save_as_native_windows.assert_called_once()
            self.assertEqual(opened.call_count, int(error not in ("save", "close", "cleanup")))
            self.assertEqual(app.CloseDoc.call_count, opened.call_count + 1)
        report = json.loads((output / "report.json").read_text())
        self.assertEqual(report["success"], not error)
        if error == "cleanup":
            self.assertIn("save failed", report["failure"]["message"])
            self.assertEqual(report["cleanup_errors"], ["secondary error"])
        trace = [json.loads(row) for row in (output / "trace.jsonl").read_text().splitlines()]
        self.assertEqual(sum(r["call"] == "save" and r["phase"] == "begin" for r in trace), 1)
