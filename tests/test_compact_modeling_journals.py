"""No-CAD tests for lossless post-success journal packaging."""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "compact", Path(__file__).resolve().parents[1] / "scripts/ci/compact-modeling-journals.py")
tool = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(tool)


class JournalTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.root = self.dir / "swcli-native-smoke"
        self.backup = self.dir / "outside"
        self.summary = self.dir / "summary.json"
        self.env = dict(GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_REF="refs/heads/main",
                        SWCLI_NATIVE_FULL="true", SWCLI_NATIVE_PROFILE="full", GITHUB_SHA="a" * 40)
        phases = ["functional-tests", "cleanup", "hidden/runtime-sets/runtime-sets", "visible/visible"]
        self.proof = dict(schema_version=1, source=dict(scope="windows-installed-full",
                                                        host="windows", commit=self.env["GITHUB_SHA"]),
                          first_failure=None, cleanup_errors=[],
                          totals={"pass": 4, "skip": 0, "phases": 4, "fail": 0},
                          phases=[dict(name=n, status="PASS") for n in phases])
        self.summary.write_bytes(json.dumps(self.proof).encode())
        self.session = "modeling-smoke-123456789abc"
        self.root.mkdir()
        self.folder = self.root / "hidden"
        self.folder.mkdir()
        self.final = self.folder / "modeling.json"
        self.journal = self.folder / ("modeling-events-" + self.session + ".jsonl")
        self.index = self.journal.with_name(self.journal.name + ".replay.json")
        self.trace = self.folder / "swclid.stderr.log"
        self.trace.write_bytes(b"native trace, do not change")
        command = ["swcli", "--session", self.session, "--request-timeout", "10",
                   "--request-id", "q", "document", "save", "--json"]
        begin = dict(command=command, state="running", request_timeout_seconds=10.)
        end = dict(begin, state="completed", returncode=1, stdout='{"ok": false}\r\n',
                   stderr="原始错误", result={"ok": False, "type": "DocumentReadOnly"})
        self.report = dict(session_id=self.session, state="completed", success=True,
                           cleanup_errors=[], events=[end])
        self.final_bytes = json.dumps(self.report, ensure_ascii=False, indent=2).encode()
        self.final.write_bytes(self.final_bytes)
        self.raw = b"".join((json.dumps(dict(event_index=0, stage="document.save." + suffix, **event),
                                        separators=(",", ":"), ensure_ascii=False) + "\r\n").encode()
                            for suffix, event in (("started", begin), ("completed", end)))
        self.journal.write_bytes(self.raw)

    def invoke(self, *args, **env):
        messages = io.StringIO()
        with patch.dict(os.environ, dict(self.env, **env), clear=True), contextlib.redirect_stdout(
                messages), contextlib.redirect_stderr(messages):
            code = tool.main([*args, "--evidence-root", str(self.root)])
        self.output = messages.getvalue()
        return code

    def compact(self, **env):
        return self.invoke("compact", "--summary", str(self.summary),
                           "--backup-dir", str(self.backup), **env)

    def untouched(self):
        self.assertEqual(self.journal.read_bytes(), self.raw)
        self.assertFalse(self.index.exists())
        self.assertIn("Skipped", self.output)

    def test_originals_and_unicode_negative_control_roundtrip(self):
        self.assertEqual(self.compact(), 0)
        self.assertFalse(self.journal.exists())
        self.assertEqual((self.backup / "hidden" / self.journal.name).read_bytes(), self.raw)
        index = json.loads(self.index.read_bytes())
        self.assertEqual(index["journal_sha256"], hashlib.sha256(self.raw).hexdigest())
        self.assertEqual(index["events"], 1)
        self.assertNotIn("stderr", index)
        self.assertEqual(self.invoke("restore"), 0)
        self.assertEqual(self.journal.read_bytes(), self.raw)
        self.assertEqual(self.trace.read_bytes(), b"native trace, do not change")
        self.assertEqual(self.final.read_bytes(), self.final_bytes)

    def test_lf(self):
        content = self.raw.replace(b"\r\n", b"\n")
        self.journal.write_bytes(content)
        self.compact()
        self.assertEqual(json.loads(self.index.read_bytes())["newline"], "lf")
        self.assertEqual(self.invoke("restore"), 0)
        self.assertEqual(self.journal.read_bytes(), content)

    def test_wrong_run(self):
        for key, value in (("GITHUB_EVENT_NAME", "push"), ("GITHUB_REF", "refs/tags/v1.0.0"),
                           ("GITHUB_REF", "refs/heads/other"), ("SWCLI_NATIVE_FULL", "false"),
                           ("SWCLI_NATIVE_PROFILE", "targeted"), ("GITHUB_SHA", "b" * 40)):
            with self.subTest(key=key, value=value):
                self.compact(**{key: value})
                self.untouched()
                self.assertFalse(self.backup.exists())

    def test_bad_summary(self):
        for change in (dict(first_failure={"code": "failed"}), dict(cleanup_errors=["failed"]),
                       dict(phases=[]), dict(totals={"fail": 1}), dict(source={"host": "windows"})):
            with self.subTest(change=change):
                self.summary.write_bytes(json.dumps(dict(self.proof, **change)).encode())
                self.compact()
                self.untouched()

    def test_broken_pair_or_unknown_shape(self):
        for bad in (self.raw[:-1], self.raw + b"\r\n", self.raw * 2, self.raw.replace(b"started", b"failed"),
                    self.raw.replace(b"running", b"stalled"), self.raw.replace(b"0,", b"1,", 1)):
            with self.subTest(length=len(bad)):
                self.journal.write_bytes(bad)
                self.backup = self.dir / (hashlib.sha256(bad).hexdigest())
                self.compact()
                self.assertIn("Skipped", self.output)
                self.assertEqual(self.journal.read_bytes(), bad)
                self.assertFalse(self.index.exists())

    def test_final_incomplete_or_mismatched(self):
        for i, change in enumerate((dict(success=False), dict(state="failed"),
                                    dict(session_id="modeling-smoke-abcdef123456"), dict(events=[]),
                                    dict(cleanup_errors=["x"]), dict(checkpoint_error="x"),
                                    dict(events=[dict(self.report["events"][0], stdout="other")]))):
            with self.subTest(i=i):
                self.backup = self.dir / str(i)
                self.final.write_bytes(json.dumps(dict(self.report, **change)).encode())
                self.compact()
                self.untouched()

    def test_backup_not_inside_evidence(self):
        self.backup = self.root / "nested"
        self.compact()
        self.untouched()

    def test_missing_final(self):
        self.final.rename(self.dir / "elsewhere")
        self.compact()
        self.untouched()

    def test_restore_rejects_mutated_final(self):
        self.compact()
        self.final.write_bytes(self.final_bytes + b" ")
        self.assertEqual(self.invoke("restore"), 1)
        self.assertFalse(self.journal.exists())

    def test_restore_never_overwrites(self):
        self.compact()
        self.journal.write_bytes(b"other")
        self.assertEqual(self.invoke("restore"), 1)
        self.assertEqual(self.journal.read_bytes(), b"other")

    def test_forged_index_cannot_redirect_output(self):
        self.compact()
        index = json.loads(self.index.read_bytes())
        self.index.write_bytes(json.dumps(dict(index, journal="../unexpected.jsonl")).encode())
        self.assertEqual(self.invoke("restore"), 1)
        self.assertFalse((self.root / "unexpected.jsonl").exists())
        self.assertFalse(self.journal.exists())

    def test_index_publish_fails(self):
        with patch.object(tool.os, "link", side_effect=OSError("no link support")):
            self.compact()
        self.untouched()

    def test_sidecar_collision(self):
        self.index.write_bytes(b"previous")
        self.compact()
        self.assertEqual(self.journal.read_bytes(), self.raw)
        self.assertEqual(self.index.read_bytes(), b"previous")

    def test_final_symlink(self):
        elsewhere = self.dir / "elsewhere"
        self.final.rename(elsewhere)
        try:
            self.final.symlink_to(elsewhere)
        except OSError:
            self.skipTest("no symlink privilege")
        self.compact()
        self.untouched()
