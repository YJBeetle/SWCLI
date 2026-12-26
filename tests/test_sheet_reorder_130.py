"""Blank tab reordering exercises the native adapter through offline COM doubles."""
from contextlib import redirect_stdout
from copy import copy
import io
import json
from pathlib import Path
import runpy
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

import test_blank_sheet_rename as fixture
from swcli import cli, drawing_sheet_edits as edits
from swcli.daemon.operations import execute_operation
from swcli.hosts import windows_blank_sheet_rename as native
from swcli.mcp import DaemonBridge
from swcli.result_schemas import validate_operation_result, OperationResultInvalid
from swcli.sdk import Client


class BlankReorder(unittest.TestCase):
    def setUp(self):
        self.f = f = fixture.BlankRename()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.path = f.root / "tabs.reorder.copy.SLDDRW"
        f.source = f.root / "tabs.reorder.SLDDRW"
        f.doc.GetPathName = str(f.path)
        f.source.write_bytes(f.contents)
        f.path.write_bytes(f.contents)
        f.setup_context(patch.object(edits, "BLANK_TEMPLATES", {}))
        f.tabs[1].GetName = "中间-2"
        f.tabs.append(copy(f.tabs[0]))
        f.tabs[-1].GetID, f.tabs[-1].GetName = 27, "Review-3"
        f.views.append(copy(f.views[0]))
        f.doc.GetSheetCount = 3
        f.doc.GetViews += ((f.views[-1],),)
        rows = [dict(id=t.GetID, name=t.GetName) for t in f.tabs]
        self.args = dict(expected_sheets=rows, expected_current_sheet_id=10,
                         source_sha256=f.digest, order=[27, 10, 5])
        self.invoke = Mock(side_effect=self.change)
        self.real_bind = native._bind_reorder
        self.bind = f.setup_context(patch.object(native, "_bind_reorder", return_value=self.invoke))

    def open(self):
        with patch.object(self.f.app, "GetDocumentCount", 0):
            self.f.open()

    def test_cannot_rearm_a_loaded_drawing(self):
        self.f.open()
        self.assertIsNone(self.f.entry.blank_sheet_binding)
        self.assertFalse(self.call()["mutation"]["attempted"])
        self.invoke.assert_not_called()

    def test_native_false_recorded_even_on_later_failure(self):
        self.open()
        self.invoke.side_effect = lambda: False
        result = self.call()
        self.assertFalse(result["ok"])
        self.assertIs(result["api_reordered"], False)
        late = edits.preserve_failure(edits.REORDER, result, RuntimeError("late"))
        self.assertIs(late["api_reordered"], False)
        validate_operation_result(edits.REORDER, late)
        self.invoke.assert_called_once_with()

    def change(self):
        self.assertIsNone(self.f.entry.blank_sheet_binding)
        self.f.tabs.reverse()
        self.f.doc.GetSaveFlag = True
        return True

    def call(self, **changes):
        return self.f.call(edits.REORDER, dict(self.args, **changes))

    def test_one_native_call_no_save_positive_and_reply(self):
        f = self.f
        self.open()
        result = self.call()
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["document"]["modified"])
        self.assertEqual(result["sheets"], self.args["expected_sheets"][::-1])
        self.assertEqual(result["current_sheet_id"], 10)
        self.assertEqual(f.path.read_bytes(), f.contents)
        self.assertFalse(result["persistence_verified"])
        self.bind.assert_called_once_with(f.doc, ["Review-3", "中间-2", "Sheet1"])
        self.invoke.assert_called_once_with()
        req = dict(request_id="r", session_id="mine", document_id=f.entry.document_id,
                   expected_update_stamp=104, parameters=self.args)
        res = dict(api_version="swcli/v1", request_id="r", success=True, result=result, duration_ms=0)
        edits.validate_reply(edits.REORDER, res, req)
        for delta in (dict(source_sha256="0"*64), dict(order=[5, 10, 27]), dict(expected_current_sheet_id=5)):
            with self.assertRaises(ValueError):
                edits.validate_reply(edits.REORDER, res, dict(req, parameters=dict(self.args, **delta)))
        for delta in (dict(scope=edits.SCOPE), dict(native_write_available=False), dict(persistence_verified=True),
                      dict(document=dict(result["document"], path=str(f.source))), dict(changed=False)):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(edits.REORDER, dict(result, **delta))

    def test_zero_writes_without_explicit_source_or_with_stale_state(self):
        f = self.f
        self.open()
        no_sha = dict(self.args)
        del no_sha["source_sha256"]
        self.assertFalse(f.call(edits.REORDER, no_sha)["mutation"]["attempted"])
        self.assertFalse(self.call(source_sha256="1"*64)["mutation"]["attempted"])
        self.assertFalse(self.call(expected_current_sheet_id=27)["mutation"]["attempted"])
        self.assertFalse(self.call(expected_sheets=self.args["expected_sheets"][::-1])["mutation"]["attempted"])
        self.assertFalse(self.call(order=[5, 10, 27])["changed"])
        for obj, key, value in ((f.views[2], "GetAnnotationCount", 1),
                                (f.views[0].GetSketch, "GetSketchSegments", [object()]),
                                (f.doc, "GetViews", ((f.views[0],),)*3),
                                (f.doc, "GetSaveFlag", True),
                                (f.app, "Visible", True),
                                (f.doc, "IsOpenedReadOnly", True),
                                (f.doc, "SelectionManager", Obj(GetSelectedObjectCount2=lambda _: 1))):
            with self.subTest(key=key), patch.object(obj, key, value):
                self.assertFalse(self.call()["mutation"]["attempted"])
        f.source.write_bytes(b"changed")
        self.assertFalse(self.call()["mutation"]["attempted"])
        self.invoke.assert_not_called()

    def test_lease_lost_during_prepare_prevents_call(self):
        f = self.f
        self.open()

        def expire(*_):
            f.docs.release_lease(f.lease, session_id="mine")
            return self.invoke

        self.bind.side_effect = expire
        self.assertFalse(self.call()["mutation"]["attempted"])
        self.invoke.assert_not_called()

    def test_native_failure_does_not_rearm_write(self):
        self.open()
        self.invoke.side_effect = RuntimeError("uncertain")
        result = self.call()
        self.assertEqual(result["error"]["message"], "uncertain")
        self.assertEqual(result["mutation"], dict(attempted=True, may_have_changed=True))
        self.assertFalse(self.call()["mutation"]["attempted"])
        self.invoke.assert_called_once_with()

    def test_reject_non_boolean(self):
        self.open()
        self.invoke.side_effect = lambda: 1
        result = self.call()
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["attempted"])
        self.invoke.assert_called_once_with()

    def test_reject_replacement_despite_identical_metadata(self):
        self.open()

        def replace():
            self.change()
            self.f.tabs[0] = copy(self.f.tabs[0])
            return True

        self.invoke.side_effect = replace
        result = self.call()
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.assertNotIn("sheets", result)

    def test_modified_read_only_observation_is_explicit(self):
        f = self.f
        self.open()
        f.doc.GetSaveFlag = True
        args = dict(allow_modified_read_only=True)
        def inspect():
            return execute_operation(f.app, edits.INSPECT, args, documents=f.docs, session_id="mine",
                                     document_id=f.entry.document_id, expected_update_stamp=104)
        self.assertFalse(inspect()["ok"])
        f.doc.IsOpenedReadOnly = True
        result = execute_operation(f.app, edits.INSPECT, {}, documents=f.docs, session_id="mine",
                                   document_id=f.entry.document_id, expected_update_stamp=104)
        self.assertFalse(result["ok"])
        result = inspect()
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["document"]["modified"])
        self.assertFalse(result["persistence_verified"])
        self.assertEqual(result["sheets"], self.args["expected_sheets"])
        req = dict(request_id="r", session_id="mine", document_id=f.entry.document_id,
                   expected_update_stamp=104, parameters={})
        res = dict(api_version="swcli/v1", request_id="r", success=True, result=result, duration_ms=0)
        with self.assertRaises(ValueError):
            edits.validate_reply(edits.INSPECT, res, req)
        self.invoke.assert_not_called()

    def test_typed_order(self):
        com = Obj(VT_BOOL=11, VT_VARIANT=12, VT_ARRAY=8192, VT_BSTR=8,
                  DISPATCH_METHOD=1, MakeIID=str, IID_IDispatch="dispatch")
        dispatch = Obj(GetIDsOfNames=Mock(return_value=236), InvokeTypes=Mock(return_value=True))
        doc = Obj(_oleobj_=Obj(QueryInterface=Mock(return_value=dispatch)))
        variant = Mock(return_value="names")
        with patch.dict("sys.modules", {"pythoncom": com, "win32com.client": Obj(VARIANT=variant)}):
            invoke = self.real_bind(doc, ["甲", "乙"])
            dispatch.InvokeTypes.assert_not_called()
            self.assertIs(invoke(), True)
            dispatch.GetIDsOfNames.return_value = 999
            with self.assertRaises(ValueError):
                self.real_bind(doc, ["甲", "乙"])
        variant.assert_called_once_with(8200, ["甲", "乙"])
        dispatch.InvokeTypes.assert_called_once_with(236, 0, 1, (11, 0), ((12, 1),), "names")

    def wire(self, op, params, **context):
        ctx = {k: context.get(k) for k in ("session_id", "document_id", "expected_update_stamp", "lease_id")}
        result = execute_operation(self.f.app, op, params, documents=self.f.docs, **ctx)
        self.assertTrue(result["ok"], result)
        return dict(api_version="swcli/v1", request_id=context["request_id"], success=True, result=result, duration_ms=0)

    def test_cli(self):
        f = self.f
        self.open()
        with patch("swcli.cli.call_daemon", self.wire), redirect_stdout(io.StringIO()) as out:
            code = cli.main(["--session", "mine", "drawing", "sheet", "reorder", "--document",
                             f.entry.document_id, "--if-update-stamp", "104", "--lease", f.lease,
                             "--expected-sheets", json.dumps(self.args["expected_sheets"]),
                             "--if-current-sheet-id", "10", "--order", "27", "10", "5",
                             "--source-sha256", f.digest])
        self.assertEqual(code, 0)
        self.assertIn("Sheets reordered in memory", out.getvalue())

    def test_sdk(self):
        f = self.f
        self.open()
        with patch("swcli.sdk.client.call_daemon", self.wire):
            response = Client(session_id="mine").drawing.sheet.reorder(
                **self.args, document_id=f.entry.document_id, expected_update_stamp=104, lease_id=f.lease)
        self.assertTrue(response.require_result()["changed"])

    def test_mcp(self):
        f = self.f
        self.open()
        with patch("swcli.mcp.call_daemon", self.wire):
            response = DaemonBridge(session_id="mine").call("execute", dict(
                operation=edits.REORDER, parameters=self.args, document_id=f.entry.document_id,
                expected_update_stamp=104, lease_id=f.lease))
        self.assertTrue(response["result"]["changed"])

    def test_writer_and_reader_scripts_check_save_after_and_dirty_separately(self):
        from swcli.hosts.windows import _describe_document

        run = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/ci/verify_sheets_130.py"))["run"]
        f = self.f
        f.path.unlink()
        f.app.GetDocuments = lambda: (f.doc,) if f.app.GetDocumentCount else ()
        f.app.GetDocumentCount = 0
        events = []

        def opened(path, read_only, **kwargs):
            f.app.GetDocumentCount = 1
            f.doc.IsOpenedReadOnly = read_only
            state = dict(f.mode, requested="resolved", actual_read_only=read_only,
                         options={}, matches_request=None)
            return dict(ok=True, action="document.open", document=_describe_document(f.doc),
                        path=path, read_only=read_only, configuration=None,
                        open_mode=state, api_errors=0, api_warnings=0), f.doc

        def wire(op, params, **ctx):
            response = self.wire(op, params, **ctx)
            if op == "document.open":
                f.entry = f.docs.resolve(None, session_id=ctx["session_id"])
            return response

        def save(**kwargs):
            before = _describe_document(f.doc)
            f.doc.GetSaveFlag = False
            f.path.write_bytes(b"changed")
            return dict(ok=True, action="document.save", document=before, document_after=_describe_document(f.doc),
                        api_saved=True, save_errors=0, save_warnings=0, save_error_names=[], save_warning_names=[])

        def close(**kwargs):
            f.app.GetDocumentCount = 0
            return dict(ok=True, action="document.close", closed=True, discard=False)

        for name, method in (("open_windows_document_with_handle", opened), ("save_active_windows_document", save),
                             ("close_active_windows_document", close)):
            f.setup_context(patch("swcli.daemon.operations." + name, side_effect=method))
        with patch("swcli.sdk.client.call_daemon", wire):
            for phase in ("write", "read"):
                run(phase, "127.0.0.1:1234", f.root, lambda **row: events.append(row))
                self.assertEqual(events[-1]["stage"], "closed")
            f.doc.GetSaveFlag = True
            with self.assertRaisesRegex(RuntimeError, "modified on open"):
                run("read", "127.0.0.1:1234", f.root, lambda **row: events.append(row))
        self.assertEqual(events[-1]["checks"], dict(name_order=True, id_order=True, active_id=True,
                                                   clean=False, sha256=True))
        self.invoke.assert_called_once_with()

    def test_two_sheets_keep_active_object_when_it_moves(self):
        f = self.f
        f.tabs.pop()
        f.doc.GetSheetCount = 2
        f.doc.GetViews = f.doc.GetViews[:2]
        self.open()
        rows = self.args["expected_sheets"][:2]
        result = self.call(expected_sheets=rows, order=[10, 5])
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["sheets"], rows[::-1])
        self.assertEqual(result["current_sheet_id"], 10)
        self.bind.assert_called_once_with(f.doc, ["中间-2", "Sheet1"])

    def test_native_true_without_dirty_is_not_confirmation(self):
        self.open()

        def silent():
            self.f.tabs.reverse()
            return True

        self.invoke.side_effect = silent
        result = self.call()
        self.assertFalse(result["ok"])
        self.assertIs(result["api_reordered"], True)
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.assertNotIn("sheets", result)

    def test_invalid_digest_or_oversize_inventory(self):
        for invalid in ("x"*64, "a"*63, "A"*64, "a"*64+"\n", None):
            with self.assertRaises(ValueError):
                edits.validate_request(edits.REORDER, dict(self.args, source_sha256=invalid))
        rows = [dict(id=n, name=f"N{n}") for n in range(1, 18)]
        with self.assertRaises(ValueError):
            edits.validate_request(edits.REORDER, dict(self.args, expected_sheets=rows,
                                                       order=list(range(17, 0, -1))))
