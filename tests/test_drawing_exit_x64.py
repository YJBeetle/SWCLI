"""Portable tests for the held-CAD exit control and scoped evidence routing."""
import importlib.util
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
CI = ROOT / "scripts" / "ci"
SPEC = importlib.util.spec_from_file_location("drawing_exit_x64", CI / "diagnose-drawing-exit-x64.py")
PROBE = importlib.util.module_from_spec(SPEC)
with patch.object(sys, "path", [str(CI), *sys.path]):
    SPEC.loader.exec_module(PROBE)


class DrawingExitX64Tests(unittest.TestCase):
    def test_only_native_x64_is_supported(self):
        self.assertEqual(PROBE.validate_native_x64((0, 0x8664)),
                         {"process_machine": 0, "native_machine": 0x8664})
        for machine in ((0x8664, 0xAA64), (0, 0xAA64), (0x14C, 0x8664), (False, 0x8664)):
            with self.subTest(machine=machine), self.assertRaisesRegex(RuntimeError, "native Windows AMD64"):
                PROBE.validate_native_x64(machine)

    def test_keeper_retains_only_shared_identity_in_the_worker_session(self):
        chosen = {"pid": 1234, "creation_timestamp": 23.0, "image": r"C:\CAD\SLDWORKS.exe"}
        handle = Mock()
        with patch.object(PROBE, "session", return_value=2), patch.object(
                PROBE, "capture", return_value=(handle, chosen.copy())) as capture:
            self.assertEqual(PROBE.retain_worker_cad(chosen, 2345, 22.0, chosen["image"]), (handle, chosen))
            capture.assert_called_once_with(1234, 22.0, chosen["image"])
            handle.Close.assert_not_called()

    def test_keeper_rejects_cross_session_without_opening_a_handle(self):
        with patch.object(PROBE, "session", side_effect=(2, 3)), patch.object(PROBE, "capture") as capture:
            with self.assertRaisesRegex(RuntimeError, "session differs"):
                PROBE.retain_worker_cad({"pid": 1234}, 2345, 22.0, "image")
            capture.assert_not_called()

    def test_keeper_closes_mismatched_handle(self):
        offer = {"pid": 1234, "creation_timestamp": 23.0}
        handle = Mock()
        with patch.object(PROBE, "session", return_value=2), patch.object(
                PROBE, "capture", return_value=(handle, dict(offer, creation_timestamp=24.0))):
            with self.assertRaisesRegex(RuntimeError, "identity differ"):
                PROBE.retain_worker_cad(offer, 2345, 22.0, "image")
            handle.Close.assert_called_once_with()

    def test_natural_nonzero_exit_is_an_observation_not_a_success(self):
        for exit_code in (0, 1, 0xC0000374):
            supervisor = {"worker_pid": 1234, "naturally_signaled": True, "cad_exit_code": exit_code,
                          "worker_exit_code": 0 if exit_code == 0 else 1, "forced": False}
            worker = {"worker_pid": 1234, "cad_exit_code": exit_code, "business_complete": True}
            with self.subTest(code=exit_code):
                self.assertTrue(PROBE.complete_observation(supervisor, worker))
                self.assertEqual(supervisor["cad_exit_code"] == 0, exit_code == 0)
            for override in (
                    {"forced": True}, {"naturally_signaled": False}, {"cad_exit_code": None},
                    {"first_error": "timeout"}, {"cleanup_error": "residual"},
                    {"worker_pid": 4567}):
                with self.subTest(override=override):
                    self.assertFalse(PROBE.complete_observation({**supervisor, **override}, worker))
            for override in ({"business_complete": False}, {"cad_exit_code": None}, {"first_error": "COM"}):
                with self.subTest(override=override):
                    self.assertFalse(PROBE.complete_observation(supervisor, {**worker, **override}))

    def test_supervisor_records_exit_from_the_held_handle_and_only_forces_that_handle(self):
        for natural, raw_code in ((True, 0), (True, 1), (False, 1)):
            with self.subTest(natural=natural, raw_code=raw_code), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                args = SimpleNamespace(fixtures=root / "fixtures", expected_image=root / "SLDWORKS.exe",
                                       drawing_template=root / "gb.drwdot")
                case = root / "drawing"
                identity = {"pid": 1234}
                handle = Mock()
                child = Mock(pid=2345, returncode=0 if raw_code == 0 else 1)
                child.poll.side_effect = (None, child.returncode, child.returncode, child.returncode)
                child.__enter__ = Mock(return_value=child)
                child.__exit__ = Mock(return_value=False)

                def start(*args, **kwargs):
                    PROBE.persist(case / "offer.json", identity)
                    PROBE.persist(case / "worker.json", {
                        "worker_pid": child.pid, "business_complete": natural, "cad_exit_code": raw_code,
                    })
                    return child

                wait = Mock(side_effect=(0 if natural else 258, 0))
                read_exit = Mock(return_value=raw_code)
                modules = {"win32event": SimpleNamespace(WaitForSingleObject=wait, WAIT_OBJECT_0=0),
                           "win32process": SimpleNamespace(GetExitCodeProcess=read_exit)}
                with patch.dict(sys.modules, modules), patch.object(PROBE, "cad_processes", return_value=[]), (
                        patch.object(PROBE.subprocess, "Popen", side_effect=start)), (
                        patch.object(PROBE, "retain_worker_cad", return_value=(handle, identity))), (
                        patch.object(PROBE, "machine_type", return_value=(0, 0x8664))), (
                        patch.object(PROBE.time, "sleep")), patch.object(PROBE, "terminate") as terminate:
                    result = PROBE.run_case(args, "drawing", root)
                self.assertEqual(result["success"], natural and raw_code == 0)
                self.assertEqual(result["observation_complete"], natural)
                self.assertEqual(result["naturally_signaled"], natural)
                self.assertEqual(result["cad_exit_code"], raw_code)
                read_exit.assert_called_once_with(handle)
                handle.Close.assert_called_once_with()
                if natural:
                    terminate.assert_not_called()
                else:
                    terminate.assert_called_once_with(handle, identity)
                    self.assertTrue(result["forced"])

    def test_english_reader_is_never_started_after_nonzero_writer_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            image, template = root / "SLDWORKS.exe", root / "gb.drwdot"
            image.write_bytes(b"installed")
            template.write_bytes(b"standard")
            flags = ["--english-hole-table", "--expected-image", str(image), "--drawing-template", str(template),
                     "--fixtures", str(root / "fixtures"), "--output", str(root / "receipts")]
            status = {"success": True, "observation_complete": True}
            writer = {"success": False, "observation_complete": True, "cad_exit_code": 1}
            with patch.dict(PROBE.os.environ, RUNNER_ARCH="X64", GITHUB_SHA="c" * 40), (
                    patch.object(PROBE, "sys", SimpleNamespace(platform="win32", version_info=(3, 14), version="3.14"))), (
                    patch.object(PROBE, "machine_type", return_value=(0, 0x8664))), (
                    patch.object(PROBE, "cad_processes", return_value=[])), (
                    patch.object(PROBE, "run_case", side_effect=[status, status, status, writer])) as phases:
                self.assertEqual(PROBE.main(flags), 1)
            self.assertEqual([call.args[1] for call in phases.call_args_list],
                             ["generate", "part", "drawing", "hole-writer"])
            summary = PROBE.load(root / "receipts" / "matrix.json")
            self.assertEqual(summary["scope"], "english-hole-table-lifecycle-only")
            self.assertEqual(summary["cases"]["hole-writer"]["cad_exit_code"], 1)
            self.assertFalse(summary["success"])

    def test_workflow_never_uploads_cad_or_private_installer_files_from_this_route(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("workflow semantic checks require PyYAML")
        workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())
        self.assertEqual(len(workflow[True]["workflow_dispatch"]["inputs"]), 25)
        job = workflow["jobs"]["solidworks-e2e"]
        self.assertEqual(job["runs-on"], "windows-2025")
        steps = {step.get("name"): step for step in job["steps"]}
        gate = steps["Compare actual CAD exit codes for synthetic part and drawing"]
        self.assertIn("refs/heads/codex/drawing-exit-x64-20261202", gate["if"])
        self.assertIn("github.event_name == 'workflow_dispatch'", gate["if"])
        self.assertIn("needs.native-profile.result == 'success'", job["if"])
        self.assertIn("needs.units-route.result == 'success'", job["if"])
        self.assertIn("--fixtures", gate["run"])
        self.assertNotIn("secrets", gate["run"])
        upload = steps["Upload synthetic drawing exit receipts"]
        self.assertIn("always()", upload["if"])
        self.assertEqual(upload["with"]["path"].splitlines(), [
            r"${{ runner.temp }}\swcli-drawing-exit-evidence\matrix.json",
            r"${{ runner.temp }}\swcli-drawing-exit-evidence\fixture-sha256.json",
            r"${{ runner.temp }}\swcli-drawing-exit-evidence\*\worker.json",
            r"${{ runner.temp }}\swcli-drawing-exit-evidence\*\supervisor.json",
        ])
        for name in ("Upload private installer logs", "Upload SWCLI-generated smoke evidence"):
            self.assertIn("profile != 'native_drawing_exit_targeted'", steps[name]["if"])

        cleanup = steps["Remove private test inputs and stop services"]["run"]
        self.assertIn('if ($env:SWCLI_NATIVE_PROFILE -in @("native_drawing_exit_targeted", "native_drawing_hole_table_targeted"))', cleanup)
        self.assertIn('$cleanupFlags["PrivateInputsOnly"] = $true', cleanup)
        self.assertIn('@cleanupFlags', cleanup)


if __name__ == "__main__":
    unittest.main()
