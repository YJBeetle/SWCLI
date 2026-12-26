"""Public selected-pair and third-component binding for named solid motion scans."""

import copy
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
KEY = "peer_component"
PLACEMENT = "peer_placement"
PEER = "转子-Peer-3"


class SolidPeerApiTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.ScanSolidsApiTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.params = self.fixture.parameters
        self.context = self.fixture.context
        self.report = self.fixture.report
        self.client = Client(session_id="reader")
        self.bridge = DaemonBridge(session_id="reader")

    def peer(self):
        self.params[KEY] = PEER
        pose = list(self.report["placements"][1]["transform"])
        pose[9] += .01
        self.report[PLACEMENT] = dict(name=PEER, configuration="Other", reference_sha256="c"*64, transform=pose)

    def argv(self, params):
        names = dict(part_document_id="part-document", moving_part_document_id="moving-part-document")
        args = ["--session", "reader", "--request-id", "scan", "assembly", "scan-solids",
                "--document", self.context["document_id"], "--if-update-stamp", "12", "--json"]
        for key, value in params.items():
            if key in ("selected_pair_only", "snapshot_pose") and value is True:
                args.append("--" + key.replace("_", "-"))
                continue
            args.extend(("--" + names.get(key, key.replace("_", "-")),
                         value if isinstance(value, str) else json.dumps(value)))
        return args

    def answer(self, result):
        answer = dict(api_version=PROTOCOL_VERSION, request_id="scan", duration_ms=1,
                      success=result["ok"], result=result)
        if not result["ok"]:
            answer["error"] = dict(code=result["error"]["type"], message=result["error"]["message"])
        return answer

    def execute(self, params):
        return self.bridge.call("execute", dict(operation=OP, parameters=params, request_id="scan", **self.context))

    def sdk(self, params):
        return self.client.assembly.scan_solids(**params, **self.context, request_id="scan")

    def assert_public_success(self, result):
        answer = self.answer(result)
        with patch("swcli.cli.call_daemon", return_value=answer) as command, redirect_stdout(StringIO()) as output:
            self.assertEqual(cli.main(self.argv(self.params)), 0)
            payload = json.loads(output.getvalue())
            for key in (PLACEMENT, "selected_pair_only", "snapshot_pose"):
                self.assertEqual(key in payload, key in result)
                self.assertEqual(payload.get(key), result.get(key))
        with patch("swcli.sdk.client.call_daemon", return_value=answer) as sdk:
            self.assertEqual(self.sdk(self.params).require_result(), result)
        with patch("swcli.mcp.call_daemon", return_value=answer) as mcp:
            self.assertEqual(self.execute(self.params), answer)
        for transport in (command, sdk, mcp):
            transport.assert_called_once()
            self.assertEqual(transport.call_args.args, (OP, self.params))

    def selected_pair(self, scanner):
        self.params["selected_pair_only"] = True
        self.report["selected_pair_only"] = True
        result = self.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        scanner.assert_called_once()
        self.assertIs(scanner.call_args.kwargs["selected_pair_only"], True)
        self.assertIs(result["selected_pair_only"], True)
        self.assertNotIn(PLACEMENT, result)
        self.assertEqual(result["placements"], self.report["placements"])
        self.assert_public_success(result)

    def test_selected_pair_with_assembly_axes(self):
        self.selected_pair(self.fixture.host)

    def test_selected_pair_with_local_gears(self):
        self.selected_pair(self.fixture.gears())
        self.fixture.host.assert_not_called()

    def snapshot(self, scanner):
        self.params["snapshot_pose"] = self.report["snapshot_pose"] = True
        self.selected_pair(scanner)
        self.assertIs(scanner.call_args.kwargs["snapshot_pose"], True)

    def test_snapshot_with_assembly_axes(self):
        self.snapshot(self.fixture.host)

    def test_snapshot_with_local_gears(self):
        self.snapshot(self.fixture.gears())

    def test_snapshot_requires_explicit_true_and_selected_pair(self):
        from jsonschema import Draft202012Validator
        from swcli.operation_schemas import OPERATION_SCHEMAS
        schema = Draft202012Validator(OPERATION_SCHEMAS[OP])
        scoped = dict(self.params, selected_pair_only=True)
        schema.validate(dict(scoped, snapshot_pose=True))
        invalid = [dict(scoped, snapshot_pose=value) for value in (False, None, 1, "true")]
        invalid.extend([dict(self.params, snapshot_pose=True),
                        dict(scoped, snapshot_pose=True, peer_component=PEER)])
        for candidate in invalid:
            with self.subTest(candidate=candidate):
                self.assertFalse(schema.is_valid(candidate))
                with self.assertRaises(ValueError):
                    validate_operation_request(OP, candidate, **self.context)
                with patch("swcli.sdk.client.call_daemon") as sdk, self.assertRaises(ValueError):
                    self.sdk(candidate)
                sdk.assert_not_called()
        with patch("swcli.cli.call_daemon") as command, redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            cli.main(self.argv(dict(self.params, snapshot_pose=True)))
        command.assert_not_called()

    def test_snapshot_echo_is_strictly_bound_at_host_and_clients(self):
        self.params["selected_pair_only"] = self.report["selected_pair_only"] = True
        scoped = self.fixture.run_scan()
        self.assertNotIn("snapshot_pose", self.fixture.host.call_args.kwargs)
        self.assertNotIn("snapshot_pose", scoped)
        snapshot = dict(scoped, snapshot_pose=True)
        validate_operation_result(OP, snapshot)
        self.assert_rejected_by_clients(self.params, snapshot)
        self.assert_rejected_by_clients(dict(self.params, snapshot_pose=True), scoped)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, {k: v for k, v in snapshot.items() if k != "selected_pair_only"})
        self.report["snapshot_pose"] = True
        self.assertFalse(self.fixture.run_scan()["ok"])
        self.params["snapshot_pose"] = True
        del self.report["snapshot_pose"]
        self.assertFalse(self.fixture.run_scan()["ok"])
        for value in (False, 1, None):
            self.report["snapshot_pose"] = value
            self.assertFalse(self.fixture.run_scan()["ok"])
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(scoped, snapshot_pose=value))

    def test_selected_pair_requires_true_distinct_sources_and_no_peer(self):
        from jsonschema import Draft202012Validator
        from swcli.operation_schemas import OPERATION_SCHEMAS
        schema = Draft202012Validator(OPERATION_SCHEMAS[OP])
        params = dict(self.params, selected_pair_only=True)
        schema.validate(params)
        conflict = dict(params, peer_component=PEER)
        invalid = [dict(params, selected_pair_only=value) for value in (False, None, 1, "true")]
        invalid.append(conflict)
        for candidate in invalid:
            with self.subTest(candidate=candidate):
                self.assertFalse(schema.is_valid(candidate))
                with self.assertRaises(ValueError):
                    validate_operation_request(OP, candidate, **self.context)
                with patch("swcli.sdk.client.call_daemon") as sdk, self.assertRaises(ValueError):
                    self.sdk(candidate)
                sdk.assert_not_called()
        with self.assertRaises(ValueError):
            validate_operation_request(OP, dict(params, moving_part_document_id=params["part_document_id"]),
                                       **self.context)
        with patch("swcli.cli.call_daemon") as command, redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            cli.main(self.argv(conflict))
        command.assert_not_called()

    def test_host_must_echo_only_requested_pair_scope(self):
        for requested, returned in ((True, None), (True, False), (True, 1), (False, True)):
            with self.subTest(requested=requested, returned=returned):
                if requested:
                    self.params["selected_pair_only"] = True
                else:
                    self.params.pop("selected_pair_only")
                if returned is not None:
                    self.report["selected_pair_only"] = returned
                result = self.fixture.run_scan()
                self.assertFalse(result["ok"])
                self.assertIn("pair scope", result["error"]["message"])
                self.assertNotIn("selected_pair_only", result)

    def test_all_clients_reject_missing_or_unrequested_pair_scope(self):
        default = self.fixture.run_scan()
        self.assertNotIn("selected_pair_only", default)
        self.assertNotIn("selected_pair_only", self.fixture.host.call_args.kwargs)
        scoped = dict(default, selected_pair_only=True)
        validate_operation_result(OP, scoped)
        for value in (False, 1, None):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(default, selected_pair_only=value))
        self.assert_rejected_by_clients(self.params, scoped)
        self.assert_rejected_by_clients(dict(self.params, selected_pair_only=True), default)
        self.peer()
        peer_result = self.fixture.run_scan()
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, dict(peer_result, selected_pair_only=True))

    def test_standard_scan_preserves_two_placements_and_passes_peer_to_three_entries(self):
        self.peer()
        result = self.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["placements"], self.report["placements"])
        self.assertEqual(result[PLACEMENT], self.report[PLACEMENT])
        self.fixture.host.assert_called_once()
        self.assertEqual(self.fixture.host.call_args.kwargs[KEY], PEER)
        self.assert_public_success(result)

    def test_local_gear_pair_forwards_peer(self):
        scanner = self.fixture.gears()
        self.peer()
        result = self.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        scanner.assert_called_once()
        self.assertEqual(scanner.call_args.kwargs[KEY], PEER)
        self.fixture.host.assert_not_called()
        self.assertEqual(result["placements"], self.report["placements"])
        self.assertEqual(result[PLACEMENT], self.report[PLACEMENT])
        self.assert_public_success(result)

    def test_unrequested_peer_is_absent(self):
        result = self.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        self.assertNotIn(PLACEMENT, result)
        self.assertIsNone(self.fixture.host.call_args.kwargs.get(KEY))

    def test_invalid_or_colliding_names_and_cylinders_are_rejected(self):
        self.params.update(fixed_component="Fixed-Straße", moving_component="Moving-2")
        for name in ("", " Peer", "Peer ", "a/b", r"a\b", "a\nb", "x"*256,
                     "FIXED-STRASSE", "mOVING-2", None):
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate_operation_request(OP, dict(self.params, **{KEY: name}), **self.context)
        self.params[KEY] = PEER
        for absent in ("fixed_component", "moving_component"):
            with self.subTest(absent=absent), self.assertRaises(ValueError):
                validate_operation_request(OP, {k: v for k, v in self.params.items() if k != absent}, **self.context)
        cylinder = {k: v for k, v in self.params.items()
                    if k not in ("moving_part_document_id", "moving_part_update_stamp", KEY)}
        validate_operation_request("assembly.scan-cylinders", cylinder, **self.context)
        with self.assertRaises(ValueError):
            validate_operation_request("assembly.scan-cylinders", dict(cylinder, **{KEY: PEER}), **self.context)
        invalid = dict(self.params, **{KEY: "moving-2"})
        with (patch("swcli.cli.call_daemon") as command, redirect_stderr(StringIO()),
              self.assertRaises(SystemExit)):
            cli.main(self.argv(invalid))
        command.assert_not_called()
        with patch("swcli.sdk.client.call_daemon") as sdk, self.assertRaises(ValueError):
            self.sdk(invalid)
        sdk.assert_not_called()
        self.fixture.host.assert_not_called()

    def test_receipt_rejects_swapped_placements_and_wrong_configuration_digest_or_pose(self):
        self.peer()
        result = self.fixture.run_scan()
        self.assertTrue(result["ok"], result)
        for change in (
            dict(configuration=self.report["placements"][0]["configuration"]),
            dict(reference_sha256=self.report["placements"][0]["reference_sha256"]),
            dict(reference_sha256=self.report["placements"][1]["reference_sha256"]),
            dict(transform=[0]*16),
            dict(name=self.params["moving_component"]),
        ):
            corrupted = dict(result, **{PLACEMENT: dict(result[PLACEMENT], **change)})
            with self.subTest(change=change), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, corrupted)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, dict(result, placements=[*result["placements"], result[PLACEMENT]]))
        swapped = copy.deepcopy(result)
        swapped["placements"][1], swapped[PLACEMENT] = swapped[PLACEMENT], swapped["placements"][1]
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, swapped)

    def test_three_entries_reject_a_different_peer_even_if_the_report_is_internally_valid(self):
        self.peer()
        result = self.fixture.run_scan()
        # Swap which of the two same-configuration instances is called the
        # mover by the result. Each row's distinct native reference travels
        # with that instance, so only request binding rules the result out.
        foreign = copy.deepcopy(result)
        foreign["placements"][1], foreign[PLACEMENT] = foreign[PLACEMENT], foreign["placements"][1]
        foreign["moving_component"], foreign[KEY] = foreign[KEY], foreign["moving_component"]
        validate_operation_result(OP, foreign)
        different_peer = dict(result, **{KEY: "其他组件-4",
                                         PLACEMENT: dict(result[PLACEMENT], name="其他组件-4")})
        validate_operation_result(OP, different_peer)
        missing = {k: v for k, v in result.items() if k != PLACEMENT}
        unsolicited = {k: v for k, v in self.params.items() if k != KEY}
        for params, forged in ((self.params, foreign), (self.params, different_peer),
                               (self.params, missing), (unsolicited, result)):
            self.assert_rejected_by_clients(params, forged)

    def assert_rejected_by_clients(self, params, forged):
        answer = self.answer(forged)
        with self.subTest(peer=params.get(KEY), placement=forged.get(PLACEMENT)):
            with patch("swcli.cli.call_daemon", return_value=answer) as command, redirect_stdout(StringIO()) as output:
                self.assertEqual(cli.main(self.argv(params)), 1)
                self.assertTrue(json.loads(output.getvalue())["outcome_unknown"])
                command.assert_called_once()
            with patch("swcli.sdk.client.call_daemon", return_value=answer) as sdk, self.assertRaises(ProtocolError):
                self.sdk(params)
            sdk.assert_called_once()
            with patch("swcli.mcp.call_daemon", return_value=answer) as mcp:
                refused = self.execute(params)
                self.assertFalse(refused["success"])
                self.assertTrue(refused["outcome_unknown"])
                mcp.assert_called_once()
    def test_native_failure_does_not_accept_peer_placement(self):
        self.peer()
        self.fixture.host.side_effect = RuntimeError("peer placement unavailable")
        failure = self.fixture.run_scan()
        self.assertFalse(failure["ok"], failure)
        self.assertEqual(failure["error"]["message"], "peer placement unavailable")
        self.assertNotIn(PLACEMENT, failure)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, dict(failure, **{PLACEMENT: self.report[PLACEMENT]}))
        answer = self.answer(failure)
        with patch("swcli.cli.call_daemon", return_value=answer), redirect_stdout(StringIO()) as output:
            self.assertEqual(cli.main(self.argv(self.params)), 1)
            self.assertEqual(json.loads(output.getvalue())["error"], failure["error"])
        with patch("swcli.sdk.client.call_daemon", return_value=answer):
            self.assertEqual(self.sdk(self.params).result, failure)
        with patch("swcli.mcp.call_daemon", return_value=answer):
            self.assertEqual(self.execute(self.params), answer)
