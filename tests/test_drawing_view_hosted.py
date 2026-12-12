"""Exercise the hosted receipt auditor against simulated native boundaries."""
from contextlib import redirect_stderr
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import test_drawing_view_preflight as fixture
from swcli.hosts.native_trace import native_call, trace_native_request


def load(name):
    spec = importlib.util.spec_from_file_location(name, fixture.CI / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


audit = load("audit-drawing-view")
hosted = load("hosted-drawing-view")


def save(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")


class HostedViewTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = root = Path(directory.name)
        self.wheel = root / "sample.whl"
        with ZipFile(self.wheel, "w") as archive:
            archive.writestr("swcli/sample.py", b"checked")
        self.fixture = fixture.ViewStudy()
        self.fixture.setUp()
        self.fixture.views[0].PositionLocked = True
        self.fixture.views[2].UseSheetScale = 1

    def make_case(self, folder, case, hashes, pid, *, single=False):
        folder.mkdir()
        identity = dict(pid=pid, image="short", creation_timestamp=42)
        save(folder / "offer.json", identity)
        save(folder / "admitted.json", identity)
        save(folder / "identity.json", dict(requested_pid=pid, observed_identity=identity,
             image_query=dict(success=True, image="short", nul_at_returned_index=True),
             terminate_right=True, launch_timestamp=41, observed_timestamp=43, image_path_identity=dict(
             raw_image="short", samefile=True, file_ids_available=True, expanded_matches_expected=True,
             recorded_file_ids_match=True, raw_stat=dict(inode=1), expected_stat=dict(inode=1),
             expansion=dict(expanded_image=r"C:\Program Files\SOLIDWORKS\SLDWORKS.exe"))))
        machine = dict(native_machine=0x8664, process_machine=0)
        common = dict(worker_pid=os.getpid(), case=case, success=True, cad_machine=machine, cad_exit_code=0)
        supervisor = dict(common, forced=False, observation_complete=True, naturally_signaled=True,
                          worker_exit_code=0, cad_identity=identity)
        save(folder / "supervisor.json", supervisor)
        events = []

        def note(name, **data):
            events.append(dict(event=name, **data))

        f = self.fixture
        with (folder / "worker.stderr.log").open("w") as stream, redirect_stderr(stream), patch.dict(
                os.environ, SWCLI_TRACE_NATIVE_CALLS="1"), trace_native_request("plate-" + case, "private.view." + case):
            if case == "generate":
                for _ in range(2):
                    native_call("native-save-as", "IModelDocExtension.SaveAs3", lambda: True)
                for event, filename in (("save-part", fixture.runner.PART), ("save-drawing", fixture.runner.DRAWING)):
                    note(event, result=dict(ok=True, api_saved=True, save_attempted=True, save_errors=0,
                                            save_warnings=0, output=filename))
                if single:
                    native_call("view-fixture", "CreateDrawViewFromModelView3", lambda: True)
                note("single-right-view" if single else "three-standard-views", result=dict(f.generated, ok=True))
            else:
                for name in (fixture.runner.PART, fixture.runner.DRAWING):
                    native_call("document-open", "SldWorks.OpenDoc7", lambda: None)
                    note("OpenDoc7.return", file=name, receipt=dict(api_errors=0, open_mode=dict(
                        actual="resolved", actual_read_only=True, view_only=False)))
                fixture.study(f.app, f.doc, f.part, f.path, f.part_path, f.generated, note, single=single)
        for count in (1, 0):
            note("CloseDoc.catalog", count=count)
        note("after-ExitApp", signaled=True, code=0)
        save(folder / "worker.json", dict(common, events=events, python_machine=machine, business_complete=True,
             host=dict(RevisionNumber="33.5.0", UserControl=True, Visible=True), fixture_sha256=hashes))
        return supervisor

    def sample(self, *, single=False):
        root = self.root
        evidence = root / "evidence"
        evidence.mkdir()
        (root / "fixtures").mkdir()
        hashes = {}
        for name in (fixture.runner.PART, fixture.runner.DRAWING):
            path = root / "fixtures" / name
            path.write_bytes(name.encode() * 64)
            hashes[name] = audit.digest(path)
        save(evidence / "fixture-sha256.json", hashes)
        cases = {case: self.make_case(evidence / case, case, hashes, pid, single=single)
                 for pid, case in enumerate(("generate", "view-reader"), 47)}
        common = dict(source_commit="a"*40, image_sha256="b"*64, drawing_template_sha256="c"*64)
        save(evidence / "matrix.json", dict(common, cases=cases, scope="generated-drawing-view-read-only",
             process_machine=dict(process_machine=0, native_machine=0x8664),
             runner_arch="X64", python_version="3.14.10", success=True))
        save(root / "runtime.json", dict(common, status=0, abi="win-amd64", python="3.14.10", run_id="7",
             packages=dict(pywin32="312", jsonschema="4.26.0"),
             template=r"C:\Program Files\SOLIDWORKS\data\templates\gb.drwdot",
             wheel=self.wheel.name, wheel_sha256=audit.digest(self.wheel), installed_files=1))
        (root / "status.txt").write_text("0")
        return root, "a"*40, self.wheel, "7"

    def test_independent_audit_and_negative_controls(self):
        args = self.sample()
        self.assertEqual(len(audit.audit(*args)["targets"]), 6)
        folder = self.root / "evidence" / "view-reader"
        for name, bad in (("worker.json", lambda data: data.update(cad_exit_code=1)),
                          ("worker.json", lambda data: data["events"][-4]["targets"][0].update(blocked_by=[])),
                          ("admitted.json", lambda data: data.update(pid=444)),
                          ("identity.json", lambda data: data.update(launch_timestamp=44)),
                          ("supervisor.json", lambda data: data.update(forced=True))):
            path = folder / name
            before = path.read_bytes()
            row = audit.decode(before)
            bad(row)
            save(path, row)
            with self.subTest(name=name), self.assertRaises(ValueError):
                audit.audit(*args)
            path.write_bytes(before)
        path = folder / "worker.stderr.log"
        before = path.read_bytes()
        for data in (before.replace(b"PositionLocked", b"SetPosition"),
                     before.replace(b"GetSheetNames", b"Position.put"), before.splitlines()[0]):
            path.write_bytes(data)
            with self.assertRaises(ValueError):
                audit.audit(*args)
        path.write_bytes(before)
        (self.root / "fixtures" / fixture.runner.PART).write_bytes(b"drift")
        with self.assertRaisesRegex(ValueError, "fixture hashes"):
            audit.audit(*args)

    def test_raw_types_are_checked_in_each_observation_and_final_snapshot(self):
        args = self.sample()
        path = self.root / "evidence" / "view-reader" / "worker.json"
        original = path.read_bytes()
        for occurrence in (0, 1, 2):
            for field, bad in (("use_sheet_scale", 1.0), ("use_sheet_scale", True),
                               ("use_parent_scale", 0.0), ("alignment", False),
                               ("position_locked", 0), ("dependent_count", False),
                               ("native_type", 6.0)):
                with self.subTest(occurrence=occurrence, field=field, bad=bad):
                    worker = audit.decode(original)
                    rows = [r["view"] for r in worker["events"] if r["event"] == "view-read"]
                    final = next(r["snapshot"] for r in worker["events"] if r["event"] == "view-preflight")
                    (rows[2], rows[5], final["views"][2])[occurrence][field] = bad
                    save(path, worker)
                    with self.assertRaises(ValueError):
                        audit.audit(*args)

    def test_wheel_bytes_and_strict_json(self):
        package = self.root / "swcli"
        package.mkdir()
        target = package / "sample.py"
        target.write_bytes(b"checked")
        self.assertEqual(hosted.installed_files(self.wheel, self.root), 1)
        target.write_bytes(b"changed")
        with self.assertRaisesRegex(RuntimeError, "differs"):
            hosted.installed_files(self.wheel, self.root)
        for data in ('{"x":1,"x":2}', '[NaN]', '[1e555]'):
            with self.assertRaises(ValueError):
                audit.decode(data)

    def test_isolated_entrypoints_and_interpreter_scope(self):
        for name in ("hosted-drawing-view", "diagnose-drawing-exit-x64", "audit-drawing-view"):
            subprocess.run([sys.executable, "-I", "-B", str(fixture.CI / (name + ".py")), "--help"],
                           capture_output=True, check=True)
        steps = (fixture.CI / "windows/hosted-view.steps.yml").read_text()
        self.assertEqual(steps.count("needs.native-profile.outputs.profile == 'full'"), 3)
        self.assertIn("update-environment: false", steps)
        self.assertIn("-I -m venv", steps)
        self.assertNotIn("GITHUB_PATH", steps)
