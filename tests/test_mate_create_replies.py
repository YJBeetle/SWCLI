"""Replay a valid host result against a different request with identical envelope IDs."""
from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
import unittest
from unittest.mock import patch

from swcli import cli, mcp
from swcli.assembly_mate_contracts import ANGLE_SOLVE_TOLERANCE_DEG, CREATE, DISTANCE_SOLVE_TOLERANCE_MM
from swcli.sdk import Client, ProtocolError
import test_assembly_angle_mate as angle
import test_assembly_distance_mate as distance


class MateCreateReplies(unittest.TestCase):
    def original(self, fixture):
        case = fixture()
        case.setUp()
        self.addCleanup(case.doCleanups)
        result = case.fx.call(CREATE, case.values)
        self.assertTrue(result["ok"], result)
        self.context = {k: v for k, v in case.fx.context.items() if k != "session_id"}
        self.context["request_id"] = "create-replay"
        self.reply = dict(api_version="swcli/v1", request_id="create-replay", success=True,
                          duration_ms=1, result=result)
        self.params = case.values

    def check_transports(self, params, reply, *, accepted):
        ctx = self.context
        with self.subTest(client="SDK"), patch("swcli.sdk.client.call_daemon", return_value=reply) as wire:
            client = Client(session_id="mates")
            if accepted:
                self.assertEqual(client.execute(CREATE, params, **ctx).require_result(), reply["result"])
            else:
                with self.assertRaises(ProtocolError):
                    client.execute(CREATE, params, **ctx).require_result()
            wire.assert_called_once()
        with self.subTest(client="MCP"), patch.object(mcp, "call_daemon", return_value=reply) as wire:
            response = mcp.DaemonBridge(session_id="mates").call("execute", dict(operation=CREATE, parameters=params, **ctx))
            self.assertIs(response["success"], accepted, response)
            if not accepted:
                self.assertTrue(response["outcome_unknown"])
            wire.assert_called_once()
        tokens = ["--session", "mates", "--request-id", ctx["request_id"], "assembly", "mates", "create", params["kind"],
                  "--document", ctx["document_id"], "--if-update-stamp", str(ctx["expected_update_stamp"]),
                  "--lease", ctx["lease_id"], "--json"]
        for field, value in params.items():
            if field != "kind":
                tokens.extend(["--"+field.replace("_", "-"), str(value)])
        with self.subTest(client="CLI"), patch.object(cli, "call_daemon", return_value=reply) as wire:
            output = io.StringIO()
            with redirect_stdout(output):
                status = cli.main(tokens)
            self.assertEqual(status, 0 if accepted else 1)
            payload = json.loads(output.getvalue())
            self.assertIs(payload["ok"], accepted)
            if not accepted:
                self.assertEqual(payload["error"]["type"], "ProtocolError")
                self.assertTrue(payload["outcome_unknown"])
            wire.assert_called_once()
            self.assertEqual(wire.call_args.args, (CREATE, params))

    def test_distance_binding(self):
        self.original(distance.DistanceMateTests)
        self.check_transports(self.params, self.reply, accepted=True)
        self.check_transports(dict(self.params, distance_mm=13), self.reply, accepted=False)

    def test_distance_endpoint_binding(self):
        self.original(distance.DistanceMateTests)
        for field in ("fixed_face_index", "floating_face_index"):
            with self.subTest(field=field):
                self.check_transports({**self.params, field: 1}, self.reply, accepted=False)

    def test_angle_and_reference_binding(self):
        self.original(angle.AngleMateTests)
        self.check_transports(self.params, self.reply, accepted=True)
        for change in (dict(angle_deg=55), dict(reference_face_index=2)):
            with self.subTest(change=change):
                self.check_transports(dict(self.params, **change), self.reply, accepted=False)

    def check_roundoff(self, key, tolerance):
        result = self.reply["result"]["mate"]
        for delta, solved_delta, accepted in ((.4, .9, True), (.75, 1.5, False), (1.5, .75, False)):
            with self.subTest(delta=delta, solved_delta=solved_delta):
                reply = deepcopy(self.reply)
                changed = reply["result"]["mate"]
                changed[key] = result[key] + delta*tolerance
                changed["solved_"+key] = result[key] + solved_delta*tolerance
                self.check_transports(self.params, reply, accepted=accepted)

    def test_distance_absolute_tolerance(self):
        self.original(distance.DistanceMateTests)
        self.check_roundoff("distance_mm", DISTANCE_SOLVE_TOLERANCE_MM)

    def test_angle_absolute_tolerance(self):
        self.original(angle.AngleMateTests)
        self.check_roundoff("angle_deg", ANGLE_SOLVE_TOLERANCE_DEG)
