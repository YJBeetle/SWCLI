"""Exact BlendCut handle discovery on a synthetic background part."""
import io
import json
import unittest
from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
from unittest.mock import patch

from jsonschema import Draft202012Validator

from swcli import cli, PROTOCOL_VERSION
from swcli.daemon.documents import FeatureNotFound
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client, ProtocolError
import test_feature_observation_operations as features

OP = "feature.list"
PARAMS = dict(loft_cuts=True, max_features=2)


class LoftCutListing(unittest.TestCase):
    def setUp(self):
        f = self.fixture = features.FeatureObservationOperationTests()
        f.setUp()
        f.cut.next = self.loft = features.Feature(3, "BlendCut")
        self.loft.Name = "切除-放样1"
        self.loft.next = boss = features.Feature(4, "Blend")
        boss.next = self.wrapped = features.Feature(5, "ICE")
        self.wrapped.GetTypeName = lambda: "BlendCut"
        self.ctx = dict(document_id=f.entry.document_id, expected_update_stamp=0)

    def test_only_direct_loft_cut_is_registered_on_the_requested_part(self):
        f = self.fixture
        result = f.call(parameters=PARAMS, expected_update_stamp=0)
        validate_operation_result(OP, result)
        self.assertEqual(result["scope"], "part-loft-cuts")
        item, = result["features"]
        self.assertEqual(item, dict(feature_id=item["feature_id"], name=self.loft.Name, kind="loft-cut",
                                    type="BlendCut", native_type="BlendCut"))
        self.assertIs(f.registry.resolve_feature(f.entry, item["feature_id"]), self.loft)
        with self.assertRaises(FeatureNotFound):
            f.registry.resolve_feature(f.other_entry, item["feature_id"])
        self.assertEqual(f.call(parameters=PARAMS)["features"], [item])
        self.assertEqual(f.call()["count"], 2)
        self.assertEqual(f.call(parameters={"loft_cuts": False})["scope"], "part-extrusions")
        f.app.ActivateDoc3.assert_not_called()
        self.assertIs(f.registry.resolve(None, session_id="reader"), f.other_entry)

    def test_empty_listing_preserves_scope_and_rejects_unsolicited_family(self):
        f = self.fixture
        f.cut.next = self.wrapped
        result = f.call(parameters=PARAMS)
        self.assertEqual((result["scope"], result["features"], result["count"]), ("part-loft-cuts", [], 0))
        self.assertFalse(f.entry.features)
        reply = dict(api_version=PROTOCOL_VERSION, request_id="once", success=True, duration_ms=1, result=result)
        client = Client(session_id="reader")
        with patch("swcli.sdk.client.call_daemon", return_value=reply):
            self.assertEqual(client.execute(OP, PARAMS, request_id="once", **self.ctx).require_result(), result)
            for params, context in (({}, self.ctx), (PARAMS, {}), (PARAMS, dict(document_id="active")),
                                    (PARAMS, dict(self.ctx, expected_update_stamp=1))):
                with self.assertRaises(ProtocolError):
                    client.execute(OP, params, request_id="once", **context)

    def test_no_partial_registration_on_limit_or_wrong_family(self):
        f = self.fixture
        self.wrapped.next = features.Feature(6, "BlendCut")
        failed = f.call(parameters=dict(PARAMS, max_features=1))
        self.assertEqual(failed["error"]["type"], "FeatureListLimitExceeded")
        self.assertNotIn("features", failed)
        self.assertFalse(f.entry.features)
        with patch("swcli.hosts.windows_feature_inspection.list_extrusion_features_windows_with_handles",
                   return_value=(dict(ok=True, action=OP, scope="part-extrusions", features=[], count=0,
                                      observation=failed["observation"]), [])):
            with self.assertRaisesRegex(OperationResultInvalid, "loft cut family"):
                f.call(parameters=PARAMS)
        self.assertFalse(f.entry.features)

    def test_family_exclusivity(self):
        parser = cli.build_parser()
        schema = Draft202012Validator(OPERATION_CATALOG[OP].parameters)
        with patch("swcli.mcp.call_daemon") as wire:
            for option in ("revolves", "chamfers", "fillets", "circular_patterns", "reference_axes", "simple_holes"):
                invalid = dict(PARAMS, **{option: True})
                self.assertFalse(schema.is_valid(invalid))
                with self.assertRaises(ValueError):
                    validate_operation_request(OP, invalid)
                with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    parser.parse_args(["feature", "list", "--loft-cuts", "--" + option.replace("_", "-")])
                self.assertFalse(DaemonBridge().call("execute", dict(operation=OP, parameters=invalid))["success"])
            wire.assert_not_called()

    def test_client_correlation_and_text(self):
        f = self.fixture
        good = f.call(parameters=PARAMS)
        wrong = deepcopy(good)
        wrong["document"]["document_id"] = f.other_entry.document_id
        mixed = deepcopy(good)
        mixed["features"][0]["type"] = "ICE"
        other = dict(good, scope="part-extrusions", count=0, features=[])
        for value in (good, wrong, mixed, other):
            reply = dict(api_version=PROTOCOL_VERSION, request_id="once", success=True, duration_ms=1, result=value)
            with patch("swcli.cli.call_daemon", return_value=reply) as c, \
                    patch("swcli.sdk.client.call_daemon", return_value=reply) as s, \
                    patch("swcli.mcp.call_daemon", return_value=reply) as m:
                output = io.StringIO()
                with redirect_stdout(output):
                    code = cli.main(["--session", "reader", "--request-id", "once", "feature", "list",
                                     "--loft-cuts", "--max-features", "2", "--document", f.entry.document_id,
                                     "--if-update-stamp", "0", "--json"])
                payload = json.loads(output.getvalue())
                bridge = DaemonBridge(session_id="reader")
                mcp = bridge.call("execute", dict(operation=OP, parameters=PARAMS, request_id="once", **self.ctx))
                sdk = Client(session_id="reader")
                if value is good:
                    self.assertEqual(code, 0, payload)
                    self.assertEqual(mcp, reply)
                    self.assertEqual(sdk.feature.list(request_id="once", **PARAMS, **self.ctx).raw, reply)
                    with redirect_stdout(io.StringIO()) as text:
                        cli._print_action_result(payload, False)
                    self.assertIn(self.loft.Name, text.getvalue())
                    self.assertIn(good["features"][0]["feature_id"], text.getvalue())
                else:
                    self.assertEqual(code, 1)
                    self.assertFalse(payload["ok"] or mcp["success"])
                    with self.assertRaises(ProtocolError):
                        sdk.feature.list(request_id="once", **PARAMS, **self.ctx)
                for wire in (c, s, m):
                    wire.assert_called_once()
                    self.assertEqual(wire.call_args.args, (OP, PARAMS))
