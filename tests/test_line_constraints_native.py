"""No CAD launch. Exercise the gate with synthetic late-bound entity and relation graphs."""
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest import mock

from swcli.hosts import windows_line_constraints as adapter
from swcli.hosts.windows_dimensions import _DimensionError

spec = importlib.util.spec_from_file_location(
    "line_constraints", Path(__file__).resolve().parents[1] / "scripts/ci/verify-line-constraints.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


def call(name, fn):
    return fn()


class Fixture:
    def __init__(self):
        self.app = NS(IsSame=lambda a, b: int(a is b))
        self.lines, self.relations = [], []
        self.counts = {}
        self.manager = NS(GetRelations=lambda kind: self.relations or None,
                          GetRelationsCount=lambda kind: self.counts.get(kind, len(self.relations) if not kind else 0),
                          AddRelation=mock.Mock(side_effect=self.add))
        self.sketch = NS(Is3D=False, GetConstrainedStatus=2, GetSketchSegments=self.lines,
                         RelationManager=self.manager)
        self.drawing = NS(ActiveSketch=self.sketch, AddToDB=False, CreateLine=self.line)

    def line(self, x, y, z, u, v, w):
        index = len(self.lines)
        a = NS(GetSketch=self.sketch, GetID=(2 * index, 0), Type=0, X=x, Y=y, Z=z)
        b = NS(GetSketch=self.sketch, GetID=(2 * index + 1, 0), Type=0, X=u, Y=v, Z=w)
        line = NS(_oleobj_=True, GetSketch=self.sketch, GetID=(index, 0), GetType=0,
                  ConstructionGeometry=False, GetStartPoint2=a, GetEndPoint2=b)
        self.lines.append(line)
        return line

    def add(self, entities, kind, solve=True):
        line, = entities
        if solve:
            axis = "Y" if kind == 4 else "X"
            setattr(line.GetEndPoint2, axis, getattr(line.GetStartPoint2, axis))
        rel = NS(_oleobj_=True, GetRelationType=kind, Suppressed=False, GetEntitiesCount=1,
                 GetEntitiesType=(3,), GetEntities=entities, GetDefinitionEntities2=entities)
        self.relations.append(rel)
        return rel

    def create(self):
        evidence = {}
        with mock.patch.object(adapter, "_variant", side_effect=lambda name, items: items):
            gate.create(self.app, self.drawing, call, evidence)
        return evidence


class LineConstraintTests(unittest.TestCase):
    def test_private_entry_new_output_and_no_attach(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(gate.runner, "run", return_value=1) as run:
            image = Path(tmp) / "SLDWORKS.exe"
            image.touch()
            image.with_name("swconst.tlb").touch()
            output = image.parent / "out"
            args = ["--write-generated-part", "--output-dir", str(output)]
            with mock.patch.object(gate.runner.owned, "EXPECTED_CI_IMAGE", str(image)):
                self.assertEqual(gate.main(args), 1)
                with self.assertRaises(FileExistsError):
                    gate.main(args)
            run.assert_called_once_with(output.resolve(), image.with_name("swconst.tlb"), image,
                                        scenario=gate.run_case, label="line-constraints")
            with mock.patch.object(gate, "create_part_windows_with_handle") as make:
                with self.assertRaisesRegex(ValueError, "PID changed"):
                    gate.run_case(NS(GetProcessID=42), output, {}, "front", False, call, {},
                                  {"host": {"process_id": 1, "revision": "33.5.0"}}, {"document": None})
                make.assert_not_called()

    def test_two_solved_lines_with_independent_rediscovery(self):
        f = Fixture()
        evidence = f.create()
        json.dumps(evidence, allow_nan=False)
        self.assertFalse(f.drawing.AddToDB)
        self.assertEqual([evidence[s]["counts"]["swAll"] for s in
                          ("before_horizontal", "after_horizontal", "before_vertical", "after_vertical")],
                         [0, 1, 1, 2])
        self.assertEqual([args[1] for args, _ in f.manager.AddRelation.call_args_list], [4, 5])
        other = Fixture()
        other.create()
        other.lines.reverse()
        other.relations.reverse()
        other.lines[0].GetID = (98, 0)
        reference = evidence["after_vertical"]["lines"]
        gate.observe(other.app, other.sketch, gate.KINDS, {}, reference=reference)
        other.lines[0].GetEndPoint2.Y += .0001
        with self.assertRaisesRegex(RuntimeError, "drift"):
            gate.observe(other.app, other.sketch, gate.KINDS, {}, reference=reference)

    def test_invalid_state_stops_before_add(self):
        for counts, solver in (({0: 1}, 2), ({1: 1}, 2), ({2: 1}, 2), ({3: 1}, 2),
                               ({0: False}, 2), ({}, 3), ({}, 4), ({}, 1)):
            with self.subTest(counts=counts, solver=solver):
                f = Fixture()
                f.counts = counts
                f.sketch.GetConstrainedStatus = solver
                with self.assertRaises(RuntimeError):
                    f.create()
                f.manager.AddRelation.assert_not_called()

    def test_degenerate_external_or_shared_points_rejected_before_add(self):
        for change in ("collapsed", "nonfinite", "foreign", "shared", "foreign-point", "construction"):
            with self.subTest(change=change):
                f = Fixture()

                def damaged(*args):
                    line = f.line(*args)
                    if change == "collapsed":
                        line.GetEndPoint2 = line.GetStartPoint2
                    elif change == "nonfinite":
                        line.GetEndPoint2.Y = float("nan")
                    elif change == "foreign":
                        line.GetSketch = object()
                    elif change == "shared":
                        line.GetStartPoint2.GetID = (0, 0)
                    elif change == "foreign-point":
                        line.GetStartPoint2.GetSketch = object()
                    else:
                        line.ConstructionGeometry = True
                    return line

                f.drawing.CreateLine = damaged
                error = (_DimensionError if change.startswith("foreign") else
                         ValueError if change == "nonfinite" else RuntimeError)
                with self.assertRaises(error):
                    f.create()
                f.manager.AddRelation.assert_not_called()

    def test_missing_or_unsolved_first_write_never_retried(self):
        for callback in (lambda *args: None, lambda *args: f.add(*args, solve=False)):
            f = Fixture()
            f.manager.AddRelation.side_effect = callback
            with self.assertRaises(RuntimeError):
                f.create()
            f.manager.AddRelation.assert_called_once()

    def test_wrong_relation_evidence(self):
        for key, value in (("Suppressed", True), ("GetEntitiesType", (2,)),
                           ("GetEntitiesCount", 2), ("GetRelationType", 5),
                           ("GetEntities", None), ("GetDefinitionEntities2", None)):
            with self.subTest(key=key):
                f = Fixture()
                f.create()
                setattr(f.relations[0], key, value if value is not None else (f.lines[1],))
                with self.assertRaises(RuntimeError):
                    gate.observe(f.app, f.sketch, gate.KINDS, {})
        f = Fixture()
        f.create()
        f.relations[1] = f.relations[0]
        with self.assertRaisesRegex(RuntimeError, "duplicate"):
            gate.observe(f.app, f.sketch, gate.KINDS, {})

    def test_generated_part_lifecycle_and_actual_reader_required(self):
        for read_only, view_only, drift in ((True, False, False), (False, False, False),
                                             (True, True, False), (True, False, True)):
            with self.subTest(ro=read_only, view=view_only, drift=drift), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "LineConstraints.SLDPRT"
                docs = []
                app = NS(GetProcessID=50, IsSame=lambda a, b: int(a is b), GetDocuments=docs,
                         GetDocumentCount=lambda: len(docs), CloseDoc=lambda title: docs.pop())

                def document(reader):
                    obj = NS(GetTitle=path.name, GetPathName=str(path), GetSaveFlag=False,
                             IsOpenedReadOnly=reader and read_only, IsOpenedViewOnly=reader and view_only)
                    app.ActiveDoc = obj
                    docs.append(obj)
                    return obj

                def save(filename, document):
                    self.assertEqual(str(path), filename)
                    path.write_bytes(b"x" * 512)
                    return dict(ok=True, api_saved=True, save_errors=0, save_warnings=0)

                def reopen(filename, app, read_only):
                    self.assertTrue(read_only)
                    self.assertEqual(str(path), filename)
                    self.assertEqual([], docs)
                    return dict(ok=True, api_errors=0), document(True)

                def build(app, doc, call, case):
                    case["initial"] = dict(before=dict(configuration="Default"))

                def check(app, doc, case, stage):
                    self.assertEqual(stage, "reopened")
                    if drift:
                        path.write_bytes(b"y" * 512)

                case = {}
                with mock.patch.multiple(gate, check_enums=lambda: {}, build=build, check_stage=check,
                        create_part_windows_with_handle=lambda app: (dict(ok=True), document(False)),
                        save_as_native_windows=mock.Mock(side_effect=save),
                        open_windows_document_with_handle=mock.Mock(side_effect=reopen),
                        _state=lambda doc: (dict(configuration="Default"), None)):
                    args = (app, Path(tmp), {}, "front", False, call, case,
                            {"host": {"process_id": 50, "revision": "33.5.0"}}, {"document": None})
                    if read_only and not view_only and not drift:
                        gate.run_case(*args)
                        self.assertEqual([], docs)
                        self.assertEqual(case["reader_close_sha256"], case["sha256"])
                        self.assertTrue(case["success"])
                    else:
                        with self.assertRaisesRegex(RuntimeError, "part bytes changed|reopened part state"):
                            gate.run_case(*args)
                        self.assertFalse(case["success"])
                    gate.save_as_native_windows.assert_called_once()
                    gate.open_windows_document_with_handle.assert_called_once()
