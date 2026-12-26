"""Client batch preflight, per-step receipts and real protocol transport."""

import contextlib
import io
import json
import os
from pathlib import Path
import socketserver
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from swcli.cli import main
from test_sdk import document, envelope

CONTEXT = ["--document", "d-ab12cd", "--lease", "l-ab12cd345678", "--if-update-stamp", "0"]
SAVE = {"operation": "document.save"}


def saved(request_id, stamp=1):
    return envelope({"ok": True, "action": "document.save", "document": document(stamp),
                     "document_after": document(stamp), "api_saved": True,
                     "save_errors": 0, "save_warnings": 0,
                     "save_error_names": [], "save_warning_names": []}, request_id=request_id)


def added_property(request_id):
    return envelope({
        "ok": True, "action": "document.property-add", "session_id": "bracket",
        "document": {**document(12), "modified": True},
        "scope": "document", "name": "Reviewed", "before": None,
        "property": {"name": "Reviewed", "type": "text", "type_code": 30, "raw_value": "Yes",
                     "evaluated_value": "Yes", "resolution": "resolved", "was_resolved": True, "linked": False},
        "changed": True, "mutation": {"attempted": True, "may_have_changed": True},
    }, request_id=request_id)


class BatchCliTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"SWCLI_SESSION_ID": "", "SWCLI_PATH_TRANSLATE_CMD": "",
                                      "SWCLI_ENDPOINT": "127.0.0.1:18495", "SWCLI_TLS": "0",
                                      "SWCLI_TLS_CA_FILE": "", "SWCLI_AUTH_TOKEN_FILE": "",
                                      "SWCLI_TLS_SERVER_NAME": ""})
        env.start()
        self.addCleanup(env.stop)

    def run_plan(self, plan, *, options=(), context=CONTEXT, as_json=True):
        raw = plan if isinstance(plan, bytes) else json.dumps(plan).encode()
        with patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw))), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            code = main([*options, "batch", "-", *context, *(["--json"] if as_json else [])])
        return code, json.loads(output.getvalue()) if as_json else output.getvalue()

    def test_real_socket_keeps_context_and_stops_after_conflict(self):
        requests = []

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                request = json.loads(self.rfile.readline())
                requests.append(request)
                first = len(requests) == 1
                reply = added_property(request["request_id"]) if first else envelope(
                    success=False, request_id=request["request_id"],
                    error={"code": "DocumentUpdateConflict", "message": "changed", "details": {"actual": 19}})
                self.wfile.write(json.dumps(reply).encode() + b"\n")

        with socketserver.TCPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
            thread.start()
            try:
                endpoint = "127.0.0.1:" + str(server.server_address[1])
                options = ["--session", "bracket", "--endpoint", endpoint, "--request-timeout", "3"]
                add = {"operation": "document.property-add", "parameters": {"name": "Reviewed", "value": "Yes"}}
                code, result = self.run_plan([add, SAVE, SAVE], options=options)
            finally:
                server.shutdown()
                thread.join()

        self.assertEqual(code, 1)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], {"step": 2, "type": "DocumentUpdateConflict", "message": "changed"})
        receipts = result["receipts"]
        self.assertEqual([r["status"] for r in receipts], ["succeeded", "failed", "not_executed"])
        self.assertEqual([r["expected_update_stamp"] for r in requests], [0, 12])
        self.assertEqual(len({r["request_id"] for r in receipts}), 3)
        for request, receipt in zip(requests, receipts):
            self.assertEqual(receipt["request_id"], request["request_id"])
            self.assertEqual(receipt["response"]["request_id"], request["request_id"])
            self.assertEqual(request["document_id"], CONTEXT[1])
            self.assertEqual(request["lease_id"], CONTEXT[3])
            self.assertEqual(request["session_id"], "bracket")
            self.assertEqual(request["timeout_ms"], 3000)
            self.assertEqual(request["operation"], receipt["operation"])
        self.assertEqual([r["operation"] for r in requests], ["document.property-add", "document.save"])
        self.assertEqual(requests[0]["parameters"], add["parameters"])
        self.assertEqual(receipts[1]["response"]["error"]["details"], {"actual": 19})
        self.assertNotIn("response", receipts[2])

    @patch("swcli.sdk.client.call_daemon")
    def test_file_default_session_and_explicit_later_stamp(self, wire):
        wire.side_effect = lambda *args, **kw: saved(kw["request_id"], kw["expected_update_stamp"])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "计划.json"
            path.write_text(json.dumps([SAVE, {**SAVE, "expected_update_stamp": 8}]), encoding="utf-8-sig")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = main(["batch", str(path), *CONTEXT, "--json"])
        self.assertEqual(code, 0)
        result = json.loads(out.getvalue())
        self.assertTrue(result["ok"])
        self.assertEqual([r["status"] for r in result["receipts"]], ["succeeded"] * 2)
        self.assertEqual([c.kwargs["expected_update_stamp"] for c in wire.call_args_list], [0, 8])
        self.assertEqual(wire.call_args.kwargs["session_id"], "default")

    @patch("swcli.sdk.client.call_daemon")
    def test_invalid_late_steps_are_rejected_before_any_write(self, wire):
        for invalid in (None, {}, {"operation": 0}, {"operation": "daemon.shutdown"},
                        {"operation": "document.open"}, {"operation": "document.inspect"},
                        {"operation": "batch"}, {**SAVE, "parameters": []}, {**SAVE, "parameters": {"extra": 1}},
                        {**SAVE, "expected_update_stamp": None}, {**SAVE, "expected_update_stamp": True},
                        {**SAVE, "expected_update_stamp": -1}, {**SAVE, "request_id": "unsafe"},
                        {**SAVE, "document_id": "d-123456"}, {**SAVE, "lease_id": CONTEXT[3]},
                        {**SAVE, "session_id": "other"}, {"operation": "document.property-add"}):
            with self.subTest(invalid=invalid):
                code, result = self.run_plan([SAVE, invalid])
                self.assertEqual(code, 2)
                self.assertEqual(result["receipts"], [])
                self.assertEqual(result["error"]["type"], "InvalidBatch")
        wire.assert_not_called()

    @patch("swcli.sdk.client.call_daemon")
    def test_json_and_context_limits(self, wire):
        for invalid in ({}, [], [SAVE] * 257, [{**SAVE, "expected_update_stamp": 1}],
                        b'\xff', b'[' + b' ' * (1024 * 1024) + b']',
                        b'[{"operation":"document.save","parameters":{"a":1,"a":2}}]',
                        b'[{"operation":"document.save","operation":"document.save"}]',
                        b'[{"operation":"document.save","expected_update_stamp":NaN}]',
                        b'[{"operation":"document.save","expected_update_stamp":1e9999}]'):
            code, result = self.run_plan(invalid)
            self.assertEqual(code, 2)
            self.assertFalse(result["ok"])
        for index, value in ((1, "active"), (1, "d-iiiiii"), (3, "invalid"), (5, "-1")):
            context = list(CONTEXT)
            context[index] = value
            self.assertEqual(self.run_plan([SAVE], context=context)[0], 2)
        invalid_token = "l-iiiiiiiiiiii"
        context = [*CONTEXT[:3], invalid_token, *CONTEXT[4:]]
        code, result = self.run_plan([SAVE], context=context)
        self.assertEqual(code, 2)
        self.assertNotIn(invalid_token, str(result))
        self.assertEqual(self.run_plan([SAVE], options=["--request-id", "ambiguous"])[0], 2)
        wire.assert_not_called()

    @patch("swcli.sdk.client.call_daemon")
    def test_ambiguous_reply_never_retries_or_runs_remaining_steps(self, wire):
        for failure in (TimeoutError("lost response"), {"success": True}):
            wire.reset_mock()
            wire.side_effect = [failure]
            code, result = self.run_plan([SAVE, SAVE])
            self.assertEqual(code, 1)
            self.assertEqual([r["status"] for r in result["receipts"]], ["outcome_unknown", "not_executed"])
            self.assertEqual(result["error"]["step"], 1)
            self.assertEqual(result["receipts"][0]["request_id"], wire.call_args.kwargs["request_id"])
            wire.assert_called_once()

    @patch("swcli.sdk.client.call_daemon")
    def test_bad_second_reply_preserves_first_success_and_stops(self, wire):
        first = []

        def send(operation, parameters, **context):
            request_id = context["request_id"]
            if wire.call_count == 1:
                first.append(saved(request_id, context["expected_update_stamp"]))
                return first[-1]
            if failure == "timeout":
                raise TimeoutError("lost response")
            if failure == "duration":
                return {**saved(request_id), "duration_ms": float("nan")}
            error = {"code": "WorkerTimeout", "message": "lost response"}
            if failure == "message":
                error["message"] = "\ud800"
            else:
                error["details"] = {"invalid": float("inf")}
            return envelope(success=False, request_id=request_id, error=error)

        wire.side_effect = send
        for failure in ("duration", "message", "details", "timeout"):
            wire.reset_mock()
            with self.subTest(failure=failure):
                code, result = self.run_plan([SAVE] * 3)
                self.assertEqual(wire.call_count, 2)
                self.assertEqual(code, 1)
                self.assertEqual([r["status"] for r in result["receipts"]],
                                 ["succeeded", "outcome_unknown", "not_executed"])
                self.assertEqual(result["receipts"][0]["response"], first[-1])
                self.assertEqual(result["error"]["step"], 2)
                self.assertEqual(result["error"]["type"],
                                 "TransportError" if failure == "timeout" else "ProtocolError")
                json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8")

    @patch("swcli.sdk.client.call_daemon")
    def test_duplicate_invalid_unicode_key_still_returns_utf8_error(self, wire):
        code, result = self.run_plan(b'[{"operation":"document.save","\\ud800":1,"\\ud800":2}]')
        self.assertEqual(code, 2)
        self.assertIn("duplicate JSON key", result["error"]["message"])
        result["error"]["message"].encode("utf-8")
        wire.assert_not_called()

    def test_bad_tls_configuration_does_not_fall_back_to_plaintext(self):
        with patch.dict(os.environ, {"SWCLI_TLS": "1"}), patch("socket.create_connection") as connect:
            code, result = self.run_plan([SAVE, SAVE])
        connect.assert_not_called()
        self.assertEqual(code, 1)
        self.assertEqual([r["status"] for r in result["receipts"]], ["failed", "not_executed"])
        self.assertIn("SWCLI_AUTH_TOKEN_FILE", result["error"]["message"])

    @patch("swcli.sdk.client.call_daemon")
    def test_native_refusal_preserves_partial_save_and_stops(self, wire):
        failure = {"ok": False, "action": "document.save", "api_saved": False,
                   "error": {"type": "SaveFailed", "message": "native failure"},
                   "save_errors": 1, "save_warnings": 2}
        wire.side_effect = lambda *args, **kw: envelope(failure, request_id=kw["request_id"])
        code, result = self.run_plan([SAVE, SAVE])
        self.assertEqual(code, 1)
        self.assertEqual(result["error"]["type"], "SaveFailed")
        self.assertEqual(result["receipts"][0]["response"]["result"], failure)
        self.assertEqual([r["status"] for r in result["receipts"]], ["outcome_unknown", "not_executed"])
        wire.assert_called_once()

    @patch("swcli.sdk.client.call_daemon")
    def test_missing_stamp_blocks_next_step(self, wire):
        wire.side_effect = lambda *args, **kw: saved(kw["request_id"], None)
        code, result = self.run_plan([SAVE] * 3)
        self.assertEqual(code, 1)
        self.assertEqual(result["error"]["step"], 2)
        self.assertIn("stamp", result["error"]["message"])
        self.assertEqual([r["status"] for r in result["receipts"]], ["succeeded", "not_executed", "not_executed"])
        wire.assert_called_once()

    @patch.dict(os.environ, {"SWCLI_PATH_TRANSLATE_CMD": "mapper", "SWCLI_SESSION_ID": "custom"})
    @patch("swcli.cli.subprocess.check_output", return_value="C:/model.SLDPRT\n")
    @patch("swcli.sdk.client.call_daemon", side_effect=TimeoutError("lost response"))
    def test_path_translation_and_text_receipts(self, wire, translate):
        plan = [{"operation": "document.save-as", "parameters": {"output": "/model.SLDPRT"}}, SAVE]
        code, output = self.run_plan(plan, as_json=False)
        self.assertEqual(code, 1)
        self.assertIn("1. document.save-as: outcome_unknown", output)
        self.assertIn("2. document.save: not_executed", output)
        self.assertIn("lost response", output)
        translate.assert_called_once_with(["mapper", "/model.SLDPRT"], text=True)
        wire.assert_called_once()
        self.assertEqual(wire.call_args.args[1]["output"], "C:/model.SLDPRT")
        self.assertEqual(wire.call_args.kwargs["session_id"], "custom")
