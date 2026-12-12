import importlib.util
import json
import math
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest import mock


spec = importlib.util.spec_from_file_location(
    "multi_loop", Path(__file__).resolve().parents[1] / "scripts/ci/verify-multi-loop.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)

TRANSFORM = [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0]
AREA = 200 - 5 * math.pi


def profile():
    def point(x, y):
        return NS(X=x / 1000, Y=y / 1000, Z=0.)

    def line(x, y, u, v):
        return NS(_oleobj_=True, GetType=0, ConstructionGeometry=False,
                  GetStartPoint2=point(x, y), GetEndPoint2=point(u, v))

    def circle(x, y, radius):
        return NS(_oleobj_=True, GetType=1, ConstructionGeometry=False, IsCircle=1,
                  GetCenterPoint2=point(x, y), GetRadius=radius / 1000)

    return NS(Is3D=False, ModelToSketchTransform=NS(ArrayData=TRANSFORM),
              GetSketchContours=[NS(_oleobj_=True, IsClosed=True) for _ in range(3)],
              GetSketchSegments=[circle(-3, -1, 2), line(10, -5, -10, -5), line(-10, 5, -10, -5),
                                 circle(4, 2, 1), line(10, 5, -10, 5), line(10, -5, 10, 5)])


def metrics():
    return dict(solid_body_count=1, volume_mm3=2000 - 50 * math.pi,
                surface_area_mm2=1000 + 50 * math.pi,
                centroid_mm=dict(x=8 * math.pi / AREA, y=2 * math.pi / AREA, z=5))


def faces():
    def plane(normal, position, area, loops=1):
        return dict(surface_kind="plane", area_mm2=area, loop_count=loops,
                    surface_geometry=dict(plane=dict(outward_normal=normal, point_mm=position)))

    def cylinder(x, y, r):
        return dict(surface_kind="cylinder", area_mm2=math.tau * r * 10,
                    surface_geometry=dict(cylinder=dict(axis_point_mm=[x, y, 0],
                        radius_mm=r, axis_direction=[0, 0, -1])))

    return [plane([0, 0, -1], [0, 0, 0], AREA, 3), plane([0, 0, 1], [0, 0, 10], AREA, 3),
            plane([-1, 0, 0], [-10, 0, 0], 100), plane([1, 0, 0], [10, 0, 0], 100),
            plane([0, -1, 0], [0, -5, 0], 200), plane([0, 1, 0], [0, 5, 0], 200),
            cylinder(-3, -1, 2), cylinder(4, 2, 1)]


class MultiLoopNativeTests(unittest.TestCase):
    def test_entry_preflight_before_owned_host_and_one_shot(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(gate.runner, "run", return_value=1) as run:
            root = Path(tmp)
            image = root / "SLDWORKS.exe"
            image.touch()
            image.with_name("swconst.tlb").touch()
            args = ["--write-generated-part", "--output-dir", str(root / "new")]
            with mock.patch.object(gate.runner.owned, "EXPECTED_CI_IMAGE", str(image)):
                self.assertEqual(gate.main(args), 1)
                with self.assertRaises(FileExistsError):
                    gate.main(args)
                with mock.patch.object(gate, "validate_rectangle_with_holes", return_value=None):
                    with self.assertRaisesRegex(RuntimeError, "invalid fixture accepted"):
                        gate.main(args[:-1] + [str(root / "bad")])
            run.assert_called_once_with((root / "new").resolve(), image.with_name("swconst.tlb"),
                                        image, scenario=gate.run_case, label="multi-loop")
            report = json.loads((root / "new" / "preflight.json").read_text())
            self.assertEqual(set(report["rejected"]), {"wall-tangent", "hole-tangent", "overlap", "nested"})

    def test_host_mismatch_blocks_part(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(gate, "create_part_windows_with_handle") as create:
            with self.assertRaisesRegex(ValueError, "PID changed"):
                gate.run_case(NS(GetProcessID=99), Path(tmp), {}, "front", False, None,
                              {}, {"host": {"process_id": 100}}, {"document": None})
            create.assert_not_called()

    def test_segments_bijective_independent_of_order_and_direction(self):
        expected = gate.validate_rectangle_with_holes(**gate.fixture())
        self.assertTrue(gate.observe_sketch(profile(), expected)["passed"])
        for change in (
            lambda s: s.GetSketchContours.pop(),
            lambda s: setattr(s.GetSketchContours[0], "IsClosed", False),
            lambda s: setattr(s.GetSketchSegments[0], "ConstructionGeometry", True),
            lambda s: setattr(s.GetSketchSegments[0], "IsCircle", 0),
            lambda s: setattr(s.GetSketchSegments[0], "GetRadius", .001),
            lambda s: setattr(s.GetSketchSegments[0].GetCenterPoint2, "Z", .001),
            lambda s: s.GetSketchSegments.__setitem__(0, s.GetSketchSegments[3]),
            lambda s: s.GetSketchSegments.__setitem__(1, s.GetSketchSegments[2]),
        ):
            sketch = profile()
            change(sketch)
            with self.subTest(change=change), self.assertRaises((RuntimeError, ValueError)):
                gate.observe_sketch(sketch, expected)

    def test_wrong_solid_and_topology_rejected(self):
        expected = gate.validate_rectangle_with_holes(**gate.fixture())
        gate.verify_solid(metrics(), faces()[::-1], expected, depth_mm=10)
        for change in (
            lambda m, f: m.update(solid_body_count=True),
            lambda m, f: m.update(volume_mm3=2000),
            lambda m, f: m.update(surface_area_mm2=math.nan),
            lambda m, f: m["centroid_mm"].update(x=-m["centroid_mm"]["x"]),
            lambda m, f: f[0].update(loop_count=2),
            lambda m, f: f[2].update(loop_count=3),
            lambda m, f: f.pop(),
            lambda m, f: f.__setitem__(6, f[7]),
            lambda m, f: f[7]["surface_geometry"]["cylinder"].update(axis_direction=[1, 0, 0]),
            lambda m, f: f[7]["surface_geometry"]["cylinder"].update(axis_point_mm=[-4, 2, 0]),
        ):
            data, rows = metrics(), faces()
            change(data, rows)
            with self.subTest(change=change), self.assertRaises(RuntimeError):
                gate.verify_solid(data, rows, expected, depth_mm=10)

    def test_single_sketch_save_reopen_and_first_failure(self):
        for error in (None, "circle", "identity", "save", "writable", "depth", "readback", "bytes"):
            with tempfile.TemporaryDirectory() as tmp, self.subTest(error=error):
                self.exercise(Path(tmp), error)

    def exercise(self, root, error):
        path = root / "MultiLoop.SLDPRT"
        docs, case, live = [], {}, {"document": None}
        feature = object()
        sketch = profile()
        manager = NS(AddToDB=False, CreateLine=mock.Mock(), CreateCircleByRadius=mock.Mock())
        if error == "circle":
            manager.CreateCircleByRadius.return_value = None

        def document(reader):
            definition = NS(GetDepth=lambda forward: .02 if reader and error == "depth" else .01,
                            GetEndCondition=lambda forward: 0, ReverseDirection=False, BothDirections=False)
            boss = NS(GetTypeName2="Extrusion", GetDefinition=definition, GetNextFeature=None)
            doc = NS(GetTitle="MultiLoop", GetUpdateStamp=42, FirstFeature=boss,
                     ConfigurationManager=NS(ActiveConfiguration=NS(Name="Default")),
                     SketchManager=NS(ActiveSketch=None), Extension=NS(NeedsRebuild2=0),
                     GetSaveFlag=False, GetPathName=str(path), IsOpenedViewOnly=False,
                     IsOpenedReadOnly=reader and error != "writable")
            docs.append(doc)
            return doc

        def create(**kwargs):
            self.assertEqual(len(kwargs["create_segments"](manager)), 6)
            self.assertTrue(kwargs["verify_sketch"](sketch)["passed"])
            return dict(ok=True, model_to_sketch_transform=TRANSFORM), feature

        def close(title):
            self.assertEqual(title, "MultiLoop")
            docs.pop()
            if opened.called and error == "bytes":
                path.write_bytes(b"corrupt")

        def save(target, *, document):
            self.assertIs(document, docs[0])
            self.assertEqual(Path(target), path)
            path.write_bytes(b"x" * 1024)
            return dict(ok=True, api_saved=True, save_errors=0, save_warnings=int(error == "save"))

        def reopen(target, *, app, read_only):
            self.assertTrue(read_only and Path(target) == path and not docs)
            if error == "readback":
                sketch.GetSketchSegments[0].GetRadius = .003
            return dict(ok=True, api_errors=0, api_warnings=2), document(True)

        def topology(*args):
            rows = faces()
            return dict(ok=True, faces=rows), [NS(face=NS(GetLoopCount=r.pop("loop_count", None))) for r in rows]

        app = NS(GetProcessID=42, ActiveDoc=lambda: docs[0], GetDocumentCount=lambda: len(docs), GetDocuments=lambda: docs,
                 IsSame=lambda a, b: int(a is b), CloseDoc=mock.Mock(side_effect=close))
        opened = mock.Mock(side_effect=reopen)
        with mock.patch.multiple(gate,
            create_part_windows_with_handle=lambda **kw: (dict(ok=True), document(False)),
            _create_profile_sketch_windows_with_handle=mock.Mock(side_effect=create),
            extrude_sketch_windows_with_handle=mock.Mock(side_effect=lambda **kw: (dict(ok=True), docs[0].FirstFeature)),
            _owned_profile=lambda *a: (object() if error == "identity" else feature, [1], sketch),
            measure_part_windows=lambda **kw: dict(ok=True, metrics=metrics()),
            observe_part_faces_with_handles=topology,
            _diagnose_features=lambda *a: dict(healthy=True, truncated=False),
            save_as_native_windows=mock.Mock(side_effect=save), open_windows_document_with_handle=opened):
            args = (app, root, {"swEndCondBlind": 0}, "front", False, lambda label, f: f(), case,
                    {"host": {"process_id": 42}}, live)
            if error:
                with self.assertRaises(RuntimeError):
                    gate.run_case(*args)
            else:
                gate.run_case(*args)
                self.assertFalse(docs)
                self.assertEqual(case["open"]["api_warnings"], 2)
            self.assertEqual(case["success"], error is None)
            self.assertIs(live["document"], docs[0] if docs else None)
            gate._create_profile_sketch_windows_with_handle.assert_called_once()
            self.assertFalse(manager.AddToDB)
            self.assertEqual(manager.CreateLine.call_count, 4)
            self.assertEqual(manager.CreateCircleByRadius.call_args_list,
                             [mock.call(.004, .002, 0., .001), mock.call(-.003, -.001, 0., .002)]
                             [:1 if error == "circle" else 2])
            self.assertEqual(gate.extrude_sketch_windows_with_handle.call_count, int(error != "circle"))
            self.assertEqual(gate.save_as_native_windows.call_count, int(error not in ("circle", "identity")))
            self.assertEqual(opened.call_count, int(error not in ("circle", "identity", "save")))
            json.dumps(case, allow_nan=False)
