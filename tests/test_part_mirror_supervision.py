"""Exercise the mirror supervisor's failure and ownership boundaries without CAD."""
import importlib.util
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


CI = Path(__file__).resolve().parents[1] / "scripts" / "ci"


class PartMirrorSupervisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location(
            "part_mirror_supervision", CI / "supervise-part-mirror-calibration.py")
        cls.module = importlib.util.module_from_spec(spec)
        with patch.object(sys, "path", [str(CI), *sys.path]):
            spec.loader.exec_module(cls.module)

    def test_worker_timeout_preserves_actual_worker_exit(self):
        worker = Mock(**{"poll.return_value": None})
        worker.wait.side_effect = [subprocess.TimeoutExpired("worker", 600), 1]
        receipt = {}
        with TemporaryDirectory() as directory, patch.object(self.module.subprocess, "Popen", return_value=worker):
            with self.assertRaises(subprocess.TimeoutExpired):
                self.module.run_worker(["worker"], "writer", Path(directory), receipt)
        worker.kill.assert_called_once()
        self.assertEqual(receipt["worker_exit"], 1)

    def test_timeout_terminates_only_retained_cad(self):
        cad = Mock(pid=123, **{"poll.return_value": None, "wait.return_value": 1})
        retained = Mock()
        identity = dict(pid=123, image="path", creation_timestamp=5)
        receipt = {}
        m = self.module
        with TemporaryDirectory() as directory, patch.multiple(
            m, solidworks_process_ids=Mock(return_value=[]), capture=Mock(return_value=(retained, identity)),
            exited=Mock(return_value=False), terminate=Mock(),
            run_worker=Mock(side_effect=subprocess.TimeoutExpired("worker", 600)),
        ), patch.object(m.subprocess, "Popen", return_value=cad):
            args = SimpleNamespace(cad=Path("SLDWORKS.exe"), sldworks=Path("sldworks.tlb"),
                                   output_dir=Path(directory), source_commit="head")
            with self.assertRaises(subprocess.TimeoutExpired):
                m.run_phase(args, "writer", [], receipt)
            m.terminate.assert_called_once_with(retained, identity)
        cad.kill.assert_not_called()
        retained.Close.assert_called_once()
        self.assertEqual(receipt["cad_exit"], 1)
        self.assertIn("TimeoutExpired", receipt["first_error"])

    def test_reader_does_not_start_after_writer_failure(self):
        report = dict(writer={}, reader={})
        with patch.object(self.module, "run_phase", side_effect=RuntimeError("writer first error")) as launch:
            with self.assertRaisesRegex(RuntimeError, "writer first error"):
                self.module.supervise(Mock(), report)
        launch.assert_called_once()
        self.assertEqual(launch.call_args.args[1], "writer")
