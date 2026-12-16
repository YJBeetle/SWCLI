"""Desktop PID selection, local recovery hints and MCP presentation."""
import importlib.util
import json
import sys
import unittest
from unittest.mock import patch

from swcli.mcp import DaemonBridge
from swcli.recovery import advice


class StabilityTests(unittest.TestCase):
    def test_unknown_wins_over_conflict(self):
        error = {"error": {"type": "DocumentUpdateConflict"}}
        self.assertIn("lease", advice(error))
        for extra in ({"mutation": {"may_have_changed": True}}, {"cleanup_errors": ["failed"]},
                      {"outcome_unknown": True}, {"ticket_consumed": True}):
            self.assertIn("Do not retry", advice({"result": {**error, **extra}}))

    def test_connection_failure_and_unknown_are_distinct(self):
        bridge = DaemonBridge()
        for phase in ("connect", "receive"):
            exc = OSError("lost")
            exc._swcli_transport_phase = phase
            with patch("swcli.mcp.call_daemon", side_effect=exc) as call:
                reply = bridge.call("execute", {"operation": "document.list", "parameters": {}})
            call.assert_called_once()
            self.assertEqual(reply["outcome_unknown"], phase != "connect")
            self.assertEqual("recovery" in reply, phase == "connect")

    @unittest.skipUnless(sys.version_info >= (3, 10) and importlib.util.find_spec("mcp"), "optional MCP")
    def test_compact_only_summarizes_success(self):
        from swcli.mcp_artifacts import tool_result
        payload = {"success": True, "request_id": "req", "result": {
            "ok": True, "action": "document.inspect", "items": list(range(500))}}
        compact = tool_result(payload, compact=True)
        self.assertEqual(compact.structuredContent, payload)
        self.assertLess(len(compact.content[0].text), 150)
        self.assertEqual(json.loads(tool_result(payload).content[0].text), payload)
        payload.update(success=False, outcome_unknown=True)
        full = tool_result(payload)
        self.assertEqual(json.loads(full.content[0].text), full.structuredContent)
        refused = tool_result(payload, compact=True)
        self.assertTrue(refused.isError)
        self.assertEqual(refused.structuredContent, payload)
        self.assertIn("Do not retry", refused.content[0].text)
