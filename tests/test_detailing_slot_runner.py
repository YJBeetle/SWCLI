"""Portable checks for launch confinement and read-only terminal evidence."""

from contextlib import redirect_stderr
from copy import deepcopy
import hashlib
import importlib.util
from io import StringIO
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def load(file):
    spec = importlib.util.spec_from_file_location(file, ROOT / "scripts/ci" / file)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


launcher = load("run-detailing-slot-probe.py")
worker = load("verify-detailing-slot-probe.py")


class SlotRunnerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        swconst = self.root / "swconst.tlb"
        template = self.root / "gb_a4.drwdot"
        wheel = self.root / "candidate.whl"
        for file in (swconst, template, wheel):
            file.write_bytes(file.name.encode())
        self.sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
        self.args = SimpleNamespace(
            source_head="a" * 40, swconst=swconst, wheel=wheel, wheel_sha256=self.sha(wheel),
            drawing_template=template, drawing_template_sha256=self.sha(template),
        )

    def test_preflight_checks_exact_input_bytes_and_template_selection(self):
        with mock.patch.object(worker, "TLB_SHA256", self.sha(self.args.swconst)):
            status = worker.check_inputs(self.args)
            self.assertEqual(status["drawing_template"]["path"], str(self.args.drawing_template.resolve()))
            self.args.wheel.write_bytes(b"updated")
            with self.assertRaisesRegex(RuntimeError, "input digest mismatch"):
                worker.check_inputs(self.args)
            self.args.drawing_template = self.root / "other.drwdot"
            with self.assertRaisesRegex(RuntimeError, "reviewed gb_a4"):
                worker.check_inputs(self.args)

    def test_dispatch_is_held_behind_windows_mode_and_immutable_inputs(self):
        argv = ["--output-dir", str(self.root / "run"), "--execute-owned-native"]
        for key, val in vars(self.args).items():
            argv.extend(("--" + key.replace("_", "-"), str(val)))
        with mock.patch.object(launcher, "load") as loaded:
            with mock.patch.object(launcher.sys, "platform", "darwin"):
                with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                    launcher.main(argv)
            loaded.assert_not_called()
        with mock.patch.object(launcher, "sys", SimpleNamespace(platform="win32", flags=SimpleNamespace(isolated=True))), \
                mock.patch.object(launcher, "load") as loaded:
            preflight = loaded.return_value.check_inputs
            preflight.side_effect = RuntimeError("wrong wheel digest")
            with self.assertRaisesRegex(RuntimeError, "wrong wheel"):
                launcher.main(argv)
            loaded.assert_called_once_with("verify-detailing-slot-probe.py")
            self.assertFalse((self.root / "run").exists())

    def test_worker_checks_supervision_before_runtime_or_com(self):
        with mock.patch.object(worker.shared, "supervised_worker", side_effect=SystemExit(2)) as proof, \
                mock.patch.object(worker, "runtime_inputs") as runtime:
            with self.assertRaises(SystemExit):
                worker.main([])
            self.assertTrue(proof.call_args.kwargs["require_wheel"])
            runtime.assert_not_called()

    def evidence(self):
        inputs = worker.check_inputs(self.args)
        supervisor = {"worker_pid": 42}
        sheet = {"unit": "meter", "properties": [6, 13, 1, 1, 1, 0.297, 0.210, 1]}
        fixture = {"sheet": sheet, "views": [], "drafting_standard": 7,
                   "drawing": {"type": 3, "path": ""}, "foreground": {"type": 1, "path": ""}}
        request = "example-probe"
        report = dict(profile=worker.PROFILE, source_commit=self.args.source_head, success=True, mode="readonly",
                      full_acceptance_eligible=False, public_acceptance=False, writes=[], cleanup_errors=[],
                      runtime={"mode": "wheel", "wheel_sha256": self.args.wheel_sha256, "installed_files": {"one": "sha"}},
                      inputs_before=inputs, inputs_after=inputs, installed_type_library_same_file=True,
                      host={"process_id": 22, "revision": "33.5.0", "owned": True, "visible": False},
                      native_before=[], native_after=[], native_during=[22], catalog_before=0, catalog_after=0,
                      host_running_on_retained_handle=True, owned_exit_confirmed=True, supervision=supervisor,
                      fixture_before=fixture, fixture_after=deepcopy(fixture), request_id=request,
                      observation={"options": dict.fromkeys(worker.probe.SNAPSHOT_FIELDS, False),
                                   "official_constants": worker.probe.REFERENCE_CONSTANTS.copy()})
        rows = []
        for sequence, call in enumerate([worker.OBSERVE, *([worker.gate.GETTER] * 8)]):
            for phase in ("begin", "end"):
                rows.append(dict(event="swcli.native-call", operation=worker.OBSERVE, request_id=request,
                                 worker_pid=42, sequence=sequence, call=call, phase=phase, duration_ms=1))
        rows.append(rows.pop(1))
        return report, rows, supervisor

    def write(self, report, rows, supervisor):
        (self.root / "report.json").write_text(json.dumps(report), encoding="utf-8")
        (self.root / "supervision.json").write_text(json.dumps(supervisor), encoding="utf-8")
        (self.root / "native-trace.jsonl").write_text(
            "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    def test_binds_report_to_actual_wheel_template_worker_trace_and_exit(self):
        with mock.patch.object(worker, "TLB_SHA256", self.sha(self.args.swconst)):
            report, rows, sup = self.evidence()
            self.write(report, rows, sup)
            self.assertTrue(worker.verify_report(self.root, {"process_id": 42}, self.args)["success"])
            cases = (
                (("runtime", "mode"), "editable"),
                (("owned_exit_confirmed",), False),
                (("native_after",), [22]),
                (("fixture_after", "sheet", "properties"), [7] * 8),
                (("fixture_before", "sheet", "properties"), [7] * 8),
                (("writes",), [{"unexpected": True}]),
                (("observation", "options", worker.probe.PART_SLOTS), 0),
                (("observation", "official_constants", "swDetailingNoOptionSpecified"), False),
                (("source_commit",), "b" * 40),
            )
            for keys, value in cases:
                bad = deepcopy(report)
                target = bad
                for key in keys[:-1]:
                    target = target[key]
                target[keys[-1]] = value
                with self.subTest(keys=keys), self.assertRaises((ValueError, RuntimeError)):
                    self.write(bad, rows, sup)
                    worker.verify_report(self.root, {"process_id": 42}, self.args)
            for defect in ("missing", "setter", "other-mutation", "foreign-worker"):
                bad_rows = deepcopy(rows)
                if defect == "missing":
                    del bad_rows[1:3]
                elif defect == "setter":
                    bad_rows[1]["call"] = bad_rows[2]["call"] = worker.gate.SETTER
                elif defect == "other-mutation":
                    altered = deepcopy(bad_rows[1:3])
                    for row in altered:
                        row.update(sequence=9, call="ISheet.SetProperties2")
                    bad_rows[-1:-1] = altered
                else:
                    bad_rows[1]["worker_pid"] = 77
                with self.subTest(defect=defect), self.assertRaises(RuntimeError):
                    self.write(report, bad_rows, sup)
                    worker.verify_report(self.root, {"process_id": 42}, self.args)
            self.write(report, rows, sup)
            with self.assertRaisesRegex(RuntimeError, "different worker"):
                worker.verify_report(self.root, {"process_id": 77}, self.args)


if __name__ == "__main__":
    unittest.main()
