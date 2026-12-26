"""Snapshot body-info acknowledgements are ordered and cannot alias booleans."""
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest.mock import patch

import test_solid_peer_api as fixtures
from swcli import cli
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result

OP = "assembly.scan-solids"
KEY = "instance_body_info"


class InstanceBodyInfoTests(unittest.TestCase):
    def setUp(self):
        self.api = fixtures.SolidPeerApiTests()
        self.addCleanup(self.api.doCleanups)
        self.api.setUp()
        for values in (self.api.params, self.api.report):
            values.update(selected_pair_only=True, snapshot_pose=True, instance_body_info=[0, 1])

    def test_ordered_flags_round_trip_through_all_clients(self):
        result = self.api.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.api.fixture.host.call_args.kwargs[KEY], [0, 1])
        self.assertEqual(result[KEY], [0, 1])
        reply = self.api.answer(result)
        with patch("swcli.cli.call_daemon", return_value=reply) as command, redirect_stdout(StringIO()) as out:
            self.assertEqual(cli.main(self.api.argv(self.api.params)), 0)
            self.assertEqual(json.loads(out.getvalue())[KEY], [0, 1])
        with patch("swcli.sdk.client.call_daemon", return_value=reply) as sdk:
            self.assertEqual(self.api.sdk(self.api.params).require_result()[KEY], [0, 1])
        with patch("swcli.mcp.call_daemon", return_value=reply) as mcp:
            self.assertEqual(self.api.execute(self.api.params), reply)
        for transport in (command, sdk, mcp):
            self.assertEqual(transport.call_args.args, (OP, self.api.params))
            self.assertTrue(all(type(v) is int for v in transport.call_args.args[1][KEY]))

    def test_normal_pair_with_explicit_configurations_and_local_axes(self):
        for values in (self.api.params, self.api.report):
            values.update(instance_configurations=["Default", "Other"], instance_body_info=[1, 1])
        scanner = self.api.fixture.gears()
        result = self.api.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        self.assertEqual(scanner.call_args.kwargs[KEY], [1, 1])
        self.assertEqual(result[KEY], [1, 1])
        self.api.assert_public_success(result)

    def test_requires_two_strict_integer_flags_and_selected_snapshot(self):
        invalid = [dict(self.api.params, **{KEY: v}) for v in (
            None, "0,1", [], [0], [0, 1, 0], [-1, 1], [0, 2], [0, "1"], [0, None],
            [False, 1], [0, True], [0.0, 1], [0, 1.0])]
        for flag in ("selected_pair_only", "snapshot_pose"):
            invalid.append({k: v for k, v in self.api.params.items() if k != flag})
        for params in invalid:
            with self.subTest(flags=params[KEY], keys=list(params)):
                with self.assertRaises(ValueError):
                    validate_operation_request(OP, params, **self.api.context)
                with patch("swcli.sdk.client.call_daemon") as sdk, self.assertRaises(ValueError):
                    self.api.sdk(params)
                sdk.assert_not_called()

    def test_cli_rejects_invalid_json_or_missing_scope_before_submission(self):
        for raw in ("[", "[true,1]", "[0,1.0]", "[1]", "[0,1]"):
            args = self.api.argv(self.api.params)
            args[args.index("--instance-body-info") + 1] = raw
            if raw == "[0,1]":
                args.remove("--snapshot-pose")
            with self.subTest(raw=raw), patch("swcli.cli.call_daemon") as command:
                with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                    cli.main(args)
                command.assert_not_called()

    def test_result_rejects_bad_types_shape_and_incomplete_scope(self):
        result = self.api.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        for value in ([False, 1], [0, True], [0, 1.0], [0], [2, 1], None):
            with self.subTest(value=value), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(result, **{KEY: value}))
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, {k: v for k, v in result.items() if k != "snapshot_pose"})

    def test_clients_reject_swapped_missing_or_unsolicited_echo(self):
        result = self.api.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        swapped = dict(result, instance_body_info=[1, 0])
        validate_operation_result(OP, swapped)
        self.api.assert_rejected_by_clients(self.api.params, swapped)
        self.api.assert_rejected_by_clients(self.api.params, {k: v for k, v in result.items() if k != KEY})
        self.api.assert_rejected_by_clients({k: v for k, v in self.api.params.items() if k != KEY}, result)

    def test_host_cannot_drop_invent_or_substitute_flags(self):
        for value in ([1, 0], [False, 1], [0, 1.0]):
            with self.subTest(value=value):
                self.api.report[KEY] = value
                self.assertFalse(self.api.fixture.run_scan()["ok"])
        del self.api.report[KEY]
        self.assertFalse(self.api.fixture.run_scan()["ok"])
        del self.api.params[KEY]
        self.api.report[KEY] = [0, 1]
        self.assertFalse(self.api.fixture.run_scan()["ok"])
