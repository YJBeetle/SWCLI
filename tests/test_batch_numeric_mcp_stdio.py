"""Actual optional MCP stdio round-trip for the bounded offline plan policy."""

from copy import deepcopy
from datetime import timedelta
import importlib.util
import json
import os
from pathlib import Path
import socketserver
import sys
import threading
import unittest

from test_batch_numeric_preflight import capsule, model, polygon

HAS_MCP = sys.version_info >= (3, 10) and importlib.util.find_spec("mcp") is not None


@unittest.skipUnless(HAS_MCP, "optional MCP SDK requires Python 3.10+ and swcli[mcp]")
class NumericStdioTests(unittest.IsolatedAsyncioTestCase):
    async def test_numeric_refusals_over_stdio_send_no_daemon_requests(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        received = []

        class Observer(socketserver.StreamRequestHandler):
            def handle(self):
                received.append(self.rfile.readline())
                self.wfile.write(b'{}\n')

        daemon = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Observer)
        daemon.daemon_threads = True
        threading.Thread(target=daemon.serve_forever, daemon=True).start()
        self.addCleanup(daemon.server_close)
        self.addCleanup(daemon.shutdown)
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
        for key in ("SWCLI_SESSION_ID", "SWCLI_CLIENT_WORKSPACE", "SWCLI_DAEMON_UTILS",
                    "SWCLI_DAEMON_UTILS_ACTIVE", "SWCLI_PATH_TRANSLATE_CMD"):
            env.pop(key, None)
        params = StdioServerParameters(command=sys.executable, args=["-B", "-m", "swcli", "--endpoint",
            f"127.0.0.1:{daemon.server_address[1]}", "mcp", "serve"], env=env)
        async with stdio_client(params) as streams:
            async with ClientSession(*streams, read_timeout_seconds=timedelta(seconds=30)) as session:
                await session.initialize()
                positive = model()
                checked = await session.call_tool("batch_check", {"plan": positive})
                self.assertFalse(checked.isError, checked.content)
                self.assertTrue(checked.structuredContent["result"]["offline"])
                self.assertFalse(checked.structuredContent["result"]["executed"])
                mixed = capsule()
                mixed[0]["parameters"].update(profile="mixed", holes=[
                    {"center_mm": {"x": -5, "y": 1}, "radius_mm": 1},
                    {"center_mm": {"x": 4, "y": -1}, "radius_mm": 2}])
                reply = await session.call_tool("batch_check", {"plan": mixed})
                self.assertFalse(reply.isError, reply.content)
                self.assertEqual(reply.structuredContent["result"]["steps"][1]["bindings"],
                                 [{"step": 1, "parameter": "sketch_id", "field": "sketch.sketch_id"}])
                mixed[0]["parameters"]["holes"][0]["center_mm"]["x"] = 4
                outside = deepcopy(positive)
                outside[0]["parameters"]["width_mm"] = 1000001
                for plan in (mixed, outside, model(depth=2e-6), model(depth=True), capsule(x=999989),
                             polygon(((5e-324, 0), (10, 0), (10, 10), (0, 10)))):
                    reply = await session.call_tool("batch_check", {"plan": plan})
                    self.assertTrue(reply.isError, reply.content)
                    payload = reply.structuredContent
                    self.assertFalse(payload["success"])
                    self.assertFalse(payload["outcome_unknown"])
                    self.assertEqual(json.loads(reply.content[0].text), payload)
                    self.assertNotIn("result", payload)
                await session.send_ping()
        self.assertEqual(received, [])
