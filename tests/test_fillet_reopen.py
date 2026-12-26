"""Reopened fillet identity and public transport checks."""
import base64
import json
import unittest
from unittest.mock import Mock, patch

from swcli import PROTOCOL_VERSION
from swcli.cli import _typed_operation, build_parser
from swcli.fillet_radius_contract import OPERATION, ROLES
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk._generated import FeatureOperations
from test_fillet_contract import success
from test_fillet_radius_edit import CONTEXT, PARAMS


REFS = {key: base64.b64encode(key.encode()).decode() for key in ROLES}
REOPEN = dict(PARAMS, references=REFS, reopen_sha256="a"*64, expected_radius_mm=2)


PAIR = dict(REFS, second_edge="AQ==", second_support_x="Ag==", second_support_y="Aw==")
ADJACENT = dict(PAIR, second_support_y=REFS["support_y"])


class ReopenTests(unittest.TestCase):
    def test_three_routes(self):
        for operation, params, args in [
            ("feature.fillet", dict(entity_id="e-abc123", second_entity_id="e-def456", radius_mm=2,
                                    include_references=True),
             ["fillet", "e-abc123", "--second-entity-id", "e-def456", "--radius-mm", "2", "--include-references"]),
            ("feature.fillet", dict(entity_id="e-abc123", radius_mm=2, include_references=True),
             ["fillet", "e-abc123", "--radius-mm", "2", "--include-references"]),
            (OPERATION, REOPEN, ["set-fillet-radius", PARAMS["feature_id"], "--radius-mm", "3",
                                 "--expected-radius-mm", "2", "--references", json.dumps(REFS),
                                 "--reopen-sha256", REOPEN["reopen_sha256"]]),
            (OPERATION, dict(REOPEN, expected_radius_mm=0.17321, radius_mm=0.3),
             ["set-fillet-radius", PARAMS["feature_id"], "--radius-mm", "0.3",
              "--expected-radius-mm", "0.17321", "--references", json.dumps(REFS),
              "--reopen-sha256", REOPEN["reopen_sha256"]]),
            (OPERATION, dict(REOPEN, references=PAIR),
             ["set-fillet-radius", PARAMS["feature_id"], "--radius-mm", "3", "--expected-radius-mm", "2",
              "--references", json.dumps(PAIR), "--reopen-sha256", REOPEN["reopen_sha256"]]),
            (OPERATION, dict(REOPEN, references=ADJACENT),
             ["set-fillet-radius", PARAMS["feature_id"], "--radius-mm", "3", "--expected-radius-mm", "2",
              "--references", json.dumps(ADJACENT), "--reopen-sha256", REOPEN["reopen_sha256"]]),
            ("feature.list", dict(fillets=True, max_features=1000), ["list", "--fillets"]),
        ]:
            ctx = dict(CONTEXT)
            if operation == "feature.list":
                del ctx["lease_id"]
            else:
                args.extend(["--lease", ctx["lease_id"]])
            validate_operation_request(operation, params, **ctx)
            parsed = build_parser().parse_args(["feature", *args, "--document", ctx["document_id"],
                                                "--if-update-stamp", "12", "--json"])
            self.assertEqual(_typed_operation(parsed), (operation, params, True, ctx["document_id"], 12, ctx.get("lease_id")))
            client = Mock()
            getattr(FeatureOperations(client), args[0].replace("-", "_"))(**params, **ctx)
            client._execute.assert_called_once_with(operation, params, request_id=None, **ctx)
            stale = dict(api_version=PROTOCOL_VERSION, request_id="reopen-test", success=False,
                         duration_ms=0, error=dict(code="DocumentUpdateConflict", message="stale"))
            with patch("swcli.mcp.call_daemon", return_value=stale) as call:
                reply = DaemonBridge(session_id="reopen").call("execute", dict(
                    operation=operation, parameters=params, request_id="reopen-test", **ctx))
                self.assertEqual(reply, stale)
                call.assert_called_once()
            self.assertEqual(call.call_args.args, (operation, params))

    def test_pair_requires_all_three_distinct_additional_references(self):
        validate_operation_request(OPERATION, dict(REOPEN, references=PAIR), **CONTEXT)
        for key in set(PAIR) - set(REFS):
            for bad in ({k: v for k, v in PAIR.items() if k != key}, dict(PAIR, **{key: REFS["edge"]})):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    validate_operation_request(OPERATION, dict(REOPEN, references=bad), **CONTEXT)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result("feature.fillet", dict(success(), references=PAIR))

    def test_incomplete_reopen_and_bad_references(self):
        for key in ("references", "reopen_sha256", "expected_radius_mm"):
            with self.assertRaises(ValueError):
                validate_operation_request(OPERATION, {k:v for k,v in REOPEN.items() if k != key}, **CONTEXT)
        for bad in (None, 1, "a"*63, "A"*64, "a"*64+"\n"):
            with self.assertRaises(ValueError):
                validate_operation_request(OPERATION, dict(REOPEN, reopen_sha256=bad), **CONTEXT)
        validate_operation_result("feature.fillet", dict(success(), references=REFS))
        for bad in ({}, dict(REFS, edge="!!!="), dict(REFS, edge="AA==\n"), dict(REFS, edge="AB==")):
            with self.assertRaises(ValueError):
                validate_operation_request(OPERATION, dict(REOPEN, references=bad), **CONTEXT)
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result("feature.fillet", dict(success(), references=bad))

    def test_paired_creation_requires_distinct_handles_and_complete_proof(self):
        from swcli.fillet_radius_contract import volume
        op = "feature.fillet"
        params = dict(entity_id="e-ab12cd", second_entity_id="e-def456", radius_mm=2, include_references=True)
        validate_operation_request(op, params, **CONTEXT)
        for change in (dict(second_entity_id=params["entity_id"]), dict(radius_mm=1.5),
                       dict(include_references=False), dict(second_entity_id="bad")):
            with self.assertRaises(ValueError):
                validate_operation_request(op, dict(params, **change), **CONTEXT)
        del params["include_references"]
        with self.assertRaises(ValueError):
            validate_operation_request(op, params, **CONTEXT)
        result = dict(success(), **params, references=PAIR, after_volume_mm3=volume(2, paired=True))
        result["verification"]["edge_count"] = 2
        validate_operation_result(op, result)
        from swcli.reply_contracts import CONTRACTS
        request = dict(parameters=dict(params, include_references=True), session_id="writer", request_id="pair",
                       document_id="d-ab12cd", expected_update_stamp=12)
        reply = dict(api_version=PROTOCOL_VERSION, request_id="pair", success=True, duration_ms=1,
                     result=dict(result, session_id="writer", document=dict(document_id="d-ab12cd",
                                 title="part", type=1, path="", modified=True, current=True, active=True, update_stamp=16)))
        check = CONTRACTS[op].validate_reply
        check(op, reply, request)
        for key, value in (("entity_id", "e-abc123"), ("second_entity_id", "e-123abc"), ("include_references", False)):
            with self.assertRaisesRegex(ValueError, "fillet"):
                check(op, reply, dict(request, parameters=dict(request["parameters"], **{key:value})))
        for change in (dict(references=REFS), dict(second_entity_id=params["entity_id"]),
                       dict(after_volume_mm3=volume(2)), dict(verification=success()["verification"])):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(op, dict(result, **change))
        del result["references"]
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(op, result)

    def test_single_shared_plane_only_on_matching_axis(self):
        for axis in "xy":
            refs = dict(PAIR)
            refs["second_support_"+axis] = REFS["support_"+axis]
            validate_operation_request(OPERATION, dict(REOPEN, references=refs), **CONTEXT)
        for bad in (dict(PAIR, second_support_x=REFS["support_y"]),
                    dict(PAIR, second_support_x=REFS["support_x"], second_support_y=REFS["support_y"]),
                    dict(PAIR, second_support_y=REFS["support_y"], second_edge=REFS["edge"])):
            with self.assertRaises(ValueError):
                validate_operation_request(OPERATION, dict(REOPEN, references=bad), **CONTEXT)

    def test_families_exclusive_and_capture_only_on_supported_source(self):
        for key in ("revolves", "chamfers"):
            with self.assertRaises(ValueError):
                validate_operation_request("feature.list", {"fillets": True, key: True})
        with self.assertRaises(ValueError):
            validate_operation_request("feature.fillet", dict(entity_id="e-abc123", radius_mm=3,
                                                              include_references=True), **CONTEXT)
