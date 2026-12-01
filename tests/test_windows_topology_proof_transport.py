"""Host-only transport controls. No Parallels or SOLIDWORKS process is started."""

import base64
import importlib.util
import json
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

PATH = Path(__file__).resolve().parents[1] / "scripts" / "dev" / "windows-topology-proof-transport.py"
SPEC = importlib.util.spec_from_file_location("windows_topology_proof_transport", PATH)
transport = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(transport)


class TransportTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source = self.root / "editable"
        self.snapshot = self.root / "frozen"
        self.source.mkdir()
        for name in transport.FILES:
            (self.source / name).write_bytes(name.encode())
        self.hashes = transport.freeze(self.source, self.snapshot)

    def test_progress_failure_is_logged_separately_during_launch(self):
        def run(command, *, stdout, stderr):
            script = base64.b64decode(command[-1]).decode("utf-16-le")
            self.assertIn("ReadAllBytes", script)
            self.assertIn(self.hashes["scope.ps1"], script)
            if "'launch.ps1'" in script:
                self.assertIn(self.hashes["launch.ps1"], script)
                (self.source / "launch.ps1").write_bytes(b"edited scratch script")
                progress = transport.invoke(self.snapshot, "progress", self.root / "progress-receipt")
                self.assertEqual(progress["transport_exit"], 27)
                stdout.write(b"guest launcher exit=0\n")
                return CompletedProcess(command, 1)
            self.assertIn("'progress.ps1'", script)
            self.assertIn(self.hashes["progress.ps1"], script)
            stderr.write(b"progress unavailable\n")
            return CompletedProcess(command, 27)

        with patch.object(transport.subprocess, "run", side_effect=run):
            launch = transport.invoke(self.snapshot, "launch", self.root / "launch-receipt")
        self.assertEqual(launch["transport_exit"], 1)
        for action, expected in (("launch", 1), ("progress", 27)):
            receipt = transport.read_json(self.root / (action + "-receipt") / "host-receipt.json")
            self.assertEqual(receipt["transport_exit"], expected)
            self.assertIsNone(receipt["wrapper_error"])
        self.assertEqual(transport.frozen_hashes(self.snapshot), self.hashes)

    def test_modified_frozen_script_is_refused_before_parallels(self):
        script = self.snapshot / "progress.ps1"
        script.chmod(0o644)
        script.write_bytes(b"changed frozen source")
        with patch.object(transport.subprocess, "run") as launch:
            receipt = transport.invoke(self.snapshot, "progress", self.root / "progress-receipt")
        launch.assert_not_called()
        self.assertIsNone(receipt["transport_exit"])
        self.assertEqual(receipt["wrapper_error"]["message"], "frozen host transport scripts changed")

    def test_replay_preserves_each_real_worker_exit_and_separate_host_status(self):
        evidence = self.root / "replay"
        evidence.mkdir()
        archive = evidence / "native-public-originals.zip"
        with ZipFile(archive, "x") as original:
            original.writestr("launcher.exit", "1\r\n")
            for phase, worker in (("capture", 0), ("reopen", 5)):
                original.writestr(
                    f"evidence\\{phase}\\supervisor.json",
                    json.dumps(dict(worker_exit=worker, stop_exit=0, daemon_exit=0,
                                    native_exit=0, native_exit_confirmed=True)),
                )
        (evidence / "native-public-originals.guest.sha256").write_text(transport.digest(archive.read_bytes()))
        transport.write_json(evidence / "host-transport-receipt.json", {
            "host_launch_transport": {"host_exit": 2, "guest_launcher_exit_file": 1},
        })
        original_exit = transport.replay(evidence)
        self.assertEqual(original_exit["guest_launcher_exit"], 1)
        self.assertEqual(original_exit["host_transport"]["host_exit"], 2)
        self.assertEqual(original_exit["phases"]["capture"]["worker_exit"], 0)
        self.assertEqual(original_exit["phases"]["reopen"]["worker_exit"], 5)
        self.assertEqual(original_exit["phases"]["reopen"]["native_exit"], 0)


if __name__ == "__main__":
    unittest.main()
