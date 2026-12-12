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

move = trial.move
audit = hosted.load("audit-drawing-view-move")
read, save = audit.read, hosted.save


class MoveReplayTests(unittest.TestCase):
    def sample(self, single):
        h = hosted.HostedViewTests()
        h.setUp()
        self.addCleanup(h.doCleanups)
        if single:
            t = trial.TrialTests()
            t.setUp()
            h.fixture = t.f
            h.fixture.doc.IsOpenedReadOnly = True
        else:
            front = h.fixture.views[0]
            front.PositionLocked = False
            front.GetAlignment = 1
            front.GetDependentViewCount = lambda *_: 2
        args = h.sample(single=single)
        root = self.root = args[0]
        evidence = self.evidence = root / "evidence"
        control = "single" if single else "refusal"
        status = int(not single)
        runtime = read(root / "runtime.json")
        pins = dict(image_sha256="911309f7494e806f22914bab40aa65531c01b45888ec482ac555fbd8b4f0a18b",
                    drawing_template_sha256="8662d4f8719a39fb18ebdc9e1cf363a71162c1c0c6d660db5ce04fe118d25783")
        runtime.update(control=control, ref=audit.BRANCH, run_attempt="1", status=status, **pins)
        save(root / "runtime.json", runtime)
        (root / "status.txt").write_text(str(status))
        matrix = read(evidence / "matrix.json")
        matrix.update(scope="generated-" + ("single" if single else "drawing") + "-view-move-trial",
                      success=single)
        matrix.update(pins)
        directory = ntpath.join(r"D:\temp", control, "fixtures")
        part, original, moved = [ntpath.join(directory, name) for name in (move.PART, move.DRAWING, move.MOVED)]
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
            (evidence / "view-move.once").touch()
            (root / "fixtures" / move.MOVED).write_bytes(b"new"*256)
            sha = audit.base.digest(root / "fixtures" / move.MOVED)
        for number, case in enumerate(("view-move", "view-reopen") if single else ("view-move",), 49):
            reopen = case == "view-reopen"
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
                return dict(t.saved(output, document=document), action="document.save-as", save_attempted=True,
                            output=moved, document_before=dict(path=original, type=3, modified=True),
                            document=dict(path=moved, type=3, modified=False),
                            artifact=dict(path=moved, kind="native-document", format="SLDDRW", size_bytes=768),
                            file_verification=dict(non_empty=True, minimum_size_valid=True))

            with (out / "worker.stderr.log").open("w") as stream, redirect_stderr(stream), patch.dict(
                    os.environ, SWCLI_TRACE_NATIVE_CALLS="1"), trace_native_request(
                        "plate-" + case, "private.view." + case):
                note("admitted-empty")
                if single:
                    worker["moved_sha256"] = sha
                    for name in (move.PART, move.MOVED if reopen else move.DRAWING):
                        native_call("document-open", "SldWorks.OpenDoc7", lambda: True)
                        note("move-open", file=name, receipt=dict(api_errors=0, open_mode=dict(
                            actual="resolved", requested="resolved", matches_request=True, view_only=False,
                            actual_read_only=name == move.PART or reopen, detailing_mode=False,
                            lightweight_count=0, resolved_count=1, unloaded_count=0)))
                    t.f.doc.IsOpenedReadOnly = reopen
                    with patch.object(move, "_put", t.put), patch.object(move, "save_as_native_windows", save_as), \
                            patch.object(move, "digest", return_value=sha):
                        move.execute(t.f.app, t.f.doc, t.f.part, t.f.path.parent / (move.MOVED if reopen else move.DRAWING),
                                     t.f.generated, t.proof, note, reopen=reopen, check_files=lambda: None)
                    if reopen:
                        note("moved-artifact", sha256=sha)
                    for count, name in ((1, move.MOVED), (0, move.PART)):
                        note("CloseDoc.begin", file=name, count=count+1)
                        note("CloseDoc.return", file=name)
                        note("CloseDoc.after", signaled=False, code=None)
                        note("CloseDoc.catalog", file=name, count=count)
                else:
                    worker["first_error"] = dict(type="RuntimeError",
                        message="blocked front: ['dependent-views', 'alignment']")
                    note("move-first-error", put_attempted=False, save_attempted=False)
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
        self.args = (*args, control)
        return audit.audit(*self.args)

    def reject(self, path, mutate):
        original = path.read_bytes()
        row = read(path)
        mutate(row)
        save(path, row)
        with self.assertRaises(ValueError):
            audit.audit(*self.args)
        path.write_bytes(original)

    def test_only_the_real_guard_with_zero_writes_and_clean_exit_is_accepted(self):
        result = self.sample(False)
        self.assertFalse(result["native_matrix_success"])
        self.assertEqual(result["position_puts"], 0)
        folder = self.evidence / "view-move"
        for change in (lambda w: w["first_error"].update(message="unrelated failure"),
                       lambda w: w["events"][1].update(save_attempted=True),
                       lambda w: w.update(cad_exit_code=1), lambda w: w.update(cleanup_error="dirty")):
            self.reject(folder / "worker.json", change)
        self.reject(self.root / "runtime.json", lambda r: r.update(ref="refs/heads/main"))
        self.reject(self.root / "runtime.json", lambda r: r.update(status=0))
        self.reject(folder / "supervisor.json", lambda s: s.update(forced=True))
        path = folder / "worker.stderr.log"
        path.write_bytes(path.read_bytes().replace(b"GetDocuments", b"Position.put"))
        with self.assertRaises(ValueError):
            audit.audit(*self.args)

    def test_move_and_reopen_are_replayed_independently(self):
        result = self.sample(True)
        self.assertTrue(result["native_matrix_success"])
        self.assertEqual(result["cad_exits"], [0]*4)
        for case in ("view-move", "view-reopen"):
            folder = self.evidence / case
            for change in (lambda w: w["events"][2]["receipt"]["open_mode"].update(actual_read_only=case == "view-move"),
                           lambda w: w["events"][3]["view"]["transform"].__setitem__(9, .123),
                           lambda w: w["events"][3]["view"].update(use_sheet_scale=False),
                           lambda w: w["events"][4]["view"].update(path="other.SLDPRT"),
                           lambda w: w.update(moved_sha256="e"*64), lambda w: w.update(cad_exit_code=1)):
                with self.subTest(case=case):
                    self.reject(folder / "worker.json", change)
            path = folder / "worker.stderr.log"
            original = path.read_bytes()
            path.write_bytes(original.replace(b"GetOLEObjectCount", b"Position.put"))
            with self.assertRaises(ValueError):
                audit.audit(*self.args)
            path.write_bytes(original)
        writer = self.evidence / "view-move/worker.json"
        self.reject(writer, lambda w: audit.one(w["events"], "moved-save-return")["receipt"].update(save_errors=False))
        self.reject(writer, lambda w: audit.one(w["events"], "position-put-intent")["target"].update(position_m=[1, 2]))
        (self.root / "fixtures" / move.MOVED).write_bytes(b"new"*255 + b"bad")
        with self.assertRaises(ValueError):
            audit.audit(*self.args)
