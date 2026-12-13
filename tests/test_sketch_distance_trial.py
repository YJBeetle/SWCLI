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
        self.distance = NS(_oleobj_=True, GetRelationType=1, Suppressed=False, GetEntitiesCount=1,
                           GetEntitiesType=(3,), GetEntities=(self.h,), GetDefinitionEntities2=(self.h,),
                           GetDisplayDimension=NS(_oleobj_=True, Type2=11, GetDimension2=lambda i: self.dimension))
        self.relations.append(self.distance)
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

    def test_hosted_prompt_restored_before_length_set(self):
        part = Part()
        part.app.GetUserPreferenceToggle.return_value = True
        part.case.update(host_pid=42, hosted={"head": "a" * 40}, input_on_create={"preflight": True})

        def toggle(key, value):
            part.app.GetUserPreferenceToggle.return_value = value

        part.app.SetUserPreferenceToggle = mock.Mock(side_effect=toggle)

        def setter(*args):
            self.assertIs(part.app.GetUserPreferenceToggle(10), True)
            return part.set_value(*args)

        part.dimension.SetSystemValue3.side_effect = setter
        with mock.patch.object(gate, "hosted_runtime", return_value=part.case["hosted"]):
            gate.drive(part.app, part.doc, part.case, call, hosted=("a" * 40, Path("output")))
        self.assertEqual(part.case["input_on_create"], dict(preflight=True, before_add=True, before_disable=True,
                                                           disabled=False, restored=True, before_set=True))
        part.dimension.SetSystemValue3.assert_called_once_with(.011, 1, None)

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

    def test_reordered_distance_and_exact_endpoints_only_in_private_trial(self):
        p = Part()
        p.drive()
        ends = (p.h.GetEndPoint2, p.h.GetStartPoint2)
        for endpoint in ends:
            endpoint._oleobj_ = True
        p.distance.GetEntitiesCount = 2
        p.distance.GetEntitiesType = (2, 2)
        p.distance.GetEntities = ends
        p.relations.reverse()
        frame = {}
        gate.observe_dimensioned(p.app, p.sketch, p.dimension, frame)
        self.assertEqual(frame["relation_types"], [1, 5, 4])
        self.assertEqual(frame["relations"], ["distance", "vertical", "horizontal"])
        self.assertEqual(frame["distance_relation"]["GetEntities"], "endpoints")
        self.assertEqual(frame["distance_relation"]["GetDefinitionEntities2"], "line")
        with self.assertRaisesRegex(RuntimeError, "duplicate"):
            gate.observe(p.app, p.sketch, gate.KINDS, {})

    def test_third_relation_requires_exact_binding_before_set(self):
        for issue in ("wrong-kind", "suppressed", "wrong-line", "wrong-definition", "wrong-end",
                      "missing-display", "vertical-display", "foreign-dimension", "bad-type",
                      "external", "duplicate", "missing", "bad-direction"):
            with self.subTest(issue=issue):
                p = Part()

                def damaged(*args):
                    display = p.add_dimension()
                    r = p.distance
                    if issue == "wrong-kind":
                        r.GetRelationType = 17
                    elif issue == "suppressed":
                        r.Suppressed = True
                    elif issue == "wrong-line":
                        r.GetEntities = (p.v,)
                    elif issue == "wrong-definition":
                        r.GetDefinitionEntities2 = (p.v,)
                    elif issue == "wrong-end":
                        r.GetDefinitionEntities2 = (p.h.GetStartPoint2, p.v.GetEndPoint2)
                        for endpoint in r.GetDefinitionEntities2:
                            endpoint._oleobj_ = True
                    elif issue == "missing-display":
                        r.GetDisplayDimension = None
                    elif issue == "vertical-display":
                        r.GetDisplayDimension.Type2 = 12
                    elif issue == "foreign-dimension":
                        r.GetDisplayDimension.GetDimension2 = lambda i: NS(**vars(p.dimension))
                    elif issue == "bad-type":
                        r.GetEntitiesType = (True,)
                    elif issue == "external":
                        p.counts[3] = 1
                    elif issue == "duplicate":
                        p.relations[0] = r
                    elif issue == "missing":
                        p.relations.pop()
                    else:
                        p.relations[0].GetEntities = (p.v,)
                    return display

                p.doc.AddHorizontalDimension2.side_effect = damaged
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


class HostedRouteTests(unittest.TestCase):
    head = "a" * 40

    def test_first_attempt_official_dispatch_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output = root / "new"
            env = dict(gate.HOSTED_ROUTE, GITHUB_SHA=self.head, GITHUB_WORKFLOW_SHA=self.head,
                       GITHUB_RUN_ID="123", RUNNER_TEMP=tmp)
            proof = gate.hosted_route(env, self.head, output, self.head)
            self.assertEqual(proof["head"], self.head)
            self.assertEqual(proof["GITHUB_REF"], "refs/heads/codex/v03-dim-x64-1213")
            for key in env:
                with self.subTest(key=key), self.assertRaises(RuntimeError):
                    gate.hosted_route({**env, key: "wrong"}, self.head, output, self.head)
            for head, checkout, path in ((self.head, "b" * 40, output), ("a" * 7, self.head, output),
                                         (self.head, self.head, root), (self.head, self.head, root / ".." / "new")):
                with self.subTest(path=path), self.assertRaises(RuntimeError):
                    gate.hosted_route(env, head, path, checkout)
            for ref in ("refs/heads/main", gate.HOSTED_REF + "-other"):
                fork = dict(env, GITHUB_REF=ref, GITHUB_WORKFLOW_REF="YJBeetle/SWCLI/.github/workflows/ci.yml@" + ref)
                with self.assertRaises(RuntimeError):
                    gate.hosted_route(fork, self.head, output, self.head)

    def test_refusal_before_output_or_cad(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(gate.os.environ, {"RUNNER_ENVIRONMENT": "self-hosted"}), \
                mock.patch.object(gate.lines.runner, "run") as run:
            output = Path(tmp) / "new"
            with self.assertRaises((RuntimeError, KeyError)):
                gate.main(["--write-generated-part", "--output-dir", str(output),
                           "--hosted-temporary-prompt-head", self.head])
            self.assertFalse(output.exists())
            run.assert_not_called()

class HostedPromptTrial(unittest.TestCase):
    head = "a" * 40

    def setUp(self):
        self.app = NS(GetProcessID=42, prompt=True, GetUserPreferenceToggle=lambda key: self.app.prompt)
        self.app.SetUserPreferenceToggle = mock.Mock(side_effect=lambda key, value: setattr(self.app, "prompt", value))
        self.case = dict(hosted={"head": self.head}, host_pid=42, input_on_create={"preflight": True})
        self.add = mock.Mock(return_value="display")
        self.hosted = self.head, Path("output")
        patch = mock.patch.object(gate, "hosted_runtime", return_value=dict(head=self.head))
        self.runtime = patch.start()
        self.addCleanup(patch.stop)

    def apply(self):
        return gate.add_with_prompt_guard(self.app, self.case, self.add, self.hosted)

    def test_off_stays_off(self):
        self.case["input_on_create"]["preflight"] = self.app.prompt = False
        self.assertEqual(self.apply(), "display")
        self.app.SetUserPreferenceToggle.assert_not_called()

    def test_scope_and_restore(self):
        def add():
            self.assertIs(self.app.prompt, False)
            return "display"

        self.add.side_effect = add
        self.assertEqual(self.apply(), "display")
        self.assertIs(self.app.prompt, True)
        self.assertEqual(self.app.SetUserPreferenceToggle.call_args_list, [mock.call(10, False), mock.call(10, True)])
        self.assertTrue(self.case["prompt_change"]["restored"])
        self.assertEqual(self.case["prompt_change"]["restore_errors"], [])

    def test_no_implicit_authorization_or_changed_target(self):
        with self.assertRaises(RuntimeError):
            gate.add_with_prompt_guard(self.app, self.case, self.add, None)
        self.runtime.return_value = dict(head="b" * 40)
        with self.assertRaisesRegex(RuntimeError, "authorization changed"):
            self.apply()
        self.runtime.return_value = self.case["hosted"]
        self.app.GetProcessID = 43
        with self.assertRaisesRegex(RuntimeError, "owned CAD"):
            self.apply()
        self.app.GetProcessID = 42
        self.app.prompt = False
        with self.assertRaisesRegex(RuntimeError, "prompt changed"):
            self.apply()
        self.app.SetUserPreferenceToggle.assert_not_called()
        self.add.assert_not_called()

    def test_disable_raises_after_mutation_still_restores(self):
        def toggle(key, value):
            self.app.prompt = value
            if not value:
                raise RuntimeError("uncertain setter")

        self.app.SetUserPreferenceToggle.side_effect = toggle
        with self.assertRaisesRegex(RuntimeError, "uncertain setter"):
            self.apply()
        self.assertIs(self.app.prompt, True)
        self.assertTrue(self.case["prompt_change"]["restored"])
        self.add.assert_not_called()

    def test_disable_ignored_no_add(self):
        self.app.SetUserPreferenceToggle.side_effect = None
        with self.assertRaisesRegex(RuntimeError, "suppression failed"):
            self.apply()
        self.add.assert_not_called()
        self.assertTrue(self.case["prompt_change"]["restored"])

    def test_restore_mismatch_fails_after_successful_add(self):
        self.app.SetUserPreferenceToggle.side_effect = lambda key, value: setattr(self.app, "prompt", False)
        with self.assertRaisesRegex(RuntimeError, "restoration mismatch"):
            self.apply()
        self.add.assert_called_once()
        self.assertFalse(self.case["prompt_change"]["restored"])

    def test_restore_exception_preserves_add_failure_and_records_readback(self):
        self.add.side_effect = RuntimeError("original error")

        def toggle(key, value):
            self.app.prompt = value
            if value:
                raise RuntimeError("restore error")

        self.app.SetUserPreferenceToggle.side_effect = toggle
        with self.assertRaisesRegex(RuntimeError, "original error"):
            self.apply()
        self.assertIs(self.case["input_on_create"]["restored"], True)
        self.assertEqual(self.case["prompt_change"]["restore_errors"],
                         [dict(stage="restore", error="restore error")])
