"""Public sheet operations and hosted plan exercised against a synthetic COM document."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from scripts.ci.gate_support import public_drawing
from swcli import cli
from swcli.daemon.documents import DocumentLeaseConflict, DocumentRegistry
from swcli.daemon.operations import DocumentUpdateConflict, execute_operation
from swcli.daemon.server import _preserve_table_or_detail_receipt
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client


class DrawingSheets(unittest.TestCase):
    def setUp(self):
        self.names = ["Sheet1", "定位-2", "Review-3"]
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.output = Path(temporary.name)
        self.path = str(self.output / "drawing-3.SLDDRW")
        self.sheet = SimpleNamespace(GetName=self.names[1])
        self.doc = SimpleNamespace(
            GetTitle="Sample", GetPathName=lambda: self.path, GetType=3, GetUpdateStamp=7,
            GetSaveFlag=False, IsOpenedReadOnly=True, IsOpenedViewOnly=False, IsDetailingMode=False,
            GetSheetCount=3, GetSheetNames=tuple(self.names), GetCurrentSheet=self.sheet,
            SelectionManager=SimpleNamespace(GetSelectedObjectCount2=lambda mark: 0),
            GetEditSheet=True, SketchManager=SimpleNamespace(ActiveSketch=None), ActiveDrawingView=None,
            ActivateSheet=Mock(side_effect=self.switch))
        self.app = SimpleNamespace(ActiveDoc=self.doc, IsSame=lambda a, b: int(a is b),
                                   GetDocuments=lambda: (self.doc,))
        self.registry = DocumentRegistry(self.app)
        self.entry = self.registry.register(self.doc)
        self.registry.set_current(self.entry, session_id="writer")
        self.read = dict(document_id=self.entry.document_id, expected_update_stamp=7)
        self.lease = self.registry.acquire_lease(self.entry, session_id="writer", ttl_seconds=60)["lease_id"]
        self.write = dict(self.read, lease_id=self.lease)

    def switch(self, name):
        self.doc.GetCurrentSheet = SimpleNamespace(GetName=name)
        return True

    def execute(self, op, params, **context):
        result = execute_operation(self.app, op, params, documents=self.registry, **context)
        validate_operation_result(op, result)
        return result

    def activate(self, target="Review-3", current="定位-2", **options):
        return self.execute("drawing.sheet.activate", {"sheet": target, "expected_current_sheet": current},
                            **dict(dict(self.write, session_id="writer"), **options))

    def test_reads_and_same_sheet_do_not_call_activate(self):
        for action in ("list", "current"):
            result = self.execute("drawing.sheet." + action, {}, session_id="reader", **self.read)
            self.assertEqual(result["sheet_names"], self.names)
            self.assertEqual(result["current_sheet"], self.names[1])
        self.assertFalse(self.activate(target="定位-2")["changed"])
        self.doc.ActivateSheet.assert_not_called()

    def test_exact_context_and_names_required(self):
        params = dict(sheet="Review-3", expected_current_sheet="定位-2")
        for changes in ({"document_id": "active"}, {"expected_update_stamp": True}, {"lease_id": None},
                        {"document_id": None}, {"expected_update_stamp": -1}, {"lease_id": "l-x"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_operation_request("drawing.sheet.activate", params, **dict(self.write, **changes))
        for bad in ({"sheet": " "}, {"sheet": "x\0"}, {"expected_current_sheet": ""}, {"force": True}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_operation_request("drawing.sheet.activate", dict(params, **bad), **self.write)
        with self.assertRaises(ValueError):
            validate_operation_request("drawing.sheet.list", params, **self.read)

    def test_stale_stamp_or_lease_stops_before_native_call(self):
        with self.assertRaises(DocumentUpdateConflict):
            self.activate(expected_update_stamp=6)
        with self.assertRaises(DocumentLeaseConflict):
            self.activate(session_id="reader")
        with self.assertRaises(DocumentLeaseConflict):
            self.activate(lease_id="l-000000000000")
        self.doc.ActivateSheet.assert_not_called()

    def test_lease_expires_during_native_preflight(self):
        clock = self.registry._clock

        def expire(mark):
            self.registry._clock = lambda: clock() + 61
            return 0

        self.doc.SelectionManager.GetSelectedObjectCount2 = expire
        result = self.activate()
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["type"], "DocumentLeaseNotFound")
        self.assertEqual(result["mutation"], {"attempted": False, "may_have_changed": False})
        self.doc.ActivateSheet.assert_not_called()

    def test_failed_switch_rejects_contradictory_mutation(self):
        result = self.activate(current="Sheet1")
        operation = result["action"]
        for flag in (False, True):
            invalid = dict(result, mutation={"attempted": flag, "may_have_changed": not flag})
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(operation, invalid)
            response = _preserve_table_or_detail_receipt({}, operation, invalid, RuntimeError("late"))
            self.assertNotIn("result", response)

    def test_no_guessing_or_editing(self):
        for result in (self.activate(target="review-3"), self.activate(current="Sheet1")):
            self.assertFalse(result["ok"])
            self.assertFalse(result["mutation"]["attempted"])
        for member, value in (("GetEditSheet", False), ("ActiveDrawingView", object()),
                              ("IsOpenedReadOnly", False), ("GetSaveFlag", True),
                              ("IsOpenedViewOnly", True), ("IsDetailingMode", True),
                              ("SelectionManager", SimpleNamespace(GetSelectedObjectCount2=lambda mark: 1))):
            with self.subTest(member=member), patch.object(self.doc, member, value):
                self.assertFalse(self.activate()["mutation"]["attempted"])
        self.doc.ActivateSheet.assert_not_called()

    def test_only_normal_sheet_sketch_allowed(self):
        sketch = object()
        self.doc.GetFirstView = SimpleNamespace(GetSketch=sketch)
        self.sheet.GetTemplateSketch = object()
        self.doc.SketchManager.ActiveSketch = self.sheet.GetTemplateSketch
        self.assertFalse(self.activate()["mutation"]["attempted"])
        self.doc.SketchManager.ActiveSketch = sketch
        self.doc.ActivateSheet.side_effect = lambda name: setattr(self.sheet, "GetName", name) or True
        self.assertTrue(self.activate()["changed"])
        self.doc.ActivateSheet.assert_called_once_with("Review-3")

    def test_failed_or_unverified_switch_never_retries(self):
        for effect in (RuntimeError("COM error"), lambda _: False, lambda _: True,
                       lambda name: self.switch(name) and not setattr(self.doc, "GetSaveFlag", True),
                       lambda name: self.switch(name) and not setattr(self.doc, "GetUpdateStamp", 8),
                       lambda name: self.switch(name) and not setattr(self.doc, "GetSheetNames", self.names[::-1])):
            with self.subTest(effect=effect), patch.object(self.doc, "ActivateSheet", side_effect=effect) as call, \
                    patch.object(self.doc, "GetSaveFlag", False), patch.object(self.doc, "GetUpdateStamp", 7), \
                    patch.object(self.doc, "GetSheetNames", self.names), patch.object(self.doc, "GetCurrentSheet", self.sheet):
                result = self.activate()
                self.assertFalse(result["ok"])
                self.assertEqual(result["mutation"], {"attempted": True, "may_have_changed": True})
                call.assert_called_once_with("Review-3")

    def test_worker_postflight_failure_preserves_switch_boundary(self):
        original = self.activate()
        operation = original["action"]
        for item in (original, dict(original, sheet_names=[None])):
            receipt = _preserve_table_or_detail_receipt({}, operation, item, RuntimeError("late"))["result"]
            validate_operation_result(operation, receipt)
            self.assertFalse(receipt["ok"])
            self.assertEqual(receipt["mutation"], {"attempted": True, "may_have_changed": True})
            self.assertEqual(receipt["error"]["message"], "late")

    def test_receipt_rejects_inconsistent_state(self):
        result = self.activate()
        for change in ({"changed": False}, {"requested_sheet": "Sheet1"}, {"current_sheet": "missing"},
                       {"sheet_names": ["定位-2", "Review-3", "review-3"]}, {"update_stamp": 9},
                       {"document": dict(result["document"], modified=True)}):
            with self.subTest(change=change), self.assertRaises(OperationResultInvalid):
                validate_operation_result("drawing.sheet.activate", dict(result, **change))

    def test_hosted_plan_through_all_public_frontends(self):
        # Only open/close and the transport are stubbed. Use real parsing, SDK and MCP routing.
        def wire(operation, parameters, **kw):
            context = {k: kw.get(k) for k in ("session_id", "document_id", "lease_id", "expected_update_stamp")}
            result = self.execute(operation, parameters, **context)
            return dict(api_version="swcli/v1", success=True, duration_ms=0, result=result,
                        request_id=kw["request_id"])

        def command(label, *argv, expected=0):
            if label == "sheet-open":
                return dict(document=self.registry.describe(self.entry, session_id="writer"),
                            api_errors=0, read_only=True)
            if label == "sheet-lease":
                return {"lease": {"lease_id": self.lease}}
            if label == "sheet-close":
                return {"closed": True, "discard": False}
            if label == "sheet-empty":
                return {"count": 0}
            with redirect_stdout(io.StringIO()) as stream:
                self.assertEqual(cli.main(["--session", "writer", *argv, "--json"]), expected, stream.getvalue())
            return json.loads(stream.getvalue())

        def sdk(label, operation, params, **context):
            method = getattr(Client(session_id="writer").drawing.sheet, operation.split(".")[-1])
            return method(**params, **context).result

        def mcp(label, operation, params, **context):
            envelope = DaemonBridge(session_id="writer").call(
                "execute", dict(operation=operation, parameters=params, **context))
            self.assertTrue(envelope["success"], envelope)
            return envelope["result"]

        with patch("swcli.cli.call_daemon", wire), \
                patch("swcli.sdk.client.call_daemon", wire), patch("swcli.mcp.call_daemon", wire):
            output = self.output
            Path(self.path).write_bytes(b"fixture")
            report = public_drawing.run(SimpleNamespace(cli=command, sdk=sdk, mcp=mcp), output)
            self.assertEqual(report["current_sequence"], ["定位-2", "Review-3", "Review-3", "定位-2"])
            self.assertEqual(self.doc.ActivateSheet.call_count, 2)
