"""Lease and CLI timeout behavior for the four bounded background preference setters."""
import importlib.util
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/ci/verify-document-annotations.py"
spec = importlib.util.spec_from_file_location("annotation_budget", SCRIPT)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class AnnotationWriteBudgetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.smoke = gate.AnnotationSmoke(directory=Path(tmp.name), host_directory=tmp.name,
                                          endpoint="127.0.0.1:1")
        self.document = "d-abc123"
        self.lease = "l-abc123"
        self.smoke.leases[self.document] = self.lease
        self.smoke.owned[self.document] = self.smoke.session
        self.now = self.smoke.group_started
        self.smoke.remember_lease_deadline(self.document, {"expires_in_seconds": 600}, self.now)
        patcher = mock.patch.object(gate.modeling.time, "monotonic", return_value=self.now)
        self.clock = patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, *args, **kwargs):
        with mock.patch.object(self.smoke, "command", return_value={
            "lease": {"lease_id": self.lease, "expires_in_seconds": 600}
        }) as command:
            self.smoke.write(*args, document=self.document, **kwargs)
        return command.call_args_list

    def test_four_setters_use_remaining_lease_and_keep_context(self):
        for name in ("annotation-option-set", "annotation-font-set", "display-option-set",
                     "drafting-standard-set"):
            with self.subTest(name=name):
                calls = self.write("document", name, "value", expected_error="DocumentUpdateConflict",
                                   request_id="request")
                self.assertEqual(len(calls), 1)
                self.assertEqual(calls[0].args, ("document", name, "value"))
                self.assertEqual(calls[0].kwargs, dict(timeout_seconds=300, document=self.document,
                                 lease=self.lease, expected_error="DocumentUpdateConflict",
                                 allowed_error=None, request_id="request"))

    def test_renew_at_exact_grace_boundary(self):
        self.clock.return_value = self.now + 284
        self.assertEqual(len(self.write("document", "annotation-font-set")), 1)
        self.clock.return_value = self.now + 285
        calls = self.write("document", "annotation-font-set")
        self.assertEqual(calls[0], mock.call("document", "lease", "renew", self.lease, "--ttl-seconds",
                                             600, session=self.smoke.session))
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(self.write("document", "annotation-font-set")), 1)

    def test_unknown_deadline_and_expired_lease_still_renew(self):
        for ttl in (None, True, float("nan"), -1, 0, 1):
            with self.subTest(ttl=ttl):
                self.smoke.remember_lease_deadline(self.document, {"expires_in_seconds": ttl}, self.now)
                self.clock.return_value = self.now + 2
                calls = self.write("document", "display-option-set")
                self.assertEqual(calls[0].args[:3], ("document", "lease", "renew"))

    def test_slow_unknown_and_cleanup_keep_default_budget(self):
        for operation in (("document", "save"), ("document", "save-as"), ("document", "open"),
                          ("document", "other-set"), ("feature", "display-option-set")):
            with self.subTest(operation=operation):
                calls = self.write(*operation)
                self.assertEqual(calls[0].args[:3], ("document", "lease", "renew"))
                self.assertIsNone(calls[1].kwargs["timeout_seconds"])
        self.smoke.cleaning_up = True
        self.assertEqual(len(self.write("document", "annotation-option-set")), 2)

    def test_explicit_budget_is_not_reduced_or_extended(self):
        for seconds, expected_calls in ((60, 1), (600, 2), (900, 2)):
            calls = self.write("document", "drafting-standard-set", timeout_seconds=seconds)
            self.assertEqual(len(calls), expected_calls)
            self.assertEqual(calls[-1].kwargs["timeout_seconds"], seconds)
        with self.assertRaises(gate.modeling.argparse.ArgumentTypeError):
            self.write("document", "drafting-standard-set", timeout_seconds=False)

    def test_cli_deadline_and_record_are_consistent(self):
        response = {"ok": True, "action": "document.display-option-set", "request_id": "sample"}
        output = SimpleNamespace(returncode=0, stdout=json.dumps(response).encode(), stderr=b"")
        with mock.patch.object(self.smoke, "run_command", return_value=output) as run, \
                mock.patch("sys.stdout", new=io.StringIO()):
            self.smoke.write("document", "display-option-set", "field", "true", document=self.document)
        run.assert_called_once()
        command = run.call_args.args[0]
        self.assertEqual(command[command.index("--request-timeout") + 1], "300.0")
        self.assertEqual(command[command.index("--lease") + 1], self.lease)
        self.assertEqual(run.call_args.kwargs["timeout"], 315)
        self.assertEqual(self.smoke.record["events"][-1]["request_timeout_seconds"], 300)
        self.assertEqual(self.smoke.record["request_timeout_seconds"], 600)
        self.assertEqual(self.smoke.record["group_timeout_seconds"], 1800)
