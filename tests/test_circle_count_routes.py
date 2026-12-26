"""Offline circle-count edits through all public routes and daemon request validation."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
import unittest
from unittest.mock import patch

from swcli import cli
from swcli.mcp import DaemonBridge
from swcli.sdk import Client
from test_full_circle_routes import CONTEXT, stale_reply

OP = "feature.set-circle-count"
FEATURE = "f-ab12cd"
REQUEST = "circle-count-request"


def argv(expected=20, target=24):
    return ["--request-id", REQUEST, "feature", "set-circle-count", FEATURE,
            "--expected-instances", str(expected), "--total-instances", str(target),
            "--document", CONTEXT["document_id"], "--if-update-stamp", str(CONTEXT["expected_update_stamp"]),
            "--lease", CONTEXT["lease_id"], "--json"]


class CircleCountRoutesTests(unittest.TestCase):
    def assert_submission(self, wire, params):
        wire.assert_called_once()
        self.assertEqual(wire.call_args.args, (OP, params))
        for key in ("expected_instances", "total_instances"):
            self.assertIs(type(wire.call_args.args[1][key]), int)
        for key, value in dict(CONTEXT, request_id=REQUEST).items():
            self.assertEqual(wire.call_args.kwargs[key], value)

    def test_preserve_expected_and_target_counts_and_never_retry_stale_writes(self):
        for expected, target in ((20, 24), (30, 7), (2, 60), (60, 2)):
            params = dict(feature_id=FEATURE, expected_instances=expected, total_instances=target)
            with self.subTest(route="cli", params=params), patch("swcli.cli.call_daemon", side_effect=stale_reply) as wire:
                output = io.StringIO()
                with redirect_stdout(output):
                    self.assertEqual(cli.main(argv(expected, target)), 1)
                result = json.loads(output.getvalue())
                self.assertEqual(result["error"]["type"], "DocumentUpdateConflict")
                self.assertEqual(result["request_id"], REQUEST)
                self.assert_submission(wire, params)
            with self.subTest(route="sdk", params=params), patch("swcli.sdk.client.call_daemon", side_effect=stale_reply) as wire:
                reply = Client().feature.set_circle_count(**params, **CONTEXT, request_id=REQUEST)
                self.assertFalse(reply.ok)
                self.assertEqual(reply.raw["error"]["code"], "DocumentUpdateConflict")
                self.assert_submission(wire, params)
            with self.subTest(route="mcp", params=params), patch("swcli.mcp.call_daemon", side_effect=stale_reply) as wire:
                reply = DaemonBridge().call("execute", dict(operation=OP, parameters=params,
                                                            request_id=REQUEST, **CONTEXT))
                self.assertFalse(reply["success"])
                self.assertEqual(reply["error"]["code"], "DocumentUpdateConflict")
                self.assert_submission(wire, params)

    def test_saved_part_hash_on_all_routes(self):
        digest = "a"*64
        params = dict(feature_id=FEATURE, expected_instances=20, total_instances=24, reopen_sha256=digest)
        with patch("swcli.cli.call_daemon", side_effect=stale_reply) as wire, redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(argv()+["--reopen-sha256", digest]), 1)
            self.assert_submission(wire, params)
        with patch("swcli.sdk.client.call_daemon", side_effect=stale_reply) as wire:
            Client().feature.set_circle_count(**params, **CONTEXT, request_id=REQUEST)
            self.assert_submission(wire, params)
        with patch("swcli.mcp.call_daemon", side_effect=stale_reply) as wire:
            DaemonBridge().call("execute", dict(operation=OP, parameters=params, request_id=REQUEST, **CONTEXT))
            self.assert_submission(wire, params)
        for bad in ("a"*63, "A"*64, digest+"\n", None):
            with self.assertRaises(ValueError):
                Client().feature.set_circle_count(**dict(params, reopen_sha256=bad), **CONTEXT)

    def test_sdk_and_mcp_refuse_bad_counts_wrong_feature_and_incomplete_context(self):
        params = dict(feature_id=FEATURE, expected_instances=20, total_instances=24)
        invalid = [(dict(params, **{key: value}), CONTEXT)
                   for key in ("expected_instances", "total_instances")
                   for value in (1, 61, True, 7.0, 2.5, "7")]
        invalid.extend((dict(params, **change), CONTEXT) for change in (
            dict(total_instances=20), dict(feature_id="e-ab12cd"), dict(pitch_deg=15), dict(entity_id="e-ab12cd")))
        invalid.extend(({k: v for k, v in params.items() if k != key}, CONTEXT) for key in params)
        invalid.extend((params, {k: v for k, v in CONTEXT.items() if k != key}) for key in CONTEXT)
        invalid.extend((params, dict(CONTEXT, **change)) for change in (
            dict(document_id="active"), dict(expected_update_stamp=-1)))
        for values, context in invalid:
            with self.subTest(route="sdk", values=values, context=context), patch("swcli.sdk.client.call_daemon") as wire:
                missing_or_extra = values.keys() != params.keys() or context.keys() != CONTEXT.keys()
                with self.assertRaises(TypeError if missing_or_extra else ValueError):
                    Client().feature.set_circle_count(**values, **context)
                wire.assert_not_called()
            with self.subTest(route="mcp", values=values, context=context), patch("swcli.mcp.call_daemon", side_effect=stale_reply):
                reply = DaemonBridge().call("execute", dict(operation=OP, parameters=values, **context))
                self.assertFalse(reply["success"])
                self.assertEqual(reply["error"]["code"], "ValueError")

    def test_cli_rejects_invalid_or_missing_arguments(self):
        invalid = [argv(20, 20), argv() + ["--pitch-deg", "15"]]
        args = argv()
        index = args.index(FEATURE)
        invalid.extend((args[:index] + args[index + 1:], args[:index] + ["e-ab12cd"] + args[index + 1:]))
        for count in (1, 61, "7.0"):
            invalid.extend((argv(expected=count), argv(target=count)))
        for flag in ("--expected-instances", "--total-instances", "--document", "--if-update-stamp", "--lease"):
            args = argv()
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
