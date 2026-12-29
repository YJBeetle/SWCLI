"""Offline entity.face-trace request, dispatch and reply binding checks."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from swcli import cli, face_trace, mcp, PROTOCOL_VERSION
from swcli.daemon import operations
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.sdk import Client, ProtocolError

OP = face_trace.OP
CTX = dict(document_id="d-ab12cd", expected_update_stamp=0)
PARAMS = dict(witness_mm=[[-10, 15, 5], [10, 15, 5]])
ARGS = ["entity", "face-trace", "--witness-mm", "-10", "15", "5", "--witness-mm", "10", "15", "5",
        "--document", CTX["document_id"], "--if-update-stamp", "0", "--json"]


def capture_token():
    return face_trace.encode(dict(path=r"c:\p.sldprt", configuration="Default", stamp=0, body="Yg",
                                  faces=["YQ"], bounds=[[-20000, 0, 20000, 10000]], plane=[1, 15000, 1],
                                  witness_mm=PARAMS["witness_mm"], indices=[0, 0]))


class FaceTraceRoutes(unittest.TestCase):
    def test_read_only_scope_and_stale_document(self):
        spec = OPERATION_CATALOG[OP]
        self.assertTrue(spec.selected_document)
        self.assertFalse(spec.lease_guarded or spec.temporary_activation)
        self.assertEqual(spec.parameters["x-swcli-context"], dict(
            document_id="required", expected_update_stamp="required", lease_id="forbidden"))
        registry = Mock()
        registry.resolve.return_value.subtract_ticket = None
        registry.describe.return_value = {"update_stamp": 1}
        with patch("swcli.daemon.face_trace.face_trace_operation") as handler:
            with self.assertRaises(operations.DocumentUpdateConflict):
                operations.execute_operation(object(), OP, PARAMS, documents=registry, **CTX)
            handler.assert_not_called()
            registry.describe.return_value = {"update_stamp": 0}
            operations.execute_operation(object(), OP, PARAMS, documents=registry, **CTX)
            handler.assert_called_once()
            self.assertIs(handler.call_args.args[0].entry, registry.resolve.return_value)
            self.assertEqual(handler.call_args.args[1], PARAMS)
            self.assertIs(handler.call_args.kwargs["with_document"], operations._with_document)
            registry.temporarily_activate.assert_not_called()

    def test_reference_file_and_explicit_token_send_the_same_parameters(self):
        token = capture_token()
        expected = dict(PARAMS, reference=token)
        parser = cli.build_parser()
        direct = cli._typed_operation(parser.parse_args([*ARGS, "--reference", token]))
        self.assertEqual(direct, (OP, expected, True, CTX["document_id"], 0, None))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "trace.json"
            for data in (dict(reference=token), dict(result=dict(reference=token))):
                path.write_text(json.dumps(data), encoding="utf-8")
                self.assertEqual(cli._typed_operation(parser.parse_args(
                    [*ARGS, "--reference-file", str(path)])), direct)

    def test_invalid_requests_never_reach_transport(self):
        bridge = mcp.DaemonBridge(session_id="trace")
        with patch("swcli.mcp.call_daemon") as wire:
            for change in (dict(document_id=None), dict(document_id="active"), dict(expected_update_stamp=None),
                           dict(expected_update_stamp=True), dict(expected_update_stamp=-1),
                           dict(lease_id="l-123456789abc")):
                context = dict(CTX, **change)
                with self.subTest(change=change), self.assertRaises(ValueError):
                    validate_operation_request(OP, PARAMS, **context)
                args = dict(operation=OP, parameters=PARAMS, **{k: v for k, v in context.items() if v is not None})
                self.assertFalse(bridge.call("execute", args)["success"])
            wire.assert_not_called()
        with tempfile.TemporaryDirectory() as tmp, patch("swcli.cli.call_daemon") as wire:
            path = Path(tmp) / "reference.json"
            path.write_text('{"result": {}}', encoding="utf-8")
            for extra in (["--reference-file", str(path)], ["--reference", ""], ["--witness-mm", "nan", "1", "2"],
                          ["--reference", "x", "--reference-file", str(path)]):
                with self.subTest(extra=extra), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                    cli.main([*ARGS, *extra])
            wire.assert_not_called()

    def test_capture_and_mismatched_document(self):
        token = capture_token()
        state = dict(configuration="Default", update_stamp=0, modified=False, editing=False,
                     foreground_present=True)
        doc = dict(document_id=CTX["document_id"], path=r"C:\p.sldprt", title="p.sldprt", type=1,
                   modified=False, update_stamp=0)
        value = dict(action=OP, ok=True, document=doc, session_id="trace", reference=token,
                     observation=dict(before=state, after=state, unchanged=True),
                     face_indices=[0, 0], native_status=[], native_matches=[], relation="capture")
        success = dict(api_version=PROTOCOL_VERSION, request_id="once", duration_ms=1, success=True, result=value)
        self.check_clients(success)
        foreign = dict(value, document=dict(doc, document_id="d-123456"))
        self.check_clients(dict(success, result=foreign), invalid=True)

    def test_reference_forwarding_and_reply_identity(self):
        refusal = dict(api_version=PROTOCOL_VERSION, request_id="once", duration_ms=1, success=False,
                       error=dict(code="DocumentUpdateConflict", message="changed"))
        self.check_clients(refusal, reference=capture_token())
        self.check_clients(dict(refusal, request_id="other"), reference=capture_token(), invalid=True)

    def check_clients(self, envelope, *, reference=None, invalid=False):
        params = dict(PARAMS)
        argv = ["--request-id", "once", "--session", "trace", *ARGS]
        if reference is not None:
            params["reference"] = reference
            argv.extend(["--reference", reference])
        out = StringIO()
        sdk = Client(session_id="trace")
        bridge = mcp.DaemonBridge(session_id="trace")
        with patch("swcli.cli.call_daemon", return_value=envelope) as c,                 patch("swcli.mcp.call_daemon", return_value=envelope) as m,                 patch("swcli.sdk.client.call_daemon", return_value=envelope) as s:
            with redirect_stdout(out):
                code = cli.main(argv)
            payload = json.loads(out.getvalue())
            result = bridge.call("execute", dict(operation=OP, parameters=params, request_id="once", **CTX))
            self.assertEqual(code, 0 if envelope["success"] and not invalid else 1, payload)
            if invalid:
                self.assertFalse(payload["ok"] or result["success"])
                self.assertTrue(payload["outcome_unknown"] and result["outcome_unknown"])
                with self.assertRaises(ProtocolError):
                    sdk.entity.face_trace(request_id="once", **CTX, **params)
            else:
                self.assertEqual(result, envelope)
                self.assertEqual(sdk.entity.face_trace(request_id="once", **CTX, **params).raw, envelope)
                if envelope["success"]:
                    self.assertEqual(payload, dict(envelope["result"], request_id="once"))
                else:
                    self.assertEqual(payload["error"]["type"], envelope["error"]["code"])
            for wire in (c, m, s):
                wire.assert_called_once()
                self.assertEqual(wire.call_args.args, (OP, params))
                for key, value in dict(CTX, session_id="trace", request_id="once").items():
                    self.assertEqual(wire.call_args.kwargs[key], value)
                self.assertIsNone(wire.call_args.kwargs.get("lease_id"))
