"""Static and runtime guards for the typed front polygon -> boss edge."""
from contextlib import ExitStack
from copy import deepcopy
import math
import os
import unittest
from unittest.mock import patch

from swcli.mcp import DaemonBridge
from swcli.sdk import Client, check_batch, parse_batch_plan
from test_batch_inspect_preflight import cli
from test_batch_model_references import model, response, SID
from test_batch_reference_wire import CONTEXT


def plan(vertices=None):
    steps = deepcopy(model.POLYGON_PLAN)
    if vertices is not None:
        steps[0]["parameters"]["vertices_mm"] = vertices
    return steps


def regular(n):
    return [dict(x=10*math.cos(math.tau*i/n), y=10*math.sin(math.tau*i/n)) for i in range(n)]


class PolygonBatchTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ, {}, clear=True))
        for target in ("socket.socket", "subprocess.Popen", "swcli.mcp.call_daemon", "swcli.cli.call_daemon"):
            guard = stack.enter_context(patch(target, side_effect=AssertionError(target)))
            self.addCleanup(guard.assert_not_called)
        manager = stack.enter_context(patch("swcli.mcp.DaemonManager")).return_value
        self.addCleanup(lambda: self.assertEqual(manager.mock_calls, []))
        self.bridge = DaemonBridge()
        self.client = Client(session_id="test")

    def test_offline_summary_and_runtime_binding(self):
        for vertices in (regular(3), regular(64), None, plan()[0]["parameters"]["vertices_mm"][::-1]):
            for count in (2, 3):
                raw = plan(vertices)[:count]
                original = deepcopy(raw)
                steps = parse_batch_plan(raw)
                with patch("swcli.sdk.client.call_daemon") as forbidden:
                    summary = check_batch(steps)
                    self.assertEqual(summary["step_count"], count)
                    self.assertFalse(summary["executed"])
                    self.assertTrue(summary["offline"])
                    self.assertFalse(summary["live_state_checked"])
                    self.assertEqual(summary["steps"][1], dict(operation="feature.extrude", step=2,
                        stamp_source="previous", bindings=[dict(parameter="sketch_id", step=1, field="sketch.sketch_id")]))
                    self.assertEqual(cli(raw), (0, summary))
                    self.assertEqual(self.bridge.call("batch_check", {"plan": raw})["result"], summary)
                    forbidden.assert_not_called()
                with patch("swcli.sdk.client.call_daemon", side_effect=lambda op, params, **ctx:
                           response(dict(operation=op, parameters=params, **ctx))) as call:
                    receipts = self.client.execute_batch(steps, **CONTEXT)
                    self.assertEqual([r.status for r in receipts], ["succeeded"]*count)
                    self.assertEqual(call.call_args_list[1].args[1], {"sketch_id": SID, "depth_mm": 10})
                    self.assertEqual([c.kwargs["expected_update_stamp"] for c in call.call_args_list], [10,11,13][:count])
                    self.assertTrue(all(c.kwargs["lease_id"] == CONTEXT["lease_id"] for c in call.call_args_list))
                self.assertEqual(raw, original)

    def refused(self, raw):
        steps = parse_batch_plan(raw)
        with patch("swcli.sdk.client.call_daemon") as forbidden:
            with self.assertRaises(ValueError):
                check_batch(steps)
            with self.assertRaises(ValueError):
                self.client.execute_batch(steps, **CONTEXT)
            self.assertEqual(cli(raw)[0], 2)
            report = self.bridge.call("batch_check", {"plan": raw})
            self.assertFalse(report["success"])
            self.assertFalse(report["outcome_unknown"])
            forbidden.assert_not_called()

    def test_invalid_shape_or_reference_is_rejected_before_any_write(self):
        for points in (regular(2), regular(65), [dict(x=0,y=0),dict(x=5,y=5),dict(x=0,y=5),dict(x=5,y=0)],
                       regular(3) + regular(3)[:1], [dict(x=i, y=0) for i in range(3)],
                       [dict(x=0,y=0),dict(x=1e-7,y=0),dict(x=0,y=2)],
                       [[0,0],[1,0],[0,1]], [dict(x={"$ref":{}},y=0),*regular(3)]):
            with self.subTest(points=points):
                self.refused(plan(points))
        for target in ("top", "right"):
            steps = plan()
            steps[0]["parameters"]["plane"] = target
            self.refused(steps)
        for bad in ({"step":2,"field":"sketch.sketch_id"}, {"step":1,"field":"feature.feature_id"}):
            steps = plan()
            steps[1]["parameters"]["sketch_id"]["$ref"] = bad
            self.refused(steps)
        self.refused([plan()[0], *model.FEATURE_PLAN[1:]])
        self.refused([plan()[0], dict(plan()[1], expected_update_stamp=50)])

    def test_inconsistent_or_foreign_polygon_never_authorizes_extrusion(self):
        def substitute(r):
            # A translated polygon preserves area and perimeter and is internally consistent.
            for points in (r["dimensions"]["vertices_mm"], r["geometry_verification"]["actual_vertices_mm"]):
                for v in points:
                    v["x"] += 1
            r["geometry_verification"]["centroid_mm"]["x"] += 1

        for change in (substitute, lambda r: r.update(plane="right"), lambda r: r.update(session_id="other"),
                       lambda r: r["document"].update(document_id="d-abc123"),
                       lambda r: r["document"].update(update_stamp=None),
                       lambda r: r["sketch"].update(sketch_id="f-abc123"),
                       lambda r: r["geometry_verification"].update(native_closed=False),
                       lambda r: r["geometry_verification"].update(segment_count=5)):
            def altered(op, params, **ctx):
                reply = response(dict(operation=op, parameters=params, **ctx))
                change(reply["result"])
                return reply
            with self.subTest(change=change), patch("swcli.sdk.client.call_daemon", side_effect=altered) as call:
                receipts = self.client.execute_batch(parse_batch_plan(plan()), **CONTEXT)
                self.assertEqual(call.call_count, 1)
                self.assertEqual([r.status for r in receipts[1:]], ["not_executed"]*2)
