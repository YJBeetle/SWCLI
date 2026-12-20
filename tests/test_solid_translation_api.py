"""Public motion parameters and reply binding for assembly-space solid translation."""

import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest.mock import patch

import test_scan_solids_api as fixtures
from swcli import PROTOCOL_VERSION, cli
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client, ProtocolError


OP = "assembly.scan-solids"
TRANSLATION = [1000, -1000, 0.125]
KEY = "moving_translation_mm"
FOLLOWER = dict(follower_axis=[0, 1, 0], follower_pivot_mm=[6, 0, 17],
                follower_ratio=-2/3, follower_phase_deg=5)


class SolidTranslationApiTests(unittest.TestCase):
    def setUp(self):
        fixture = fixtures.ScanSolidsApiTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.fixture = fixture
        self.params = fixture.parameters
        self.context = fixture.context
        self.host = fixture.host
        self.params[KEY] = TRANSLATION.copy()
        fixture.report[KEY] = TRANSLATION.copy()
        self.client = Client(session_id="reader")
        self.bridge = DaemonBridge(session_id="reader")

    def args(self, params):
        return dict(operation=OP, parameters=params, request_id="scan", **self.context)

    def cli_args(self, params):
        names = {key: key.replace("_", "-") for key in params}
        names.update(part_document_id="part-document", moving_part_document_id="moving-part-document")
        args = ["--session", "reader", "--request-id", "scan", "assembly", "scan-solids",
                "--document", self.context["document_id"], "--if-update-stamp", "12", "--json"]
        for key, value in params.items():
            args.extend((f"--{names[key]}", value if isinstance(value, str) else json.dumps(value)))
        return args

    def envelope(self, result):
        envelope = dict(api_version=PROTOCOL_VERSION, request_id="scan", duration_ms=1,
                        success=result["ok"], result=result)
        if not result["ok"]:
            error = result["error"]
            envelope["error"] = dict(code=error["type"], message=error["message"])
        return envelope

    def test_standard_follower_and_explicit_translation_forward_through_three_entries(self):
        self.params.update(FOLLOWER)
        self.fixture.report["follower_angles_deg"] = [
            FOLLOWER["follower_phase_deg"] + FOLLOWER["follower_ratio"]*row["angle_deg"]
            for row in self.fixture.report["samples"]
        ]
        result = self.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result[KEY], TRANSLATION)
        self.host.assert_called_once()
        self.assertEqual(self.host.call_args.kwargs[KEY], TRANSLATION)
        self.assertEqual(self.host.call_args.kwargs["follower"], FOLLOWER)
        answer = self.envelope(result)
        with patch("swcli.cli.call_daemon", return_value=answer) as command, redirect_stdout(StringIO()) as output:
            self.assertEqual(cli.main(self.cli_args(self.params)), 0)
            self.assertEqual(json.loads(output.getvalue())[KEY], TRANSLATION)
        with patch("swcli.sdk.client.call_daemon", return_value=answer) as sdk:
            self.assertEqual(self.client.assembly.scan_solids(
                **self.params, **self.context, request_id="scan").require_result(), result)
        with patch("swcli.mcp.call_daemon", return_value=answer) as mcp:
            self.assertEqual(self.bridge.call("execute", self.args(self.params)), answer)
        for transport in (command, sdk, mcp):
            transport.assert_called_once()
            self.assertEqual(transport.call_args.args, (OP, self.params))

    def test_explicit_zero_translation_is_preserved(self):
        self.params[KEY] = self.fixture.report[KEY] = [0, 0, 0]
        result = self.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result[KEY], [0, 0, 0])
        self.assertEqual(self.host.call_args.kwargs[KEY], [0, 0, 0])

    def test_missing_or_changed_host_translation_cannot_produce_success(self):
        for value in (None, [1000, -1000, 0.25]):
            with self.subTest(returned=value):
                if value is None:
                    self.fixture.report.pop(KEY)
                else:
                    self.fixture.report[KEY] = value
                result = self.fixture.run_scan()
                self.assertFalse(result["ok"], result)
                self.assertNotIn("samples", result)

    def test_all_entries_reject_missing_changed_or_unrequested_translation(self):
        result = self.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        untranslated = {key: value for key, value in self.params.items() if key != KEY}
        missing = {key: value for key, value in result.items() if key != KEY}
        for params, forged in (
            (self.params, missing),
            (self.params, dict(result, **{KEY: [1000, -999, 0.125]})),
            (untranslated, result),
        ):
            answer = self.envelope(forged)
            with self.subTest(params=params, returned=forged.get(KEY)):
                with patch("swcli.cli.call_daemon", return_value=answer) as command, redirect_stdout(StringIO()) as output:
                    self.assertEqual(cli.main(self.cli_args(params)), 1)
                    self.assertTrue(json.loads(output.getvalue())["outcome_unknown"])
                    command.assert_called_once()
                with patch("swcli.sdk.client.call_daemon", return_value=answer) as sdk:
                    with self.assertRaises(ProtocolError):
                        self.client.assembly.scan_solids(**params, **self.context, request_id="scan")
                    sdk.assert_called_once()
                with patch("swcli.mcp.call_daemon", return_value=answer) as mcp:
                    error = self.bridge.call("execute", self.args(params))
                    self.assertFalse(error["success"])
                    self.assertTrue(error["outcome_unknown"])
                    mcp.assert_called_once()

    def test_request_rejects_invalid_vectors_and_local_gear_mode(self):
        validate_operation_request(OP, dict(self.params, **{KEY: [0, 0, 0]}), **self.context)
        vectors = ([0, 1], [0, 0, 1, 2], [True, 0, 0], [0, "2", 0],
                   [0, 1000.01, 0], [-1000.01, 0, 0], [0, float("nan"), 0], [0, 0, float("inf")])
        for vector in vectors:
            with self.subTest(vector=vector), self.assertRaises(ValueError):
                validate_operation_request(OP, dict(self.params, **{KEY: vector}), **self.context)
        for absent in ("rotation_axis", "pivot_mm"):
            with self.subTest(absent=absent), self.assertRaises(ValueError):
                validate_operation_request(OP, {k: v for k, v in self.params.items() if k != absent}, **self.context)
        self.fixture.gears()
        with self.assertRaises(ValueError):
            validate_operation_request(OP, self.params, **self.context)
        self.host.assert_not_called()
        with (patch("swcli.cli.call_daemon") as command, redirect_stderr(StringIO()),
              self.assertRaises(SystemExit)):
            cli.main(self.cli_args(self.params))
        command.assert_not_called()
        with patch("swcli.sdk.client.call_daemon") as sdk, self.assertRaises(ValueError):
            self.client.assembly.scan_solids(**self.params, **self.context, request_id="scan")
        sdk.assert_not_called()

    def test_native_error_keeps_failure_and_rejects_success_geometry(self):
        self.host.side_effect = ValueError("native translation measure failed")
        failure = self.fixture.run_scan()
        self.assertFalse(failure["ok"])
        self.assertEqual(failure["error"]["message"], "native translation measure failed")
        self.assertNotIn("samples", failure)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, dict(failure, **{KEY: TRANSLATION}))
        answer = self.envelope(failure)
        with patch("swcli.cli.call_daemon", return_value=answer), redirect_stdout(StringIO()) as output:
            self.assertEqual(cli.main(self.cli_args(self.params)), 1)
            self.assertEqual(json.loads(output.getvalue())["error"], failure["error"])
        with patch("swcli.sdk.client.call_daemon", return_value=answer):
            self.assertEqual(self.client.assembly.scan_solids(
                **self.params, **self.context, request_id="scan").result, failure)
        with patch("swcli.mcp.call_daemon", return_value=answer):
            self.assertEqual(self.bridge.call("execute", self.args(self.params)), answer)
