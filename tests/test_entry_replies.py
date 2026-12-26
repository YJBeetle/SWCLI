"""Exercise entry points without network traffic or a running CAD instance."""
import contextlib
import io
import json
import unittest
from unittest.mock import patch

from swcli import cli
from swcli.mcp import DaemonBridge


def reply(**fields):
    return dict(api_version="swcli/v1", request_id="r", duration_ms=0, **fields)


class EntryReplyTests(unittest.TestCase):
    def invoke(self, envelope, *, wire=False):
        output = io.StringIO()
        with contextlib.ExitStack() as stack:
            if wire:
                transport = stack.enter_context(patch("swcli.daemon.client.call_daemon", return_value=envelope))
            else:
                stack.enter_context(patch("swcli.cli.call_daemon", return_value=envelope))
                stack.enter_context(patch("swcli.mcp.call_daemon", return_value=envelope))
            with contextlib.redirect_stdout(output):
                code = cli.main(["--request-id", "r", "document", "close", "--json"])
            result = json.loads(output.getvalue())
            mcp = DaemonBridge(session_id="s").call("execute", dict(
                operation="document.close", request_id="r", parameters={}))
            if wire:
                self.assertEqual(transport.call_count, 2)
            self.assertEqual(code, 0 if result["ok"] else 1)
            self.assertEqual(result["ok"], mcp["success"])
            return result, mcp

    def test_successful_control_results_do_not_require_a_modeling_status(self):
        for op, data in (("daemon.health", {"worker_alive": True}),
                         ("workspace.stat", {"size": 48})):
            raw = reply(success=True, result=data, replayed=True)
            self.assertEqual(cli._typed_payload(op, raw),
                             dict(data, request_id="r", replayed=True))
            for damaged in (dict(raw, success=False), dict(raw, result=dict(data, ok="yes"))):
                self.assertFalse(cli._typed_payload(op, damaged)["ok"])
            self.assertFalse(cli._typed_payload("document.save", raw)["ok"])

    def test_conflicting_receipts_do_not_signal_success(self):
        wrong = reply(success=True, result=dict(ok=True, action="document.save"))
        failed = reply(success=False, error=dict(code="RestoreFailed", message="failed"),
                       result=dict(ok=True, action="document.close", closed=True))
        for test in (wrong, failed):
            for wire in (False, True):
                with self.subTest(wire=wire, response=test):
                    result, mcp = self.invoke(test, wire=wire)
                    self.assertFalse(result["ok"])
                    self.assertEqual(result["action"], "document.close")
                    self.assertEqual(result["error"]["type"], "ProtocolError")
                    self.assertEqual(mcp["error"]["code"], "ProtocolError")
                    for value in (result, mcp):
                        self.assertTrue(value["outcome_unknown"])
                        if test is failed:
                            self.assertEqual(value["unverified_result"], test["result"])
                            self.assertEqual(value["daemon_error"], test["error"])

    def test_success_requires_complete_result(self):
        data = dict(ok=True, action="document.close", closed=True, discard=False, session_id="s",
                    document=dict(document_id="d-ab12cd", active=False, title="Plate", path="",
                                  type=1, modified=False, update_stamp=1))
        result, _ = self.invoke(reply(success=True, result=data), wire=True)
        self.assertTrue(result["ok"])
        for field in ("document", "action", "ok"):
            result, mcp = self.invoke(reply(success=True, result={k: v for k, v in data.items() if k != field}),
                                      wire=True)
            self.assertFalse(result["ok"])
            self.assertTrue(mcp["outcome_unknown"])

    def test_ordinary_and_native_refusal(self):
        error = dict(code="ModifiedDocument", message="dirty")
        native = dict(action="document.close", ok=False, error=dict(type=error["code"], message="dirty"))
        for sample in (reply(success=False, error=error), reply(success=False, error=error, result=native),
                       reply(success=False, error=error, result=dict(ok=False)),
                       reply(success=False, error=error, result=dict(ok=False, error=native["error"])),
                       reply(success=True, result=native)):
            result, mcp = self.invoke(sample, wire=True)
            self.assertFalse(result["ok"])
            self.assertEqual(result["error"], native["error"])
            self.assertEqual(mcp["error"], error)
            self.assertNotIn("outcome_unknown", result)

    def test_restore_failure_keeps_native_commit_and_first_error(self):
        import test_move_face_130 as move
        import test_restore_write_receipts as restore
        op = move.c.EDIT
        native = move.success(op)
        native.pop("references")
        native.update(ok=False, error=dict(type="ReadbackError", message="first failure"),
                      cleanup_errors=[dict(stage="release", error="not released")])
        failed = restore.RestoreReceipts().check(move.params(op), move.CTX, native)
        output = io.StringIO()
        with patch("swcli.daemon.client.call_daemon", return_value=failed):
            with contextlib.redirect_stdout(output):
                code = cli.main(["--request-id", "restore", "--session", "move-test", "feature",
                                 op.split(".")[1], "--move-type", "offset", "--amount", "2",
                                 "--expected-amount", "1", "--references", json.dumps(move.REFS),
                                 "--document", move.CTX["document_id"], "--if-update-stamp", "11",
                                 "--lease", move.CTX["lease_id"], "--json"])
            mcp = DaemonBridge(session_id="move-test").call("execute", dict(
                operation=op, request_id="restore", parameters=move.params(op), **move.CTX))
        self.assertEqual(code, 1)
        self.assertEqual(mcp["error"]["code"], "NativeCommandRestoreFailed")
        for value in (json.loads(output.getvalue()), mcp["result"]):
            self.assertTrue(value["mutation"]["committed"])
            self.assertEqual(value["error"]["type"], "ReadbackError")
            self.assertEqual(value["error"]["worker_error"]["type"], "NativeCommandRestoreFailed")
            self.assertEqual(value["cleanup_errors"], native["cleanup_errors"])
