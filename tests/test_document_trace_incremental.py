"""Check the two actual CLI trace adapters against a growing daemon stderr."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


CI = Path(__file__).resolve().parents[1] / "scripts" / "ci"
spec = importlib.util.spec_from_file_location("trace_preferences", CI / "verify-document-preferences.py")
preferences = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preferences)
annotations = preferences.support


class IncrementalEvidence(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "stderr.log"
        self.reset()

    def reset(self, preference=False):
        self.trace = preferences.PreferenceTrace(self.path) if preference else annotations.NativeTrace(self.path)
        self.command = "display-option-set" if preference else "annotation-option-set"
        self.gate = SimpleNamespace(record={"events": []})

    def rows(self, request):
        operation = "document." + self.command
        record = dict(event="swcli.native-call", operation=operation, request_id=request,
                      sequence=0, worker_pid=1234, call=operation, phase="begin")
        return (json.dumps(record).encode() + b"\r\n",
                json.dumps(dict(record, phase="end", duration_ms=1)).encode() + b"\r\n")

    def append(self, request):
        with self.path.open("ab") as stream:
            stream.writelines(self.rows(request))

    def verify(self, request):
        self.gate.record["events"].append({
            "command": ["swcli", "document", self.command],
            "result": {"request_id": request, "ok": False, "error": {"type": "DocumentLeaseConflict"}},
        })
        if self.command == "display-option-set":
            return self.trace.verify(self.gate, "display", rejected=True)
        return self.trace.verify(self.gate, setters=0, mark_dirty=0)

    def test_append_only_and_cleanup_snapshot(self):
        for preference in (True, False):
            with self.subTest(preference=preference):
                self.reset(preference)
                self.path.write_bytes(b"\xef\xbb\xbfplain stderr\r\n")
                with patch.object(json, "loads", wraps=json.loads) as loads:
                    for i in range(10):
                        request = f"r{i}"
                        self.append(request)
                        self.assertEqual(self.verify(request)["request_id"], request)
                    self.append("cleanup")
                    snapshot = self.trace.snapshot()
                    # One plain line, ten verified pairs, one cleanup pair.
                    self.assertEqual(loads.call_count, 23)
                raw = self.path.read_bytes()
                self.assertEqual(snapshot, dict(path=str(self.path), prefix_size_bytes=len(raw),
                                                prefix_sha256=hashlib.sha256(raw).hexdigest(),
                                                verified_request_count=10))

    def test_interleaved_requests_already_on_disk(self):
        a, b = self.rows("a"), self.rows("b")
        self.path.write_bytes(b"\xef\xbb\xbf" + b[0] + a[0] + b[1] + a[1])
        self.verify("a")
        self.verify("b")
        self.assertEqual(self.trace.snapshot()["verified_request_count"], 2)

    def test_repeated_cli_id(self):
        self.append("a")
        self.verify("a")
        with self.assertRaisesRegex(RuntimeError, "fresh CLI request ID"):
            self.verify("a")

    def test_duplicate_pair_already_on_disk(self):
        self.append("a")
        self.append("a")
        with self.assertRaisesRegex(RuntimeError, "boundaries"):
            self.verify("a")

    def test_duplicate_arrives_on_next_request(self):
        self.append("a")
        self.verify("a")
        self.append("b")
        self.append("a")
        with self.assertRaisesRegex(RuntimeError, "verified request"):
            self.verify("b")

    def test_late_row_for_checked_request_during_cleanup(self):
        self.append("a")
        self.verify("a")
        with self.path.open("ab") as stream:
            stream.write(self.rows("a")[1])
        with self.assertRaisesRegex(RuntimeError, "verified request"):
            self.trace.snapshot()

    def test_shrinking_file(self):
        self.append("a")
        self.verify("a")
        self.path.write_bytes(b"")
        with self.assertRaisesRegex(RuntimeError, "truncated"):
            self.verify("b")

    def test_same_size_replacement(self):
        self.append("a")
        self.verify("a")
        other = self.path.with_suffix(".new")
        other.write_bytes(self.path.read_bytes())
        other.replace(self.path)
        with self.assertRaisesRegex(RuntimeError, "replaced"):
            self.trace.snapshot()

    def test_overwrite_prefix_then_append(self):
        self.append("a")
        self.verify("a")
        self.path.write_bytes(b"".join(self.rows("b")))
        self.append("c")
        self.verify("c")
        with self.assertRaisesRegex(RuntimeError, "prefix changed"):
            self.trace.snapshot()

    def test_tampered_pending_range(self):
        self.append("a")
        self.append("b")
        self.verify("a")
        self.path.write_bytes(self.path.read_bytes().replace(b"1234", b"5678"))
        with self.assertRaisesRegex(RuntimeError, "request prefix changed"):
            self.verify("b")

    def test_unterminated_full_json_not_trusted(self):
        self.path.write_bytes(b"".join(self.rows("a")).rstrip())
        with self.assertRaisesRegex(RuntimeError, "incomplete final line"):
            self.verify("a")

    def test_partial_tail_after_last_verify(self):
        self.append("a")
        self.verify("a")
        with self.path.open("ab") as stream:
            stream.write(b'{"event": "swcli.native-call",')
        with self.assertRaisesRegex(RuntimeError, "incomplete final line"):
            self.trace.snapshot()

    def test_malformed_unrelated_record_is_still_fatal(self):
        for preference, message in ((False, "malformed native trace evidence"), (True, "native trace line is malformed")):
            with self.subTest(preference=preference):
                self.reset(preference)
                self.path.write_bytes(b'{"event":"swcli.native-call",\n')
                self.append("a")
                with self.assertRaisesRegex(RuntimeError, message):
                    self.verify("a")
                with self.assertRaisesRegex(RuntimeError, "previously failed"):
                    self.trace.snapshot()
