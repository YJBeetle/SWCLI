"""Offline four-phase simulation using the real worker logic and paired call trace."""
from contextlib import redirect_stderr
import json
import ntpath
import os
import shutil
import unittest
from unittest.mock import patch

import test_drawing_view_hosted as hosted
import test_drawing_view_move as trial
from swcli.hosts.native_trace import native_call, trace_native_request

audit = hosted.load("audit-drawing-view-scale")
from gate_support import drawing_view_scale as scale

REF = "refs/heads/test-scale"
WORKFLOW = "YJBeetle/SWCLI/.github/workflows/ci.yml@" + REF


def fixture():
    t = trial.TrialTests()
    t.setUp()
    view = t.f.views[2]
    view.Type = 7
    view.UseSheetScale = True
    t.proof = t.observe_single()
    return t


def put(view, name, value):
    if name != "ScaleDecimal":
        raise AssertionError("unexpected property")
    view.ScaleDecimal = value
    view.UseSheetScale = False
    if value == 1.:
        view.ScaleRatio = [1., 1.]
        view.ModelToViewTransform.ArrayData[9:13] = [.1525, .125, 0., 1.]
        view.GetOutline = [.1403, .1058, .1567, .1442]

read, save = audit.read, hosted.save


class ScaleReplayTests(unittest.TestCase):
    def sample(self, single):
        h = hosted.HostedViewTests()
        h.setUp()
        self.addCleanup(h.doCleanups)
        if single:
            t = fixture()
            h.fixture = t.f
            h.fixture.doc.IsOpenedReadOnly = True
        else:
            front = h.fixture.views[0]
            front.PositionLocked = False
            front.GetAlignment = 1
            front.GetDependentViewCount = lambda *_: 2
            for child in h.fixture.views[1:]:
                child.GetBaseView = front
                child.Type = 4
                child.GetAlignment = 2
        args = h.sample(single=single)
        root = self.root = args[0]
        evidence = self.evidence = root / "evidence"
        control = "single" if single else "refusal"
        status = int(not single)
        runtime = read(root / "runtime.json")
        pins = dict(image_sha256="911309f7494e806f22914bab40aa65531c01b45888ec482ac555fbd8b4f0a18b",
                    drawing_template_sha256="8662d4f8719a39fb18ebdc9e1cf363a71162c1c0c6d660db5ce04fe118d25783")
        runtime.update(control=control, ref=REF, workflow_ref=WORKFLOW, workflow_sha=args[1], run_attempt="1", status=status, **pins)
        save(root / "runtime.json", runtime)
        (root / "status.txt").write_text(str(status))
        matrix = read(evidence / "matrix.json")
        matrix.update(scope="generated-view-scale-" + control,
                      success=single)
        matrix.update(pins)
        directory = ntpath.join(r"D:\temp", control, "fixtures")
        part, original, scaled = [ntpath.join(directory, name) for name in (scale.PART, scale.DRAWING, scale.SCALED)]
        for case in ("generate", "view-reader"):
            path = evidence / case / "worker.json"
            worker = read(path)
            worker["events"].insert(-1, dict(event="before-ExitApp", signaled=False, code=None))
            save(path, worker)
        generator = read(evidence / "generate/worker.json")
        for label, path in (("save-part", part), ("save-drawing", original)):
            audit.one(generator["events"], label)["result"]["output"] = path
        save(evidence / "generate/worker.json", generator)
        if single:
            (evidence / "view-scale.once").touch()
            (root / "fixtures" / scale.SCALED).write_bytes(b"new"*256)
            sha = audit.base.digest(root / "fixtures" / scale.SCALED)
        for number, case in enumerate(("view-scale", "view-scale-reopen") if single else ("view-scale",), 49):
            reopen = case == "view-scale-reopen"
            out = evidence / case
            shutil.copytree(evidence / "view-reader", out)
            worker = read(out / "worker.json")
            worker.update(case=case, success=single, business_complete=single)
            supervisor = read(out / "supervisor.json")
            supervisor.update(case=case, success=single, observation_complete=single, worker_exit_code=status)
            supervisor["cad_identity"]["pid"] = number
            for name in ("admitted", "offer"):
                save(out / (name + ".json"), supervisor["cad_identity"])
            identity = read(out / "identity.json")
            identity.update(requested_pid=number, observed_identity=supervisor["cad_identity"])
            save(out / "identity.json", identity)
            save(out / "supervisor.json", supervisor)
            matrix["cases"][case] = supervisor
            events = worker["events"] = []

            def note(name, **row):
                events.append(dict(event=name, **row))

            def save_as(output, *, document):
                native_call("native-save-as", "IModelDocExtension.SaveAs3", lambda: True)
                document.GetPathName = output
                document.GetSaveFlag = False
                return dict(ok=True, api_saved=True, save_errors=0, save_warnings=0, action="document.save-as", save_attempted=True,
                            output=scaled, document_before=dict(path=original, type=3, modified=True),
                            document=dict(path=scaled, type=3, modified=False),
                            artifact=dict(path=scaled, kind="native-document", format="SLDDRW", size_bytes=768),
                            file_verification=dict(non_empty=True, minimum_size_valid=True))

            with (out / "worker.stderr.log").open("w") as stream, redirect_stderr(stream), patch.dict(
                    os.environ, SWCLI_TRACE_NATIVE_CALLS="1"), trace_native_request(
                        "plate-" + case, "private.view." + case):
                note("admitted-empty")
                if single:
                    worker["scaled_sha256"] = sha
                    for name in (scale.PART, scale.SCALED if reopen else scale.DRAWING):
                        native_call("document-open", "SldWorks.OpenDoc7", lambda: True)
                        note("scale-open", file=name, receipt=dict(api_errors=0, open_mode=dict(
                            actual="resolved", requested="resolved", matches_request=True, view_only=False,
                            actual_read_only=name == scale.PART or reopen, detailing_mode=False,
                            lightweight_count=0, resolved_count=1, unloaded_count=0)))
                    t.f.doc.IsOpenedReadOnly = reopen
                    def setter(view, name, value):
                        put(view, name, value)
                        t.f.doc.GetSaveFlag = True
                    with patch.object(scale, "_put", setter), patch.object(scale, "save_as_native_windows", save_as), \
                            patch.object(scale, "digest", return_value=sha):
                        scale.execute(t.f.app, t.f.doc, t.f.part, t.f.path.parent / (scale.SCALED if reopen else scale.DRAWING),
                                     t.f.generated, t.proof, note, reopen=reopen, check_files=lambda: None)
                    if reopen:
                        note("scaled-artifact", sha256=sha)
                    for count, name in ((1, scale.SCALED), (0, scale.PART)):
                        note("CloseDoc.begin", file=name, count=count+1)
                        note("CloseDoc.return", file=name)
                        note("CloseDoc.after", signaled=False, code=None)
                        note("CloseDoc.catalog", file=name, count=count)
                else:
                    worker["first_error"] = dict(type="RuntimeError",
                        message=scale.REFUSAL)
                    note("scale-first-error", detach_attempted=False, scale_attempted=False, save_attempted=False)
                    native_call("read", "GetDocuments", lambda: None)
                note("empty-catalog")
                note("before-ExitApp", signaled=False, code=None)
                note("ExitApp.begin")
                native_call("read", "ExitApp", lambda: None)
                note("ExitApp.return")
                note("app-released")
                note("after-ExitApp", signaled=True, code=0)
            save(out / "worker.json", worker)
        for path in evidence.glob("*/worker.json"):
            path.write_bytes(path.read_bytes().replace(json.dumps(str(h.fixture.part_path)).encode(),
                                                       json.dumps(part).encode()))
        save(evidence / "matrix.json", matrix)
        self.args = (*args, control, REF)
        return audit.audit(*self.args)

    def reject(self, path, mutate):
        original = path.read_bytes()
        row = read(path)
        mutate(row)
        save(path, row)
        with self.assertRaises((ValueError, RuntimeError)):
            audit.audit(*self.args)
        path.write_bytes(original)

    def test_only_the_real_guard_with_zero_writes_and_clean_exit_is_accepted(self):
        result = self.sample(False)
        self.assertFalse(result["native_matrix_success"])
        self.assertEqual(result["position_puts"], 0)
        folder = self.evidence / "view-scale"
        for change in (lambda w: w["first_error"].update(message="unrelated failure"),
                       lambda w: w["events"][1].update(save_attempted=True),
                       lambda w: w.update(cad_exit_code=1), lambda w: w.update(cleanup_error="dirty")):
            self.reject(folder / "worker.json", change)
        self.reject(self.root / "runtime.json", lambda r: r.update(ref="refs/heads/main"))
        self.reject(self.root / "runtime.json", lambda r: r.update(status=0))
        self.reject(folder / "supervisor.json", lambda s: s.update(forced=True))
        path = folder / "worker.stderr.log"
        path.write_bytes(path.read_bytes().replace(b"GetDocuments", b"Position.put"))
        with self.assertRaises((ValueError, RuntimeError)):
            audit.audit(*self.args)

    def test_scale_and_reopen_are_replayed_independently(self):
        result = self.sample(True)
        self.assertTrue(result["native_matrix_success"])
        self.assertEqual(result["cad_exits"], [0]*4)
        self.assertEqual((result["detach_puts"], result["scale_puts"], result["scaled_saves"]), (0, 1, 1))
        for case in ("view-scale", "view-scale-reopen"):
            folder = self.evidence / case
            for change in (lambda w: w["events"][2]["receipt"]["open_mode"].update(actual_read_only=case == "view-scale"),
                           lambda w: w["events"][3]["view"]["transform"].__setitem__(9, .123),
                           lambda w: w["events"][3]["view"].update(use_sheet_scale=case == "view-scale-reopen"),
                           lambda w: w["events"][4]["view"].update(path="other.SLDPRT"),
                           lambda w: w.update(scaled_sha256="e"*64), lambda w: w.update(cad_exit_code=1)):
                with self.subTest(case=case):
                    self.reject(folder / "worker.json", change)
            path = folder / "worker.stderr.log"
            original = path.read_bytes()
            path.write_bytes(original.replace(b"GetOLEObjectCount", b"Position.put"))
            with self.assertRaises((ValueError, RuntimeError)):
                audit.audit(*self.args)
            path.write_bytes(original)
        writer = self.evidence / "view-scale/worker.json"
        self.reject(writer, lambda w: audit.one(w["events"], "scaled-save-return")["receipt"].update(save_errors=False))
        self.reject(writer, lambda w: audit.one(w["events"], "scale-intent").update(ratio=[1, 2]))
        self.reject(writer, lambda w: audit.one(w["events"], "scale-readback").update(use_sheet_scale=True))
        self.reject(writer, lambda w: audit.one(w["events"], "scale-readback").update(scale_decimal=True))
        trace = writer.with_name("worker.stderr.log")
        data = trace.read_bytes()
        trace.write_bytes(data.replace(b"ScaleDecimal.put", b"UseSheetScale.put"))
        with self.assertRaisesRegex(RuntimeError, "scale write"):
            audit.audit(*self.args)
        trace.write_bytes(data)
        (self.root / "fixtures" / scale.SCALED).write_bytes(b"new"*255 + b"bad")
        with self.assertRaises((ValueError, RuntimeError)):
            audit.audit(*self.args)


class ScaleBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.t = fixture()
        self.f = self.t.f
        self.calls = []

    def execute(self, setter=put, guard=lambda: None):
        f, t = self.f, self.t

        def action(view, name, value):
            self.calls.append((name, value))
            setter(view, name, value)
            f.doc.GetSaveFlag = True

        with patch.object(scale, "_put", action), patch.object(scale, "save_as_native_windows") as save_as:
            try:
                scale.execute(f.app, f.doc, f.part, f.path, f.generated, t.proof,
                              lambda *a, **k: None, reopen=False, check_files=guard)
            finally:
                save_as.assert_not_called()

    def test_no_retry_or_save_on_ambiguous_put(self):
        def fail(view, name, value):
            put(view, name, value)
            if name == "ScaleDecimal":
                raise RuntimeError("COM return lost")

        with self.assertRaisesRegex(RuntimeError, "return lost"):
            self.execute(fail)
        self.assertEqual(self.calls, [("ScaleDecimal", 1.)])

    def test_inheritance_or_wrong_raw_type_after_rebuild_stops_before_save(self):
        for key, actual in (("UseSheetScale", True), ("UseSheetScale", 0), ("UseParentScale", True),
                            ("ScaleDecimal", 2.), ("ScaleDecimal", True)):
            self.setUp()

            def ineffective(view, name, value):
                put(view, name, value)
                setattr(view, key, actual)

            with self.subTest(key=key, actual=actual), self.assertRaisesRegex(RuntimeError, "independent 1:1"):
                self.execute(ineffective)
            self.assertEqual(self.calls, [("ScaleDecimal", 1.)])

    def test_no_standalone_detachment_or_other_ratio(self):
        for name, value in (("UseSheetScale", 0), ("ScaleRatio", [1, 1]), ("ScaleDecimal", 1.5)):
            with self.subTest(name=name), self.assertRaisesRegex(RuntimeError, "invalid scale write"):
                scale._put(None, name, value)

    def test_writable_original_still_requires_fresh_stamp(self):
        def drift():
            self.f.doc.GetUpdateStamp += 1
        with self.assertRaisesRegex(RuntimeError, "stale drawing"):
            self.execute(guard=drift)
        self.assertEqual(self.calls, [])

    def test_locked_or_noninherited_input_never_written(self):
        for field, changed in (("PositionLocked", True), ("UseSheetScale", False),
                               ("UseParentScale", True), ("GetAlignment", 1), ("Type", 4)):
            with self.subTest(field=field), patch.object(self.f.views[2], field, changed), self.assertRaises(RuntimeError):
                self.execute()
        self.assertEqual(self.calls, [])

    def test_generated_only_and_refusal_before_second_admission(self):
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in (scale.PART, scale.DRAWING):
                (root / name).write_bytes(b"x"*512)
            hashes = {n: scale.digest(root / n) for n in (scale.PART, scale.DRAWING)}
            args = SimpleNamespace(output=root / "view-scale", fixtures=root,
                                   case="view-scale", scale_control="single")
            with patch.object(scale, "prior", return_value=({}, {})), patch.object(
                    scale, "open_explicit_document") as opened:
                (root / "view-scale.once").touch()
                with self.assertRaises(FileExistsError):
                    scale.run(args, None, None, hashes)
                (root / scale.SCALED).touch()
                with self.assertRaisesRegex(RuntimeError, "output exists"):
                    scale.run(args, None, None, hashes)
                (root / scale.DRAWING).write_bytes(b"y"*512)
                with self.assertRaisesRegex(RuntimeError, "original bytes"):
                    scale.run(args, None, None, hashes)
                opened.assert_not_called()

    def test_preserve_sheet_orientation_center_and_normalized_extents(self):
        for key, index in (("Position", 1), ("GetOutline", 0), ("ScaleRatio", 0), ("transform", 2)):
            self.setUp()
            def drift(view, name, value):
                put(view, name, value)
                if name == "ScaleDecimal":
                    data = view.ModelToViewTransform.ArrayData if key == "transform" else getattr(view, key)
                    data[index] += 1e-4
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                self.execute(drift)
            self.assertEqual(self.calls, [("ScaleDecimal", 1.)])

    def test_manual_first_attempt_and_matching_workflow_ref(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(GITHUB_EVENT_NAME="workflow_dispatch", RUNNER_ARCH="X64", RUNNER_OS="Windows",
                       RUNNER_ENVIRONMENT="github-hosted", GITHUB_REPOSITORY="YJBeetle/SWCLI", GITHUB_REF=REF,
                       GITHUB_WORKFLOW_REF=WORKFLOW, GITHUB_SHA="1"*40, GITHUB_WORKFLOW_SHA="1"*40,
                       GITHUB_RUN_ID="123", GITHUB_RUN_ATTEMPT="1", SWCLI_NATIVE_PROFILE="full", RUNNER_TEMP=tmp)
            self.assertEqual(audit.contract.hosted_root(env).name, "v03-view-scale")
            for field, value in (("GITHUB_EVENT_NAME", "push"), ("GITHUB_RUN_ATTEMPT", "2"),
                                 ("GITHUB_REF", "refs/heads/other"), ("GITHUB_WORKFLOW_REF", WORKFLOW + "2"),
                                 ("GITHUB_WORKFLOW_SHA", "a"*40), ("SWCLI_NATIVE_PROFILE", "smoke")):
                with self.subTest(field=field), self.assertRaises(RuntimeError):
                    audit.contract.hosted_root({**env, field: value})
