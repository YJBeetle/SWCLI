"""B10 source admission with a real temporary file and deterministic native doubles."""
import hashlib
import json
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Obj
from unittest import TestCase, mock

from swcli import boolean_subtract as b10, cli, mcp
from swcli.hosts import windows_subtract_scope as scope
from swcli.sdk import Client
from test_boolean_subtract import SubtractFixture


class ScopeTests(SubtractFixture):
    def setUp(self):
        super().setUp()
        self.root = Path(self.stack.enter_context(TemporaryDirectory())).resolve()
        self.path = self.root / "local.SLDPRT"
        self.path.write_bytes(b"fixture")
        for key, value in (("MODEL", hashlib.sha256(b"fixture").hexdigest()), ("MODEL_SIZE", 7),
                           ("sys", Obj(platform="win32"))):
            self.stack.enter_context(mock.patch.object(scope, key, value))
        self.path_check = self.patch(scope, "_local_path", return_value=True)
        self.host = self.patch(scope, "_host", return_value=((101, 10, "py"), (103, 11, "cad")))
        self.context["expected_update_stamp"] = 144
        self.doc.GetUpdateStamp = 144
        self.doc.GetPathName = str(self.path)
        self.app.GetDocumentCount = 1
        self.docs.subtract_owner = self.app
        self.docs.refresh_key(self.entry)
        self.options = dict(mode="resolved", path=str(self.path), read_only=False)
        self.opened = dict(api_errors=0, api_warnings=0, open_mode=dict(actual="resolved", matches_request=True,
                           actual_read_only=False, view_only=False))
        self.admit()
        self.assertIsNotNone(self.entry.subtract_source)

    def admit(self):
        self.app.ActiveDoc = None
        self.app.GetDocumentCount = 0
        source = scope.begin_open(self.app, self.docs, "b10", self.options)
        self.app.GetDocumentCount = 1
        self.app.ActiveDoc = self.doc
        scope.finish_open(self.app, self.docs, self.entry, "b10", source, self.opened)

    def reject(self, token=None):
        if token is None:
            prepared = self.call()
            self.assertTrue(prepared["ok"], prepared)
            self.assertIs(prepared["native_write_enabled"], False)
            token = prepared["ticket_id"]
        result = self.call(token)
        self.assertFalse(result["ok"])
        self.assertEqual(result["mutation"], b10.mutation())
        self.insert.assert_not_called()
        self.array.assert_not_called()
        self.definition.AccessSelections.assert_not_called()

    def test_absent_open_provenance(self):
        self.entry.subtract_source = None
        self.reject()

    def test_same_bytes_different_file(self):
        token = self.prepare()
        self.path.rename(self.path.with_suffix(".old"))
        self.path.write_bytes(b"fixture")
        self.reject(token)

    def test_same_size_changed_bytes(self):
        token = self.prepare()
        self.path.write_bytes(b"changed")
        self.reject(token)

    def test_other_file_same_bytes(self):
        (self.root / "another.SLDPRT").write_bytes(b"fixture")
        self.entry.subtract_source = scope.Source("b10", self.host.return_value, self.root/"another.SLDPRT",
                                                  scope._source_id(self.root/"another.SLDPRT"))
        self.reject()

    def test_opened_warnings(self):
        self.opened["api_warnings"] = 1
        self.admit()
        self.reject()

    def test_readonly_fallback(self):
        self.opened["open_mode"]["actual_read_only"] = True
        self.admit()
        self.reject()

    def test_background_open(self):
        self.assertIsNone(scope.begin_open(self.app, self.docs, "b10", self.options))

    def test_implicit_mode_open(self):
        del self.options["mode"]
        self.admit()
        self.reject()

    def test_attached_worker(self):
        self.docs.subtract_owner = None
        self.admit()
        self.reject()

    def test_nonlocal_file(self):
        self.path_check.return_value = False
        self.admit()
        self.reject()

    def test_dirty(self):
        self.doc.GetSaveFlag = True
        self.reject()

    def test_peer_document(self):
        self.app.GetDocumentCount = 2
        self.reject()

    def test_session_mismatch(self):
        self.entry.subtract_source = scope.Source("other", self.host.return_value, self.path, scope._source_id(self.path))
        self.reject()

    def test_recycled_pid(self):
        token = self.prepare()
        self.host.return_value = ((101, 10, "py"), (103, 12, "cad"))
        self.reject(token)

    def test_ineligible_cannot_arm_later(self):
        self.app.GetDocumentCount = 2
        prepared = self.call()
        self.assertIs(prepared["native_write_enabled"], False)
        self.app.GetDocumentCount = 1
        self.reject(prepared["ticket_id"])

    def test_final_preflight_drift(self):
        token = self.prepare()
        self.host.side_effect = [self.host.return_value, OSError("lost process")]
        result = self.call(token)
        self.assertFalse(result["ok"])
        self.assertFalse(result["mutation"]["attempted"])
        self.insert.assert_not_called()

    def test_late_drift_discards_apparent_result(self):
        token = self.prepare()
        self.doc.EditRebuild3.side_effect = lambda: self.path.write_bytes(b"changed") == 7
        result = self.call(token)
        self.assertFalse(result["ok"])
        self.assertTrue(all(result["mutation"].values()))
        self.assertNotIn("feature", result)
        self.assertNotIn("volume_accounting", result)
        self.assertIsNone(self.entry.subtract_source)

    def test_unknown_attempt_retires_generation(self):
        self.insert.side_effect = RuntimeError("native timeout")
        result = self.call(self.prepare())
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.assertIsNone(self.entry.subtract_source)
        self.assertFalse(self.call()["native_write_enabled"])
        self.insert.assert_called_once()

    def test_three_clients_receive_verified_creation(self):
        prepared = self.call()
        self.assertTrue(prepared["native_write_enabled"])
        ticket = prepared["ticket_id"]
        created = self.call(ticket)
        self.assertTrue(created["ok"], created)
        self.assertIsNone(self.entry.subtract_source)
        self.insert.assert_called_once()
        self.assertEqual(self.path.read_bytes(), b"fixture")
        ctx = {k: v for k, v in self.context.items() if k != "session_id"}
        for operation, result in ((b10.PREPARE, prepared), (b10.CREATE, created)):
            params = dict(self.roles, **({"ticket_id": ticket} if operation == b10.CREATE else {}))
            reply = dict(api_version="swcli/v1", duration_ms=1, request_id="b10-test", success=True, result=result)
            method = getattr(Client(session_id="b10").feature, operation.split(".")[1].replace("-", "_"))
            with mock.patch("swcli.sdk.client.call_daemon", return_value=deepcopy(reply)):
                self.assertEqual(method(**params, **ctx, request_id="b10-test").result, result)
            with mock.patch("swcli.mcp.call_daemon", return_value=deepcopy(reply)):
                self.assertEqual(mcp.DaemonBridge(session_id="b10").call("execute",
                    dict(operation=operation, parameters=params, request_id="b10-test", **ctx)), reply)
            args = ["--session", "b10", "--request-id", "b10-test", "feature", operation.split(".")[1],
                    "--main-feature-id", self.ids[0], "--tool-feature-id", self.ids[1],
                    "--document", self.entry.document_id, "--lease", ctx["lease_id"], "--if-update-stamp", "144", "--json"]
            if operation == b10.CREATE:
                args.extend(["--ticket-id", ticket])
            with mock.patch.object(cli, "call_daemon", return_value=deepcopy(reply)), redirect_stdout(StringIO()) as out:
                self.assertEqual(cli.main(args), 0)
            self.assertEqual(json.loads(out.getvalue()), dict(result, request_id="b10-test"))


class ProcessTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.app = Obj(Visible=False, GetProcessID=11, RevisionNumber="33.5.0", GetExecutablePath=str(self.root))
        self.ids = dict(pid_namespace="windows", errors=[], processes=[dict(process_id=11, visible=False)])
        self.exe = self.root / "SLDWORKS.exe"
        files = {"SLDWORKS.exe": b"pe", "swconst.tlb": b"const", "sldworks.tlb": b"app"}
        for name, data in files.items():
            (self.root/name).write_bytes(data)
        self.library = {k:hashlib.sha256(v).hexdigest() for k,v in files.items()}

    def observe(self, app):
        with mock.patch.object(scope, "sys", Obj(platform="win32")), \
             mock.patch("swcli.hosts.windows_document_preferences_guard.require_native_windows"), \
             mock.patch.object(scope, "native_inventory", return_value=self.ids), \
             mock.patch.object(scope, "_INSTALL", self.library), \
             mock.patch.object(scope, "_native_process", side_effect=lambda pid: (pid, 7, self.exe)):
            return scope._host(self.app, app)

    def test_owner_required(self):
        for candidate in (None, True, deepcopy(self.app)):
            with self.assertRaises(b10.SubtractError):
                self.observe(candidate)

    def test_installation(self):
        self.assertEqual(self.observe(self.app)[1], (11, 7, self.exe))
        (self.root / "sldworks.tlb").write_bytes(b"new")
        with self.assertRaises(b10.SubtractError):
            self.observe(self.app)

    def test_native_scope(self):
        self.app.Visible = True
        with self.assertRaises(b10.SubtractError):
            self.observe(self.app)
        self.app.Visible = False
        self.app.RevisionNumber = "33.4.0"
        with self.assertRaises(b10.SubtractError):
            self.observe(self.app)

    def test_process_inventory(self):
        for processes in ([], None, [dict(process_id=11, visible=None)], [dict(process_id=11, visible=True)],
                          [dict(process_id=11, visible=False),dict(process_id=12,visible=False)]):
            self.ids["processes"] = processes
            with self.assertRaises(b10.SubtractError):
                self.observe(self.app)

    def test_process_architecture_and_close(self):
        import ctypes
        class API:
            def __init__(self, invoke):
                self.invoke = invoke
            def __call__(self, *args):
                return self.invoke(*args)
        def machine(_, process, native):
            process._obj.value = self.proc
            native._obj.value = self.os
            return True
        def image(_, flags, buf, size):
            buf.value = str(self.exe)
            return True
        def clock(_, created, *args):
            created._obj.dwLowDateTime = 9
            return True
        closed = []
        kernel = Obj(OpenProcess=API(lambda *args:17), CloseHandle=API(closed.append), IsWow64Process2=API(machine),
                     QueryFullProcessImageNameW=API(image), GetProcessTimes=API(clock))
        with mock.patch.object(ctypes,"WinDLL",create=True,return_value=kernel):
            for self.proc,self.os in ((0,0xAA64),(0x8664,0xAA64),(0x14c,0x8664)):
                with self.assertRaises(b10.SubtractError):
                    scope._native_process(11)
            self.proc,self.os=0,0x8664
            self.assertEqual(scope._native_process(11),(11,9,self.exe))
        self.assertEqual(closed,[17]*4)
