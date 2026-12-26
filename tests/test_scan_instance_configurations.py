"""Explicit reference configurations stay bound to the fixed and moving placements."""
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
from unittest.mock import patch

from jsonschema import Draft202012Validator

import test_solid_peer_api as fixtures
from swcli import cli
from swcli.operation_schemas import OPERATION_SCHEMAS, validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result

OP = "assembly.scan-solids"
KEY = "instance_configurations"


class ScanInstanceConfigurationsTests(unittest.TestCase):
    def setUp(self):
        self.api = fixtures.SolidPeerApiTests()
        self.addCleanup(self.api.doCleanups)
        self.api.setUp()
        self.scan = self.api.fixture
        self.names = ["基座 A", "动件 B"]
        for values in (self.api.params, self.api.report):
            values.update(selected_pair_only=True, snapshot_pose=True, instance_configurations=self.names.copy())
        for row, name in zip(self.api.report["placements"], self.names):
            row["configuration"] = name

    def check_clients(self, scanner):
        result = self.scan.run_scan()
        self.assertTrue(result["ok"], result)
        self.assertEqual(scanner.call_args.kwargs[KEY], self.names)
        self.assertEqual(result[KEY], self.names)
        self.assertEqual([p["configuration"] for p in result["placements"]], self.names)
        answer = self.api.answer(result)
        with patch("swcli.cli.call_daemon", return_value=answer) as command, redirect_stdout(StringIO()) as output:
            self.assertEqual(cli.main(self.api.argv(self.api.params)), 0)
            self.assertEqual(json.loads(output.getvalue())[KEY], self.names)
        with patch("swcli.sdk.client.call_daemon", return_value=answer) as sdk:
            self.assertEqual(self.api.sdk(self.api.params).require_result(), result)
        with patch("swcli.mcp.call_daemon", return_value=answer) as mcp:
            self.assertEqual(self.api.execute(self.api.params), answer)
        for transport in (command, sdk, mcp):
            transport.assert_called_once()
            self.assertEqual(transport.call_args.args, (OP, self.api.params))

    def test_assembly_axis_and_unicode_names(self):
        self.check_clients(self.scan.host)

    def test_local_axes_allow_the_same_configuration_name_in_different_documents(self):
        self.names[1] = self.names[0]
        self.api.params[KEY] = self.names.copy()
        self.api.report[KEY] = self.names.copy()
        self.api.report["placements"][1]["configuration"] = self.names[1]
        self.check_clients(self.scan.gears())

    def test_requires_snapshot_scope_and_exactly_two_strings(self):
        schema = Draft202012Validator(OPERATION_SCHEMAS[OP])
        schema.validate(self.api.params)
        invalid = [dict(self.api.params, **{KEY: value}) for value in (
            None, "Default", [], ["A"], ["A", "B", "C"], ["A", 1], [False, "B"], ["", "B"], ["A", None],
            ["A" * 256, "B"])]
        for flag in ("snapshot_pose", "selected_pair_only"):
            invalid.append({k: v for k, v in self.api.params.items() if k != flag})
        for params in invalid:
            with self.subTest(params=params):
                self.assertFalse(schema.is_valid(params))
                with self.assertRaises(ValueError):
                    validate_operation_request(OP, params, **self.api.context)
                with patch("swcli.sdk.client.call_daemon") as sdk, self.assertRaises(ValueError):
                    self.api.sdk(params)
                sdk.assert_not_called()
        self.scan.host.assert_not_called()

    def test_rejects_whitespace_and_embedded_null_names(self):
        for names in (["  ", "Other"], ["Default", "A\x00B"]):
            with self.subTest(names=names), self.assertRaises(ValueError):
                validate_operation_request(OP, dict(self.api.params, **{KEY: names}), **self.api.context)

    def test_cli_rejects_bad_json_shape_or_missing_snapshot_before_submission(self):
        for candidate in ("[", '["one"]', '["A", null]', '["A", "B"]'):
            args = self.api.argv(self.api.params)
            args[args.index("--instance-configurations") + 1] = candidate
            if candidate == '["A", "B"]':
                args.remove("--snapshot-pose")
            with self.subTest(candidate=candidate), patch("swcli.cli.call_daemon") as command:
                with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                    cli.main(args)
                command.assert_not_called()

    def test_receipt_validates_both_placements_and_scope(self):
        result = self.scan.run_scan()
        self.assertTrue(result["ok"], result)
        for index in range(2):
            wrong = deepcopy(result)
            wrong["placements"][index]["configuration"] = self.names[index].lower()
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, wrong)
        for value in (None, self.names[::-1], self.names[:1], ["", self.names[1]]):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(result, **{KEY: value}))
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, {k: v for k, v in result.items() if k != "snapshot_pose"})

    def test_all_clients_reject_unbound_or_unsolicited_configuration_echo(self):
        result = self.scan.run_scan()
        self.assertTrue(result["ok"], result)
        plain_params = {k: v for k, v in self.api.params.items() if k != KEY}
        plain_result = {k: v for k, v in result.items() if k != KEY}
        self.api.assert_rejected_by_clients(plain_params, result)
        self.api.assert_rejected_by_clients(self.api.params, plain_result)
        # Internally consistent placements still have to match the original request.
        forged = deepcopy(result)
        forged[KEY] = self.names[::-1]
        for row, name in zip(forged["placements"], forged[KEY]):
            row["configuration"] = name
        validate_operation_result(OP, forged)
        self.api.assert_rejected_by_clients(self.api.params, forged)

    def test_host_rejects_swapped_missing_and_unrequested_echo(self):
        self.api.report[KEY] = self.names[::-1]
        self.assertFalse(self.scan.run_scan()["ok"])
        del self.api.report[KEY]
        self.assertFalse(self.scan.run_scan()["ok"])
        del self.api.params[KEY]
        self.api.report[KEY] = self.names.copy()
        self.assertFalse(self.scan.run_scan()["ok"])
