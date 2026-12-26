"""Principal-axis routing and circle edit proof binding, without a running host."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
import unittest
from unittest.mock import patch

from swcli import cli
from swcli.circle_count import validate_reply
from swcli.mcp import DaemonBridge
from swcli.result_schemas import OperationResultInvalid
from swcli.sdk import Client
from test_circle_count_replies import edit
import test_circle_count_routes as change
import test_full_circle_routes as create
from test_full_circle_routes import CONTEXT, stale_reply


def cases():
    yield create.OP, create.REQUEST_ID, create.argv(20), dict(create.IDS, total_instances=20)
    params = dict(feature_id=change.FEATURE, expected_instances=20, total_instances=24)
    yield change.OP, change.REQUEST, change.argv(), params
    digest = "a" * 64
    yield change.OP, change.REQUEST, change.argv() + ["--reopen-sha256", digest], dict(params, reopen_sha256=digest)


def edit_on(axis):
    request, reply = edit()
    result = reply["result"]
    proof = result["verification"]
    for record in (request["parameters"], result, proof):
        record["principal_axis"] = axis
    for field in ("axis", "seed", "hole_centers"):
        proof[field + "_uv_mm"] = proof.pop(field + "_xy_mm")
    return request, reply


class CircleAxisRoutes(unittest.TestCase):
    def assert_submission(self, wire, op, params, context):
        wire.assert_called_once()
        self.assertEqual(wire.call_args.args, (op, params))
        for key, value in context.items():
            self.assertEqual(wire.call_args.kwargs[key], value)

    def test_axis_or_omission_survives_all_routes(self):
        for op, request_id, args, base in cases():
            context = dict(CONTEXT, request_id=request_id)
            method = getattr(Client().feature, op.split(".")[1].replace("-", "_"))
            for axis in (None, "x", "y"):
                params = dict(base) if axis is None else dict(base, principal_axis=axis)
                flags = [] if axis is None else ["--principal-axis", axis]
                with self.subTest(op=op, params=params):
                    with patch("swcli.cli.call_daemon", side_effect=stale_reply) as wire:
                        output = io.StringIO()
                        with redirect_stdout(output):
                            self.assertEqual(cli.main(args + flags), 1)
                        self.assertEqual(json.loads(output.getvalue())["error"]["type"], "DocumentUpdateConflict")
                        self.assert_submission(wire, op, params, context)
                    with patch("swcli.sdk.client.call_daemon", side_effect=stale_reply) as wire:
                        reply = method(**params, **context)
                        self.assertEqual(reply.raw["error"]["code"], "DocumentUpdateConflict")
                        self.assert_submission(wire, op, params, context)
                    with patch("swcli.mcp.call_daemon", side_effect=stale_reply) as wire:
                        reply = DaemonBridge().call("execute", dict(operation=op, parameters=params, **context))
                        self.assertEqual(reply["error"]["code"], "DocumentUpdateConflict")
                        self.assert_submission(wire, op, params, context)

    def test_invalid_explicit_axes(self):
        for op, request_id, args, base in cases():
            method = getattr(Client().feature, op.split(".")[1].replace("-", "_"))
            for axis in ("z", "X", " y", "", "null", None, True, 0, ["x"]):
                with self.subTest(op=op, base=base, axis=axis):
                    params = dict(base, principal_axis=axis)
                    if isinstance(axis, str):
                        with patch("swcli.cli.call_daemon") as wire, redirect_stderr(io.StringIO()):
                            with self.assertRaises(SystemExit) as exc:
                                cli.main(args + ["--principal-axis", axis])
                            self.assertEqual(exc.exception.code, 2)
                            wire.assert_not_called()
                    with patch("swcli.sdk.client.call_daemon") as wire:
                        with self.assertRaises(ValueError):
                            method(**params, **CONTEXT)
                        wire.assert_not_called()
                    with patch("swcli.mcp.call_daemon", side_effect=stale_reply):
                        reply = DaemonBridge().call("execute", dict(operation=op, parameters=params,
                                                                    request_id=request_id, **CONTEXT))
                        self.assertEqual(reply["error"]["code"], "ValueError")


class CircleAxisEditReplies(unittest.TestCase):
    def test_edit_axis_must_match_request_including_omission_and_refusal(self):
        for axis in ("x", "y"):
            request, reply = edit_on(axis)
            validate_reply(change.OP, reply, request)
            for success in (True, False):
                if not success:
                    error = dict(message="verification")
                    reply.update(success=False, error=dict(error, code="Failed"))
                    reply["result"].update(ok=False, error=dict(error, type="Failed"))
                    validate_reply(change.OP, reply, request)
                for requested in (None, "x" if axis == "y" else "y"):
                    params = dict(request["parameters"])
                    if requested is None:
                        del params["principal_axis"]
                    else:
                        params["principal_axis"] = requested
                    with self.subTest(axis=axis, success=success, requested=requested):
                        with self.assertRaisesRegex(ValueError, "principal_axis"):
                            validate_reply(change.OP, reply, dict(request, parameters=params))
            request, reply = edit()
            request["parameters"]["principal_axis"] = axis
            with self.assertRaisesRegex(ValueError, "principal_axis"):
                validate_reply(change.OP, reply, request)

    def test_edit_rejects_inconsistent_axis_or_coordinates(self):
        for defect in ("wrong-axis", "missing-axis", "missing-echo", "xy", "mixed", "bad-center"):
            request, reply = edit_on("x")
            result = reply["result"]
            proof = result["verification"]
            if defect == "wrong-axis":
                proof["principal_axis"] = "y"
            elif defect == "missing-axis":
                del proof["principal_axis"]
            elif defect == "missing-echo":
                del result["principal_axis"]
            elif defect == "xy":
                for field in ("axis", "seed", "hole_centers"):
                    proof[field + "_xy_mm"] = proof.pop(field + "_uv_mm")
            elif defect == "mixed":
                proof["axis_xy_mm"] = proof["axis_uv_mm"]
            else:
                proof["hole_centers_uv_mm"][0][0] += 1
            with self.subTest(defect=defect), self.assertRaises(OperationResultInvalid):
                validate_reply(change.OP, reply, request)
