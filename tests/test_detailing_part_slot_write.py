"""Portable controls for the private slot writer and its terminal evidence."""

from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from tests.test_detailing_slot_runner import load
from tests import test_detailing_slot_probe as fixtures
from swcli.hosts.native_trace import native_call
from swcli.operation_schemas import OPERATION_CATALOG

worker = load("verify-detailing-part-slot-write.py")


class PrivateSetterTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SlotProbeTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        trace = mock.patch.dict("os.environ", {"SWCLI_TRACE_NATIVE_CALLS": "1"})
        trace.start()
        self.addCleanup(trace.stop)
        fx = self.fx.fx
        self.backend = worker.Backend(fx.app, self.root, None, None, {}, 700, {})
        self.backend.session, self.backend.lease = "writer", fx.lease
        self.backend.registry, self.backend.entry, self.backend.document = fx.registry, fx.entry, fx.document

    def edit(self, **override):
        fx = self.fx.fx
        request = dict(document_id=fx.entry.document_id, field=worker.FIELD, value=True, expected_update_stamp=7,
                       lease_id=self.backend.lease["lease_id"], expected_options=self.fx.options)
        request.update(override)
        return worker.capture(self.root, worker.SET, request, lambda: self.backend.update(**request))

    def test_private_two_directions_and_same_value_emit_only_expected_native_calls(self):
        before = self.fx.options
        for value in (True, False):
            envelope = self.edit(value=value, expected_options=before)
            after = {**before, worker.FIELD: value}
            worker.check_edit(envelope, after, mode="write", initial=before)
            worker.check_edit(self.edit(value=value, expected_options=after), after, mode="same", initial=after)
            before = after
        fx = self.fx.fx
        self.assertEqual(fx.extension.SetUserPreferenceToggle.call_args_list, [mock.call(402, 0, True), mock.call(402, 0, False)])
        fx.document.SetSaveFlag.assert_called_once()
        fx.app.ActivateDoc3.assert_not_called()
        self.assertNotIn(worker.SET, OPERATION_CATALOG)

    def test_full_cas_checks_each_of_eight_and_rejects_any_other_target(self):
        before = self.fx.options
        for guard in before:
            with self.subTest(guard=guard):
                wrong = {**before, guard: not before[guard]}
                worker.check_edit(self.edit(expected_options=wrong), before, mode="snapshot", initial=before)
        for field in set(before) - {worker.FIELD}:
            with self.subTest(field=field):
                result = self.edit(field=field)["result"]
                self.assertFalse(result["ok"])
                self.assertFalse(result["mutation"]["attempted"])
        self.fx.fx.assert_untouched()

    def test_retired_real_lease_stale_stamp_readonly_and_view_only_do_not_write(self):
        before = self.fx.options
        rotation = self.backend.rotate_lease()
        self.assertNotEqual(rotation["retired"], rotation["current"])
        worker.check_edit(self.edit(lease_id=rotation["retired"]), before, mode="lease", initial=before)
        worker.check_edit(self.edit(expected_update_stamp=8), before, mode="stamp", initial=before)
        doc = self.fx.fx.document
        with mock.patch.object(doc, "IsOpenedReadOnly", return_value=True):
            worker.check_edit(self.edit(), before, mode="readonly", initial=before)
        with mock.patch.object(doc, "IsOpenedViewOnly", return_value=True):
            self.assertFalse(self.edit()["result"]["mutation"]["attempted"])
        self.fx.fx.extension.GetUserPreferenceToggle.assert_not_called()
        self.fx.fx.assert_untouched()

    def test_partial_write_preserves_first_native_failure_and_never_retries(self):
        fx = self.fx.fx

        def fails_after_change(enum, option, value):
            fx.apply(enum, option, value)
            raise RuntimeError("first COM failure")

        fx.extension.SetUserPreferenceToggle.side_effect = fails_after_change
        envelope = self.edit()
        result = envelope["result"]
        self.assertEqual(result["error"]["message"], "first COM failure")
        self.assertEqual(result["mutation"], dict(attempted=True, may_have_changed=True))
        self.assertTrue(any(row["phase"] == "error" and row["call"] == worker.gate.SETTER for row in envelope["trace"]))
        self.assertTrue(fx.native[402])
        fx.extension.SetUserPreferenceToggle.assert_called_once()
        fx.document.SetSaveFlag.assert_not_called()

    def test_strict_setter_return_and_sentinel_failure_retained(self):
        fx = self.fx.fx
        for kind in ("false", "int", "sentinel"):
            with self.subTest(kind=kind):
                fx.native = {fx.constants[symbol]: self.fx.options[field]
                             for field, symbol in worker.probe.SNAPSHOT_FIELDS.items()}

                def attempt(enum, option, value):
                    fx.apply(enum, option, value)
                    if kind == "sentinel":
                        fx.native[449] = not fx.native[449]
                        return True
                    return False if kind == "false" else 1

                fx.extension.SetUserPreferenceToggle.side_effect = attempt
                result = self.edit()["result"]
                self.assertFalse(result["ok"])
                self.assertTrue(result["mutation"]["may_have_changed"])
                if kind == "sentinel":
                    self.assertNotEqual(result["after_set"]["auto_center_marks.assembly_slots"],
                                        self.fx.options["auto_center_marks.assembly_slots"])
        self.assertEqual(fx.extension.SetUserPreferenceToggle.call_count, 3)
        fx.document.SetSaveFlag.assert_not_called()


class ReportControls(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        trace = mock.patch.dict("os.environ", {"SWCLI_TRACE_NATIVE_CALLS": "1"})
        trace.start()
        self.addCleanup(trace.stop)
        self.path = self.root / "part-slot-enabled.SLDDRW"
        self.path.write_bytes(b"portable placeholder" * 40)

    def envelope(self, operation, calls, result):
        def emit():
            for call in calls:
                native_call("portable-control", call, lambda: None)
            return result

        return worker.capture(self.root, operation, {}, emit)

    def test_save_as3_requires_raw_call_strict_true_zero_zero_and_actual_path(self):
        expected = dict(ok=True, api_saved=True, save_attempted=True, save_errors=0, save_warnings=0,
                        output=str(self.path), document=dict(modified=False, path=str(self.path)))
        good = self.envelope(worker.SAVE, [worker.SAVE_API], expected)
        worker.check_save(good, self.path)
        for key, value in (("api_saved", 1), ("save_errors", False), ("save_warnings", None), ("save_warnings", 1)):
            with self.subTest(key=key, value=value), self.assertRaises(RuntimeError):
                worker.check_save({**good, "result": {**expected, key: value}}, self.path)
        for calls in ([], ["ModelDoc2.Save3"], [worker.SAVE_API] * 2):
            with self.subTest(calls=calls), self.assertRaises(RuntimeError):
                worker.check_save(self.envelope(worker.SAVE, calls, expected), self.path)

    def test_open_checks_real_readonly_state_and_close_requires_actual_retirement(self):
        opened = self.envelope(worker.OPEN, [worker.OPEN_API, worker.ACTIVATE_API],
                               dict(ok=True, api_errors=0, api_warnings=0, read_only=True))
        state = dict(document_id="d-test", update_stamp=3, modified=False, active=False, current=False,
                     read_only=True, normal_sheet=True, path=str(self.path))
        worker.check_open(opened, state, self.path, readonly_open=True)
        for key, value in (("read_only", False), ("read_only", 1), ("modified", True)):
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                worker.check_open(opened, {**state, key: value}, self.path, readonly_open=True)
        closed = self.envelope(worker.CLOSE, [worker.CLOSE_API],
                               dict(retired_id="d-test", native_catalog_count=1, stale_id_refused=True))
        worker.check_close(closed, "d-test")
        altered = deepcopy(closed)
        altered["result"]["native_catalog_count"] = 2
        with self.assertRaises(RuntimeError):
            worker.check_close(altered, "d-test")

    def test_private_launcher_requires_write_specific_flag(self):
        with mock.patch("sys.platform", "win32"):
            launcher = load("run-detailing-part-slot-write.py")
            with mock.patch("sys.stderr"), self.assertRaises(SystemExit):
                launcher.main(["--output-dir", str(self.root), "--execute-owned-native"])
        self.assertFalse((self.root / "private-write").exists())


class TerminalReportTests(unittest.TestCase):
    def test_full_two_case_plan_and_parent_rejects_wrong_evidence(self):
        from types import SimpleNamespace
        import json
        import os

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        trace = mock.patch.dict("os.environ", {"SWCLI_TRACE_NATIVE_CALLS": "1"})
        trace.start()
        self.addCleanup(trace.stop)
        fx = fixtures.SlotProbeTests()
        fx.setUp()
        self.addCleanup(fx.doCleanups)
        fake = fx.fx
        fake.native = {fake.constants[symbol]: worker.BASELINE[field]
                       for field, symbol in worker.probe.SNAPSHOT_FIELDS.items()}
        fake.document.GetPathName = lambda: self.doc_path
        fake.document.IsOpenedReadOnly = lambda: self.opened_readonly
        self.doc_path, self.opened_readonly = "", False
        report = dict(supervision={"worker_pid": os.getpid()})
        backend = worker.Backend(fake.app, self.root, None, None, report, 700, {})
        backend.session, backend.lease = "writer", fake.lease
        backend.registry, backend.entry, backend.document = fake.registry, fake.entry, fake.document

        fixture = dict(drafting_standard=7, views=[], drawing=dict(type=3, path=""), foreground=dict(type=1, path=""),
                       sheet=dict(projection="first-angle", unit="meter", properties=[6, 13, 1, 1, 1, .297, .210, 1]))

        def state():
            return dict(document_id=backend.entry.document_id, path=self.doc_path, title="Working drawing",
                        layout={"views": []}, foreground="owned part", modified=fake.modified, update_stamp=7,
                        normal_sheet=True, active=False, current=False, read_only=self.opened_readonly)

        def save(path):
            native_call("portable", worker.SAVE_API, lambda: path.write_bytes(bytes([int(fake.native[402])]) * 1024))
            self.doc_path, fake.modified = str(path), False
            fake.registry.refresh_key(backend.entry)
            return dict(ok=True, api_saved=True, save_attempted=True, save_errors=0, save_warnings=0,
                        output=str(path), document=dict(path=str(path), modified=False))

        def close():
            native_call("portable", worker.CLOSE_API, lambda: None)
            identifier = backend.entry.document_id
            fake.registry.release_lease(backend.lease["lease_id"], session_id=backend.session)
            fake.registry.forget(identifier)
            return dict(retired_id=identifier, native_catalog_count=1, stale_id_refused=True)

        def reopen(path, readonly):
            native_call("portable", worker.OPEN_API, lambda: None)
            native_call("portable", worker.ACTIVATE_API, lambda: None)
            self.doc_path, self.opened_readonly, fake.modified = str(path), readonly, False
            fake.native[402] = bool(path.read_bytes()[0])
            backend.entry = fake.registry.register(fake.document)
            backend.lease = fake.registry.acquire_lease(backend.entry, session_id=backend.session, ttl_seconds=60)
            return dict(ok=True, api_errors=0, api_warnings=0, read_only=readonly)

        backend.prepare = lambda: fixture
        backend.observe, backend.save, backend.close, backend.reopen = state, save, close, reopen
        engine = worker.gate.Gate(None, self.root, report)
        args = SimpleNamespace(drawing_template=None, swconst=None)
        with mock.patch.object(worker, "Backend", return_value=backend):
            worker.run_write(fake.app, 700, args, self.root, engine, report, {}, {})
        self.assertEqual(fake.extension.SetUserPreferenceToggle.call_args_list, [mock.call(402, 0, True), mock.call(402, 0, False)])
        self.assertTrue(report["plan_complete"])
        report["inputs_before"] = {}
        terminal = self.root / "report.json"

        def verify(value):
            terminal.write_text(json.dumps(value))
            # Dedicated read-run tests already exercise the shared host/wheel
            # identity proof. Here we exercise the complete new terminal plan.
            with mock.patch.object(worker.readonly, "verify_run"), mock.patch.object(worker, "check_inputs", return_value={}):
                return worker.verify_report(self.root, {"process_id": os.getpid()}, args)

        self.assertEqual(verify(report)["writes"][1]["file"], report["writes"][1]["file"])
        for label, change in (
            ("not a retired lease", lambda bad: bad["writes"][0]["lease_rotation"].update(retired="l-substituted")),
            ("not a fresh read-only ID", lambda bad: bad["writes"][1]["readonly_state"].update(
                document_id=bad["writes"][0]["readonly_state"]["document_id"])),
            ("synthetic CAS", lambda bad: bad["writes"][1]["snapshot"]["request"].update(expected_options=worker.BASELINE)),
            ("unbound trace", lambda bad: bad["writes"][1]["save"]["trace"][1].update(stage="substituted")),
        ):
            bad = deepcopy(report)
            change(bad)
            with self.subTest(label=label), self.assertRaises(RuntimeError):
                verify(bad)
        (self.root / worker.CASES[0][0]).write_bytes(b"altered archive" * 80)
        with self.assertRaisesRegex(RuntimeError, "retained SLDDRW bytes"):
            verify(report)



if __name__ == "__main__":
    unittest.main()
