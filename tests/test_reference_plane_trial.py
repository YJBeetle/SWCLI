"""Exercise the public writer's request contexts without opening CAD."""
import hashlib
from pathlib import Path
import runpy
import tempfile
from types import SimpleNamespace
import unittest

from swcli import reference_planes as plane


class WriterLeaseTest(unittest.TestCase):
    def test_plane_reads_use_the_same_lease_as_writes(self):
        script = Path(__file__).resolve().parents[1] / "scripts/ci/verify-reference-planes-public.py"
        runner = runpy.run_path(str(script))["Runner"]
        calls = []

        class Trial(runner):
            def __init__(self, directory):
                self.args = SimpleNamespace(template="blank", manifest=None, candidate_sha="a" * 40)
                self.directory = Path(directory)
                self.report = {}

            def runtime(self):
                return {}

            def invoke(self, operation, params=None, **context):
                if operation == "document.save-as":
                    Path(params["output"]).write_bytes(b"example")
                if operation in plane.OPERATIONS:
                    calls.append((operation, context.get("lease_id")))
                return {
                    "documents": [], "document": {"document_id": "d-abcdef", "update_stamp": 12},
                    "lease": {"lease_id": "l-abcdefghjkmn"}, "plane": {"feature_id": "f-abcdef"},
                    "sketch_id": "s-abcdef", "reference": "test", "configuration": "Default",
                    "file_sha256": hashlib.sha256(b"example").hexdigest(),
                }

        with tempfile.TemporaryDirectory() as directory:
            Trial(directory).writer()
        reads = [op for op, _ in calls if op not in plane.WRITES]
        self.assertEqual(reads, [plane.INSPECT, plane.SUPPORT, plane.SUPPORT, plane.CAPTURE])
        for op, lease in calls:
            with self.subTest(operation=op):
                self.assertEqual(lease, "l-abcdefghjkmn")


class CliEnvelopeTest(unittest.TestCase):
    def test_only_matching_transport_id_removed_and_stdout_preserved(self):
        import json
        from unittest.mock import patch
        script = Path(__file__).resolve().parents[1] / "scripts/ci/verify-reference-planes-public.py"
        runner = runpy.run_path(str(script))["Runner"]
        with tempfile.TemporaryDirectory() as directory:
            trial = runner.__new__(runner)
            trial.args = SimpleNamespace(route="cli", endpoint="localhost:18495")
            trial.client = SimpleNamespace(session_id="trial")
            trial.report, trial.sequence, trial.directory = {"calls": []}, 0, Path(directory)
            for mode in ("ok", "missing", "mismatch", "replay", "exit"):
                def invoke(command, **kwargs):
                    receipt = dict(ok=True, request_id=command[command.index("--request-id") + 1])
                    if mode == "missing":
                        del receipt["request_id"]
                    if mode == "mismatch":
                        receipt["request_id"] = "wrong"
                    if mode == "replay":
                        receipt["replayed"] = True
                    return SimpleNamespace(returncode=int(mode == "exit"), stdout=json.dumps(receipt), stderr="")
                with self.subTest(mode=mode), patch("subprocess.run", side_effect=invoke), patch(
                        "swcli.result_schemas.validate_operation_result") as validate:
                    if mode == "ok":
                        trial.invoke(plane.INSPECT)
                        validate.assert_called_once_with(plane.INSPECT, {"ok": True})
                        call = trial.report["calls"][-1]
                        self.assertEqual(json.loads(call["stdout"])["request_id"], call["request_id"])
                    else:
                        with self.assertRaises(RuntimeError):
                            trial.invoke(plane.INSPECT)
                        validate.assert_not_called()
