"""Full-circle public request paths with real daemon validation and no CAD or sockets."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
import unittest
from unittest.mock import patch

from swcli import cli
from swcli.daemon.server import validate_request
from swcli.mcp import DaemonBridge
from swcli.sdk import Client

OP = "feature.full-circle-pattern"
IDS = dict(feature_id="f-ab12cd", entity_id="e-ab12cd")
CONTEXT = dict(document_id="d-ab12cd", expected_update_stamp=12, lease_id="l-ab12cd34ef56")
REQUEST_ID = "full-circle-test"


def argv(count):
    return ["--request-id", REQUEST_ID, "feature", "full-circle-pattern",
            IDS["feature_id"], IDS["entity_id"], "--total-instances", str(count),
            "--document", CONTEXT["document_id"], "--if-update-stamp", "12",
            "--lease", CONTEXT["lease_id"], "--json"]


def stale_reply(operation, parameters, *, request_id, **options):
    """Only valid requests can reach the simulated stale-document refusal."""
    validate_request(dict(api_version="swcli/v1", request_id=request_id, operation=operation,
                          parameters=parameters, **{k: options[k] for k in CONTEXT if k in options}))
    return dict(api_version="swcli/v1", request_id=request_id, success=False, duration_ms=1,
                error=dict(code="DocumentUpdateConflict", message="stale update stamp"))


class FullCircleRoutesTests(unittest.TestCase):
    def assert_single_submission(self, wire, params):
        wire.assert_called_once()
        self.assertEqual(wire.call_args.args, (OP, params))
        for key, value in dict(CONTEXT, request_id=REQUEST_ID).items():
            self.assertEqual(wire.call_args.kwargs[key], value)

    def test_counts_and_write_context_survive_all_routes_without_pitch_or_retry(self):
        for count in (2, 7, 20, 30, 60):
            params = dict(IDS, total_instances=count)
            with self.subTest(route="cli", count=count), patch("swcli.cli.call_daemon", side_effect=stale_reply) as wire:
                output = io.StringIO()
                with redirect_stdout(output):
                    self.assertEqual(cli.main(argv(count)), 1)
                result = json.loads(output.getvalue())
                self.assertEqual(result["error"]["type"], "DocumentUpdateConflict")
                self.assertEqual(result["request_id"], REQUEST_ID)
                self.assert_single_submission(wire, params)
            with self.subTest(route="sdk", count=count), patch("swcli.sdk.client.call_daemon", side_effect=stale_reply) as wire:
                reply = Client().feature.full_circle_pattern(**params, **CONTEXT, request_id=REQUEST_ID)
                self.assertFalse(reply.ok)
                self.assertEqual(reply.raw["error"]["code"], "DocumentUpdateConflict")
                self.assert_single_submission(wire, params)
            with self.subTest(route="mcp", count=count), patch("swcli.mcp.call_daemon", side_effect=stale_reply) as wire:
                reply = DaemonBridge().call("execute", dict(operation=OP, parameters=params,
                                                            request_id=REQUEST_ID, **CONTEXT))
                self.assertFalse(reply["success"])
                self.assertEqual(reply["error"]["code"], "DocumentUpdateConflict")
                self.assert_single_submission(wire, params)

    def test_sdk_and_mcp_reject_invalid_inputs(self):
        params = dict(IDS, total_instances=20)
        invalid = [(dict(params, total_instances=n), CONTEXT) for n in (1, 61, True, 20.0, 2.5, "20")]
        invalid.extend((dict(params, **change), CONTEXT) for change in (
            dict(pitch_deg=18), dict(feature_id=IDS["entity_id"]), dict(entity_id=IDS["feature_id"])))
        invalid.extend(({k: v for k, v in params.items() if k != key}, CONTEXT) for key in params)
        invalid.extend((params, {k: v for k, v in CONTEXT.items() if k != key}) for key in CONTEXT)
        invalid.extend((params, dict(CONTEXT, **change)) for change in (
            dict(document_id="active"), dict(expected_update_stamp=-1)))
        for values, context in invalid:
            with self.subTest(values=values, context=context):
                with patch("swcli.sdk.client.call_daemon") as wire:
                    error = TypeError if values.keys() != params.keys() or context.keys() != CONTEXT.keys() else ValueError
                    with self.assertRaises(error):
                        Client().feature.full_circle_pattern(**values, **context)
                    wire.assert_not_called()
                with patch("swcli.mcp.call_daemon", side_effect=stale_reply):
                    reply = DaemonBridge().call("execute", dict(operation=OP, parameters=values, **context))
                    self.assertFalse(reply["success"])
                    self.assertEqual(reply["error"]["code"], "ValueError")

    def test_cli_rejects_invalid_count_pitch_and_missing_context(self):
        invalid = [argv(n) for n in (1, 61, "20.0")]
        invalid.append(argv(20) + ["--pitch-deg", "18"])
        swapped = argv(20)
        swapped[4:6] = [IDS["entity_id"], IDS["feature_id"]]
        invalid.append(swapped)
        for flag in ("--total-instances", "--document", "--if-update-stamp", "--lease"):
            args = argv(20)
            index = args.index(flag)
            invalid.append(args[:index] + args[index + 2:])
        for args in invalid:
            with self.subTest(args=args), patch("swcli.cli.call_daemon", side_effect=stale_reply) as wire:
                output = io.StringIO()
                with redirect_stdout(output), redirect_stderr(io.StringIO()):
                    try:
                        status = cli.main(args)
                    except SystemExit as exc:
                        self.assertEqual(exc.code, 2)
                        wire.assert_not_called()
                    else:
                        self.assertEqual(status, 1)
                        self.assertEqual(json.loads(output.getvalue())["error"]["type"], "ValueError")
