"""Portable Windows runner lifecycle controls; no native host is started."""

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("revcut_candidate_gate", ROOT/"scripts/ci/verify-revcut-candidate.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class HarnessTests(unittest.TestCase):
    def arguments(self, root):
        fixture=root/"frozen.SLDPRT"
        fixture.write_bytes(b"synthetic harness fixture, NOT a CAD model")
        return ["--expected-head", "a"*40, "--fixture", str(fixture), "--fixture-sha256",gate.digest(fixture),
                "--output-dir",str(root/"run"), "--swconst-tlb",str(root/"swconst.tlb"),
                "--sldworks-tlb",str(root/"sldworks.tlb"), "--executable",str(root/"SLDWORKS.exe")]

    def test_nonwindows_rejects_before_native_or_subprocess(self):
        with tempfile.TemporaryDirectory() as tmp:
            args=self.arguments(Path(tmp))
            with mock.patch.object(gate.sys,"platform","darwin"), mock.patch.object(gate.subprocess,"Popen") as popen:
                with self.assertRaisesRegex(RuntimeError,"native Windows only"):
                    gate.main(args)
            popen.assert_not_called()
            self.assertFalse((Path(tmp)/"run").exists())

    def test_frozen_hash_and_dirty_source_are_not_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            args=self.arguments(Path(tmp)); args[5]="b"*64
            with mock.patch.object(gate.sys,"platform","win32"), mock.patch.object(gate.subprocess,"Popen") as popen:
                with self.assertRaisesRegex(RuntimeError,"SHA-256 mismatch"):gate.main(args)
                popen.assert_not_called()
        with mock.patch.object(gate.subprocess,"check_output",side_effect=["a"*40," M source.py"]):
            with self.assertRaisesRegex(RuntimeError,"dirty"):gate.check_source("a"*40)

    def test_successful_bounded_stages_still_exit_incomplete_not_green(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            with mock.patch.object(gate.sys,"platform","win32"), mock.patch.object(gate,"check_source",return_value={"commit":"a"*40}), \
                 mock.patch.object(gate.subprocess,"Popen") as popen:
                popen.return_value.wait.return_value=0
                self.assertEqual(gate.main(self.arguments(root)),2)
            self.assertEqual(popen.call_count,2)
            commands=[call.args[0] for call in popen.call_args_list]
            self.assertEqual([cmd[cmd.index("--phase")+1] for cmd in commands],["writer","reader"])
            summary=json.loads((root/"run/summary.json").read_text())
            self.assertFalse(summary["native_execution_verified"])
            self.assertFalse(summary["full_acceptance_eligible"])

    def test_writer_failure_never_spawns_reader_or_retries(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(gate.sys,"platform","win32"), mock.patch.object(gate,"check_source",return_value={}), \
                 mock.patch.object(gate.subprocess,"Popen") as popen:
                popen.return_value.wait.return_value=1
                self.assertEqual(gate.main(self.arguments(Path(tmp))),1)
            popen.assert_called_once()
            self.assertTrue((Path(tmp)/"run/blocked.json").is_file())

    def test_timeout_preserves_uncertain_worker_without_force_kill(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(gate.sys,"platform","win32"), mock.patch.object(gate,"check_source",return_value={}), \
                 mock.patch.object(gate.subprocess,"Popen") as popen:
                popen.return_value.wait.side_effect=subprocess.TimeoutExpired("writer",600)
                popen.return_value.pid=1234
                self.assertEqual(gate.main(self.arguments(Path(tmp))),1)
                popen.assert_called_once()
                popen.return_value.kill.assert_not_called(); popen.return_value.terminate.assert_not_called()
            blocked=json.loads((Path(tmp)/"run/blocked.json").read_text())
            self.assertTrue(blocked["outcome_unknown"]); self.assertFalse(blocked["forced_exit"])

    def test_record_keeps_nonfinite_unknown_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"report.json"
            gate.record(path,{"angle":float("nan"),"ok":False})
            self.assertEqual(json.loads(path.read_text())["angle"],{"unrepresentable_native_number":"nan"})
            with self.assertRaises(FileExistsError):gate.record(path,{"ok":True})
        self.assertFalse(gate.zero_codes({"errors":False},"errors"))
        self.assertFalse(gate.zero_codes({},"errors"))
        self.assertTrue(gate.zero_codes({"errors":0},"errors"))

    def test_worker_preserves_startup_first_error_when_shutdown_also_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            args=gate.parser().parse_args([*self.arguments(root),"--phase","writer"])
            args.output_dir.mkdir()
            args.swconst_tlb.write_bytes(b"synthetic TLB")
            args.sldworks_tlb.write_bytes(b"synthetic TLB")
            backend=NS(start=mock.Mock(side_effect=RuntimeError("first startup")))
            with mock.patch.object(sys,"path",[str(ROOT/"scripts/ci"),*sys.path]), \
                 mock.patch("gate_support.revolve_direction_native.NativeBackend",return_value=backend), \
                 mock.patch.object(gate,"shutdown",return_value=dict(cad_exit_code=None,forced_exit=False,
                    cleanup_errors=[dict(stage="ExitApp",error="second shutdown")])):
                self.assertEqual(gate.worker(args,{}),1)
            report=json.loads((args.output_dir/"writer/report.json").read_text())
            self.assertEqual(report["error"]["message"],"first startup")
            self.assertEqual(report["lifecycle"]["cleanup_errors"][0]["error"],"second shutdown")
            self.assertFalse(report["bounded_probe_passed"])

    def test_shutdown_retains_all_errors_and_real_exit_code(self):
        backend=NS(document=object(),close_attempted=False,owned=True,initialized=True,
            close=mock.Mock(side_effect=RuntimeError("close failed")),
            value=mock.Mock(side_effect=RuntimeError("ExitApp failed")),app=object(),
            process=mock.Mock(),pythoncom=NS(CoUninitialize=mock.Mock()),inventory=mock.Mock(return_value=[]))
        events=NS(WaitForSingleObject=mock.Mock(return_value=0),WAIT_OBJECT_0=0)
        processes=NS(GetExitCodeProcess=mock.Mock(return_value=17))
        with mock.patch.dict(sys.modules,{"win32event":events,"win32process":processes}):
            result=gate.shutdown(backend)
        self.assertEqual(result["cad_exit_code"],17)
        self.assertFalse(result["forced_exit"])
        self.assertEqual([x["stage"] for x in result["cleanup_errors"]],
                         ["close-owned-document","ExitApp","wait-owned-exit"])
        backend.process.Close.assert_called_once()
        backend.pythoncom.CoUninitialize.assert_called_once()


if __name__ == "__main__":
    unittest.main()
