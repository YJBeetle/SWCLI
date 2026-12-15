"""E22 product-engine and public-frontend tests, never native CAD acceptance."""
from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from swcli import cli, drawing_sheet_edits as edit
from swcli.daemon.documents import DocumentRegistry, DocumentLeaseConflict
from swcli.daemon.operations import execute_operation, DocumentUpdateConflict
from swcli.daemon.server import _preserve_table_or_detail_receipt
from swcli.hosts.windows_drawing_sheet_edits import WindowsSheetMetadata
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import validate_operation_result, OperationResultInvalid
from swcli.sdk import Client, ProtocolError


ROWS = [dict(id=11, name="Sheet1"), dict(id=22, name="定位-2"), dict(id=33, name="Review-3")]


def params(operation=edit.RENAME, **changes):
    p = dict(expected_sheets=deepcopy(ROWS), expected_current_sheet_id=22)
    p.update(dict(sheet_id=11, expected_name="Sheet1", new_name="生产图-A")
             if operation == edit.RENAME else dict(order=[33, 11, 22]))
    return dict(p, **changes)


class EngineBackend:
    """Synthetic only; exercises product run_edit rather than a separate oracle."""
    def __init__(self):
        self.frame = dict(sheets=deepcopy(ROWS), current_sheet_id=22, update_stamp=7,
                          path="synthetic.SLDDRW", read_only=False, modified=False,
                          invariants={"views": {"v1": {"owner": 11, "source": "part", "configuration": "Default"}},
                                      "source_sha256": "0" * 64, "properties": [1, 2, 3]})
        self.observe = Mock(side_effect=lambda: deepcopy(self.frame))
        self.observe_after = Mock(side_effect=lambda: deepcopy(self.frame))
        self.recheck_identity = Mock()
        self.authorize_change = Mock()
        self.apply = Mock(side_effect=self.change)

    def change(self, operation, values):
        self.frame.update(sheets=edit.desired(operation, values), update_stamp=8, modified=True)
        return True if operation == edit.REORDER else None


class EditEngine(unittest.TestCase):
    def test_rename_inactive_active_and_reorder(self):
        for op, p in ((edit.RENAME, params()),
                      (edit.RENAME, params(sheet_id=22, expected_name="定位-2", new_name="生产图-B")),
                      (edit.REORDER, params(edit.REORDER))):
            with self.subTest(op=op, p=p):
                backend = EngineBackend()
                check = Mock()
                result = edit.run_edit(backend, op, p, check)
                self.assertTrue(result["ok"], result)
                self.assertEqual(result["sheets"], edit.desired(op, p))
                self.assertEqual(result["current_sheet_id"], 22)
                self.assertEqual(result["mutation"], dict(attempted=True, may_have_changed=True))
                self.assertFalse(result["persistence_verified"])
                backend.apply.assert_called_once_with(op, p)
                self.assertEqual(check.call_count, 3)

    def test_noops_never_authorize_or_apply(self):
        for op, p in ((edit.RENAME, params(new_name="Sheet1")),
                      (edit.REORDER, params(edit.REORDER, order=[11, 22, 33]))):
            backend = EngineBackend()
            result = edit.run_edit(backend, op, p, Mock())
            self.assertTrue(result["ok"], result)
            self.assertFalse(result["changed"])
            backend.apply.assert_not_called()
            backend.authorize_change.assert_not_called()

    def test_partial_failures_do_not_retry_or_publish_snapshot(self):
        for op, fault in ((edit.RENAME, RuntimeError("first COM failure")),
                          (edit.REORDER, lambda *_: False), (edit.REORDER, lambda *_: 1),
                          (edit.RENAME, lambda *_: None)):
            backend = EngineBackend()
            backend.apply.side_effect = fault
            result = edit.run_edit(backend, op, params(op), Mock())
            self.assertFalse(result["ok"])
            self.assertEqual(result["mutation"], dict(attempted=True, may_have_changed=True))
            backend.apply.assert_called_once()
            self.assertNotIn("sheets", result)
            validate_operation_result(op, result)

    def test_postflight_rejects_current_order_name_view_and_source_drift(self):
        mutations = [lambda f: f.update(current_sheet_id=11),
                     lambda f: f["sheets"].reverse(),
                     lambda f: f["sheets"][1].update(name="wrong"),
                     lambda f: f["invariants"]["views"]["v1"].update(owner=22),
                     lambda f: f["invariants"].update(source_sha256="1" * 64),
                     lambda f: f.update(update_stamp=True), lambda f: f.update(modified=False)]
        for drift in mutations:
            backend = EngineBackend()
            def change(op, p):
                backend.change(op, p)
                drift(backend.frame)
                return None
            backend.apply.side_effect = change
            result = edit.run_edit(backend, edit.RENAME, params(), Mock())
            self.assertFalse(result["ok"], result)
            self.assertTrue(result["mutation"]["may_have_changed"])
            backend.apply.assert_called_once()

    def test_expired_lease_and_identity_race_stop_before_call(self):
        for fault in ("lease", "identity", "frame", "invariants", "authorization"):
            backend = EngineBackend()
            lease = Mock()
            if fault == "lease":
                lease.side_effect = [None, ValueError("expired")]
            elif fault == "identity":
                backend.recheck_identity.side_effect = [None, ValueError("replaced")]
            elif fault == "frame":
                backend.observe.side_effect = [deepcopy(backend.frame), dict(backend.frame, current_sheet_id=11)]
            elif fault == "invariants":
                backend.frame["invariants"] = None
            else:
                backend.authorize_change.side_effect = edit.DrawingSheetNativeUnverified("blocked")
            result = edit.run_edit(backend, edit.RENAME, params(), lease)
            self.assertFalse(result["ok"], result)
            self.assertEqual(result["mutation"], dict(attempted=False, may_have_changed=False))
            backend.apply.assert_not_called()

    def test_late_lease_failure_preserves_possible_write(self):
        backend = EngineBackend()
        result = edit.run_edit(backend, edit.RENAME, params(), Mock(side_effect=[None, None, ValueError("expired after call")]))
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["may_have_changed"])
        backend.apply.assert_called_once()


class DrawingSheetEdits(unittest.TestCase):
    def test_text_output_distinguishes_unsaved_rename_and_noop(self):
        for changed, message in ((True, "renamed in memory"), (False, "metadata unchanged")):
            output = io.StringIO()
            with redirect_stdout(output):
                cli._print_action_result(dict(action=edit.RENAME, ok=True, sheets=ROWS,
                                              current_sheet_id=11, changed=changed), False)
            self.assertIn(message, output.getvalue())
            self.assertNotIn("blocked", output.getvalue())


    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name).resolve() / "drawing.SLDDRW"
        self.path.write_bytes(b"synthetic drawing, not a CAD file")
        self.handles = {r["id"]: SimpleNamespace(GetID=r["id"], GetName=r["name"], SetName=Mock()) for r in ROWS}
        self.doc = SimpleNamespace(GetTitle="E22", GetType=3, GetPathName=str(self.path), GetUpdateStamp=7,
            GetSaveFlag=False, IsOpenedReadOnly=False, IsOpenedViewOnly=False, IsDetailingMode=False,
            GetSheetCount=3, GetSheetNames=tuple(r["name"] for r in ROWS), GetCurrentSheet=self.handles[22],
            SelectionManager=SimpleNamespace(GetSelectedObjectCount2=lambda _: 0), GetEditSheet=True,
            SketchManager=SimpleNamespace(ActiveSketch=None), ActiveDrawingView=None,
            Sheet=lambda name: next(s for s in self.handles.values() if s.GetName == name),
            ReorderSheets=Mock(), ActivateSheet=Mock(), Save3=Mock(), ClearSelection2=Mock(), EditRebuild3=Mock())
        self.app = SimpleNamespace(ActiveDoc=self.doc, IsSame=lambda a, b: int(a is b), GetDocuments=lambda: (self.doc,))
        self.docs = DocumentRegistry(self.app)
        self.entry = self.docs.register(self.doc)
        self.docs.set_current(self.entry, session_id="writer")
        self.read = dict(document_id=self.entry.document_id, expected_update_stamp=7)
        self.lease = self.docs.acquire_lease(self.entry, session_id="writer", ttl_seconds=60)["lease_id"]
        self.write = dict(self.read, lease_id=self.lease)

    def execute(self, op, p=None, **changes):
        ctx = dict(self.read if op == edit.INSPECT else self.write, session_id="writer")
        ctx.update(changes)
        result = execute_operation(self.app, op, {} if op == edit.INSPECT else p or params(op), documents=self.docs, **ctx)
        validate_operation_result(op, result)
        return result

    def assert_zero_writes(self):
        for name in ("ReorderSheets", "ActivateSheet", "Save3", "ClearSelection2", "EditRebuild3"):
            getattr(self.doc, name).assert_not_called()
        for sheet in self.handles.values():
            sheet.SetName.assert_not_called()
        self.assertEqual(self.path.read_bytes(), b"synthetic drawing, not a CAD file")

    def test_inspection_and_noops_are_product_observation_only(self):
        for op, p in ((edit.INSPECT, {}), (edit.RENAME, params(new_name="Sheet1")),
                      (edit.REORDER, params(edit.REORDER, order=[11, 22, 33]))):
            result = self.execute(op, p)
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["sheets"], ROWS)
            self.assertFalse(result["native_write_available"])
            self.assertFalse(result["persistence_verified"])
        self.assert_zero_writes()

    def test_real_adapter_has_no_native_write_bypass(self):
        with patch.dict("os.environ", {"SWCLI_E22_NATIVE_VERIFIED": "1"}):
            for op in edit.WRITES:
                result = self.execute(op)
                self.assertFalse(result["ok"])
                self.assertEqual(result["error"]["type"], "DrawingSheetNativeUnverified")
                self.assertFalse(result["mutation"]["attempted"])
        self.assert_zero_writes()

    def test_names_and_permutations_fail_before_transport(self):
        bad = [params(new_name=n) for n in ("", " x", "x ", "x\0", "x\x7f", "x\u200b", "x"*257,
                                           "定位-2", "review-3", "sheet1")]
        bad += [params(sheet_id=True), params(sheet_id=99), params(expected_name="定位-2"),
                params(expected_current_sheet_id=True), params(expected_sheets=ROWS[:1]),
                params(native_verified=True)]
        unicode_rows = deepcopy(ROWS)
        unicode_rows[1]["name"] = "é"
        bad.append(params(expected_sheets=unicode_rows, new_name="e\u0301"))
        for p in bad:
            with self.subTest(p=p), self.assertRaises(ValueError):
                validate_operation_request(edit.RENAME, p, **self.write)
        for order in ([11, 11, 22], [11, 22], [11, 22, 99], [True, 22, 33], "11,22,33", [11,22,33,44]):
            with self.subTest(order=order), self.assertRaises(ValueError):
                validate_operation_request(edit.REORDER, params(edit.REORDER, order=order), **self.write)
        self.assert_zero_writes()

    def test_request_context_and_live_context_are_strict(self):
        for changes in (dict(document_id="active"), dict(expected_update_stamp=True),
                        dict(expected_update_stamp=-1), dict(lease_id="bad"), dict(lease_id=None)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_operation_request(edit.RENAME, params(), **dict(self.write, **changes))
        with self.assertRaises(DocumentUpdateConflict):
            self.execute(edit.RENAME, expected_update_stamp=6)
        with self.assertRaises(DocumentLeaseConflict):
            self.execute(edit.RENAME, session_id="other")
        for key, value in (("GetSaveFlag", True), ("IsOpenedReadOnly", True), ("IsOpenedViewOnly", True),
                           ("IsDetailingMode", True), ("GetEditSheet", False), ("ActiveDrawingView", object()),
                           ("SelectionManager", SimpleNamespace(GetSelectedObjectCount2=lambda _: 1)),
                           ("SketchManager", SimpleNamespace(ActiveSketch=object()))):
            with self.subTest(key=key), patch.object(self.doc, key, value):
                result = self.execute(edit.RENAME)
                self.assertFalse(result["ok"])
                self.assertFalse(result["mutation"]["attempted"])
        for p in (params(expected_sheets=list(reversed(ROWS))), params(expected_current_sheet_id=11)):
            self.assertFalse(self.execute(edit.RENAME, p)["mutation"]["attempted"])
        self.assert_zero_writes()

    def test_lease_expires_in_native_preflight(self):
        clock = self.docs._clock
        def expire(_):
            self.docs._clock = lambda: clock() + 61
            return 0
        self.doc.SelectionManager.GetSelectedObjectCount2 = expire
        result = self.execute(edit.RENAME)
        self.assertFalse(result["ok"])
        self.assertFalse(result["mutation"]["attempted"])
        self.assert_zero_writes()

    def test_same_name_id_replacement_and_same_path_replacement_rejected(self):
        backend = WindowsSheetMetadata(self.app, self.doc, str(self.path), 7)
        backend.observe()
        self.handles[11] = SimpleNamespace(GetName="Sheet1", GetID=11, SetName=Mock())
        with self.assertRaises(ValueError):
            backend.observe()
        self.path.write_bytes(b"replaced file")
        with self.assertRaises(ValueError):
            backend.context()

    def test_result_validation_rejects_lies_and_preserves_first_error(self):
        result = self.execute(edit.RENAME)
        for changes in (dict(mutation=dict(attempted=True, may_have_changed=False)), dict(changed=False),
                        dict(sheets=ROWS), dict(cleanup_errors=["wrong"]), dict(ok=True)):
            with self.subTest(changes=changes), self.assertRaises(OperationResultInvalid):
                validate_operation_result(edit.RENAME, dict(result, **changes))
        receipt = _preserve_table_or_detail_receipt({}, edit.RENAME, result, RuntimeError("late"))["result"]
        validate_operation_result(edit.RENAME, receipt)
        self.assertEqual(receipt["error"]["type"], "DrawingSheetNativeUnverified")
        self.assertEqual(receipt["error"]["worker_error"]["message"], "late")
        success = self.execute(edit.RENAME, params(new_name="Sheet1"))
        partial = _preserve_table_or_detail_receipt({}, edit.RENAME, success, RuntimeError("late"))["result"]
        validate_operation_result(edit.RENAME, partial)
        self.assertNotIn("sheets", partial)
        malformed = dict(result, cleanup_errors=None, mutation=dict(attempted=True, may_have_changed=True))
        recovered = _preserve_table_or_detail_receipt({}, edit.RENAME, malformed, RuntimeError("late"))["result"]
        validate_operation_result(edit.RENAME, recovered)
        self.assertTrue(recovered["mutation"]["may_have_changed"])
        self.assertEqual(recovered["cleanup_errors"][0]["type"], "InvalidCleanupReceipt")

    def wire(self, operation, parameters, **context):
        ctx = {k: context[k] for k in ("session_id", "document_id", "expected_update_stamp", "lease_id") if k in context}
        result = self.execute(operation, parameters, **ctx)
        envelope = dict(api_version="swcli/v1", request_id=context["request_id"], success=result["ok"], duration_ms=0, result=result)
        if not result["ok"]:
            envelope["error"] = dict(code=result["error"]["type"], message=result["error"]["message"])
        return envelope

    def test_cli_sdk_mcp_real_routing_observation_noop_and_refusal(self):
        with patch("swcli.cli.call_daemon", self.wire), patch("swcli.sdk.client.call_daemon", self.wire), \
                patch("swcli.mcp.call_daemon", self.wire):
            for op, p in ((edit.INSPECT, {}), (edit.RENAME, params()), (edit.RENAME, params(new_name="Sheet1")),
                          (edit.REORDER, params(edit.REORDER)), (edit.REORDER, params(edit.REORDER, order=[11,22,33]))):
                context = self.read if op == edit.INSPECT else self.write
                expected = op == edit.INSPECT or edit.desired(op, p) == ROWS
                sdk = getattr(Client(session_id="writer").drawing.sheet, op.rsplit(".", 1)[1].replace("-", "_"))
                result = sdk(**p, **context).result
                self.assertEqual(result["ok"], expected)
                result = DaemonBridge(session_id="writer").call("execute", dict(operation=op, parameters=p, **context))
                self.assertEqual(result["success"], expected, result)
                argv = ["--session", "writer", "drawing", "sheet", op.rsplit(".", 1)[1],
                        "--document", self.entry.document_id, "--if-update-stamp", "7", "--json"]
                if op in edit.WRITES:
                    argv += ["--lease", self.lease, "--expected-sheets", json.dumps(p["expected_sheets"]), "--if-current-sheet-id", "22"]
                    if op == edit.RENAME:
                        argv += ["--sheet-id", "11", "--expected-name", "Sheet1", "--new-name", p["new_name"]]
                    else:
                        argv += ["--order", *map(str, p["order"])]
                with redirect_stdout(io.StringIO()) as output:
                    code = cli.main(argv)
                self.assertEqual(code, 0 if expected else 1, output.getvalue())
                self.assertEqual(json.loads(output.getvalue())["ok"], expected)
        self.assert_zero_writes()

    def test_reply_cross_document_and_malformed_failure_rejected(self):
        request = dict(request_id="r", session_id="writer", parameters={}, **self.read)
        response = self.wire(edit.INSPECT, **request)
        edit.validate_reply(edit.INSPECT, response, request)
        response["result"]["document"]["document_id"] = "d-000000"
        with self.assertRaises(ValueError):
            edit.validate_reply(edit.INSPECT, response, request)
        def broken(operation, parameters, **context):
            response = self.wire(operation, parameters, **context)
            response["result"]["mutation"]["may_have_changed"] = True
            return response
        with patch("swcli.sdk.client.call_daemon", broken), self.assertRaises(ProtocolError):
            Client(session_id="writer").drawing.sheet.rename(**params(), **self.write)
        with patch("swcli.mcp.call_daemon", broken):
            reply = DaemonBridge(session_id="writer").call("execute", dict(operation=edit.RENAME, parameters=params(), **self.write))
            self.assertFalse(reply["success"])
            self.assertTrue(reply["outcome_unknown"])

    def test_windows_script_runs_all_frontends_without_lifecycle_or_write(self):
        import runpy
        script = Path(__file__).resolve().parents[1] / "scripts/ci/verify-drawing-sheet-edits.py"
        module = runpy.run_path(str(script))
        args = SimpleNamespace(drawing=self.path, endpoint="tcp://127.0.0.1:49181", session="writer",
                               document=self.entry.document_id, stamp=7, lease=self.lease)
        report = dict(records=[])

        def command(argv, **options):
            self.assertEqual(argv[1:6], ["-I", "-X", "utf8", "-m", "swcli"])
            with redirect_stdout(io.StringIO()) as stream:
                code = cli.main(argv[6:])
            return SimpleNamespace(returncode=code, stdout=stream.getvalue(), stderr="")

        with patch("swcli.cli.call_daemon", self.wire), patch("swcli.sdk.client.call_daemon", self.wire), \
                patch("swcli.mcp.call_daemon", self.wire), patch("subprocess.run", side_effect=command):
            module["run"](args, report)
        self.assertTrue(report["refusal_smoke_pass"])
        self.assertEqual(len(report["records"]), 37)
        self.assertEqual(report["before_sha256"], report["after_sha256"])
        self.assert_zero_writes()

    def test_inventory_parser_and_false_native_success_are_rejected(self):
        for text in ('[{"id":11,"id":22,"name":"x"}]', '[{"id":NaN,"name":"x"}]',
                     '[{"id":true,"name":"x"}]', 'null'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                edit.parse_inventory(text)
        result = self.execute(edit.RENAME, params(new_name="Sheet1"))
        for changes in (dict(changed=True), dict(native_write_available=True), dict(persistence_verified=True)):
            with self.subTest(changes=changes), self.assertRaises(OperationResultInvalid):
                validate_operation_result(edit.RENAME, dict(result, **changes))

    def test_discovery_never_advertises_native_success_or_activation(self):
        for op in edit.OPERATIONS:
            spec = OPERATION_CATALOG[op]
            self.assertIn("blocked", spec.parameters["description"])
            self.assertFalse(spec.temporary_activation)
            self.assertEqual(spec.lease_guarded, op in edit.WRITES)


if __name__ == "__main__":
    unittest.main()
