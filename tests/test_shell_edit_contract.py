"""T18 request/result parity and single-attempt daemon binding tests."""

from copy import deepcopy
import unittest
from unittest.mock import patch

from jsonschema import Draft202012Validator
from swcli import shell_edit as contract
from swcli.cli import build_parser, _typed_operation
from swcli.daemon.documents import DocumentLeaseConflict
from swcli.daemon.entities import EntityReferenceStale
from swcli.daemon.operations import execute_operation, DocumentUpdateConflict
from swcli.daemon.shell_edits import ShellEditBinding, ShellEditUnavailable
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import validate_operation_result, OperationResultInvalid
from swcli.sdk import Client
import test_fillet_operations
from test_windows_shell_edits import proof, geometry

CONTEXT = dict(document_id="d-ab12cd", expected_update_stamp=12, lease_id="l-ab12cd34ef56")
PARAMS = dict(feature_id="f-ab12cd", thickness_mm=3)
TOKEN = contract.encode_readback(b"original-feature", b"original-opening", "Default")


def success(action=contract.EDIT):
    result = dict(ok=True, action=action, definition=proof(), geometry=geometry(), readback_reference=TOKEN,
        mutation={key: action == contract.EDIT or key in ("scope_attempted", "may_have_changed") for key in contract.MUTATION},
        cleanup_errors=[], native_acceptance="pending")
    if action == contract.EDIT:
        result.update(PARAMS, before_volume_mm3=4512)
    elif action == contract.VERIFY:
        result.update(initial_stamp=12, access_stamp=13, final_stamp=14, release_completed=True,
                      model_sha256="a"*64, read_only=True,
                      document=dict(title="part", path="part.SLDPRT", type=1, active=True,
                                    modified=False, update_stamp=14, document_id=CONTEXT["document_id"]))
    else:
        raise AssertionError("no passive proof for a removed opening")
    return result


class ShellEditContractTests(unittest.TestCase):
    def test_cli_sdk_mcp_same_contract_for_edit_and_inspect(self):
        for operation, parameters, arguments in (
            (contract.EDIT, PARAMS, ["set-shell-thickness", "f-ab12cd", "--thickness-mm", "3"]),
            (contract.VERIFY, {"readback_reference": TOKEN}, ["verify-shell-opening", TOKEN]),
        ):
            with self.subTest(operation=operation):
                args = build_parser().parse_args(["feature", *arguments, "--document", CONTEXT["document_id"],
                    "--if-update-stamp", "12", "--lease", CONTEXT["lease_id"], "--json"])
                self.assertEqual(_typed_operation(args), (operation, parameters, True, *CONTEXT.values()))
                validate_operation_request(operation, parameters, **CONTEXT)
                def response(op, params, **kwargs):
                    self.assertEqual((op, params), (operation, parameters))
                    self.assertEqual({key: kwargs[key] for key in CONTEXT}, CONTEXT)
                    return dict(api_version="swcli/v1", success=True, request_id=kwargs["request_id"],
                                duration_ms=0, result=success(operation))
                with patch("swcli.sdk.client.call_daemon", side_effect=response) as sdk:
                    method = getattr(Client().feature, operation.split(".")[1].replace("-", "_"))
                    method(**parameters, **CONTEXT, request_id="t18-check")
                    sdk.assert_called_once()
                with patch("swcli.mcp.call_daemon", side_effect=response) as mcp:
                    reply = DaemonBridge(session_id="t18").call("execute", dict(operation=operation, parameters=parameters,
                        **CONTEXT, request_id="t18-check"))
                    mcp.assert_called_once()
                    self.assertEqual(reply["result"], success(operation))

    def test_passive_contract_returns_explicit_refusal_on_all_routes(self):
        from swcli.hosts.windows_shell_edits import inspect_shell
        params = dict(readback_reference=TOKEN)
        args = build_parser().parse_args(["feature", "inspect-shell", TOKEN, "--document", CONTEXT["document_id"],
                                        "--if-update-stamp", "12", "--lease", CONTEXT["lease_id"], "--json"])
        self.assertEqual(_typed_operation(args), (contract.INSPECT, params, True, *CONTEXT.values()))
        result = inspect_shell(app=None, document=None, **params)
        response = dict(api_version="swcli/v1", success=False, request_id="passive", duration_ms=0,
                        result=result, error=dict(code="ShellOpeningAccessRequired", message="requires rollback"))
        with patch("swcli.sdk.client.call_daemon", return_value=response):
            self.assertFalse(Client().feature.inspect_shell(**params, **CONTEXT, request_id="passive").ok)
        with patch("swcli.mcp.call_daemon", return_value=response):
            reply = DaemonBridge(session_id="t18").call("execute", dict(operation=contract.INSPECT,
                parameters=params, **CONTEXT, request_id="passive"))
            self.assertFalse(any(reply["result"]["mutation"].values()))
            self.assertEqual(reply["error"]["code"], "ShellOpeningAccessRequired")

    def test_fixed_target_refuses_bool_nonfinite_units_collisions_and_extra_fields(self):
        values = [True, "3", None, -1, 0, 2, 2.5, .003, 10, 15, 20, 9.99999, float("nan"), float("inf")]
        for value in values:
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_operation_request(contract.EDIT, dict(PARAMS, thickness_mm=value), **CONTEXT)
        for params in (dict(PARAMS, direction="outward"), dict(PARAMS, feature_id="Shell1"), dict(PARAMS, ticket=TOKEN)):
            with self.assertRaises(ValueError):
                validate_operation_request(contract.EDIT, params, **CONTEXT)

    def test_both_operations_require_exact_context(self):
        for operation, parameters in ((contract.EDIT, PARAMS), (contract.INSPECT, {"readback_reference": TOKEN}),
                                      (contract.VERIFY, {"readback_reference": TOKEN})):
            for key, value in (("document_id", "active"), ("document_id", None), ("expected_update_stamp", True),
                               ("expected_update_stamp", -1), ("lease_id", None), ("lease_id", "wrong")):
                with self.subTest(operation=operation, key=key, value=value), self.assertRaises(ValueError):
                    validate_operation_request(operation, parameters, **dict(CONTEXT, **{key: value}))

    def test_readback_token_is_strict_bounded_and_read_only(self):
        self.assertEqual(contract.decode_readback(TOKEN), (b"original-feature", b"original-opening", "Default"))
        for token in ("", TOKEN + "=", TOKEN.replace("shell-read-v1", "shell-read-v2"), "shell-read-v1.!!!!", "x" * 240001, True):
            with self.subTest(token=str(token)[:25]), self.assertRaises(ValueError):
                contract.decode_readback(token)
        with self.assertRaises(ValueError):
            contract.encode_readback(b"", b"o", "Default")
        with self.assertRaises(ValueError):
            validate_operation_request(contract.EDIT, dict(PARAMS, readback_reference=TOKEN), **CONTEXT)

    def test_success_schema_and_runtime_reject_fake_proof(self):
        for action in (contract.EDIT, contract.VERIFY):
            result = success(action)
            validate_operation_result(action, result)
            Draft202012Validator(OPERATION_CATALOG[action].result).validate(result)
            mutations = [
                ("native_acceptance", "passed"), ("cleanup_errors", [{"stage": "release", "error": "failed"}]),
                ("readback_reference", "bad"),
            ]
            for key, value in mutations:
                with self.subTest(action=action, key=key), self.assertRaises(OperationResultInvalid):
                    validate_operation_result(action, dict(result, **{key: value}))
            for field, value in (("opening_identity_verified", False), ("feature_identity_verified", False),
                                 ("multiple_thickness_faces", 1), ("thickness_mm", 2)):
                altered = deepcopy(result)
                altered["definition"][field] = value
                with self.assertRaises(OperationResultInvalid):
                    validate_operation_result(action, altered)
            for field, value in (("volume_mm3", 4512), ("wall_distances_mm", [3, 3, 3, 3, 2]),
                                 ("rim_loop_count", 1), ("body_check_faults", 1)):
                altered = deepcopy(result)
                altered["geometry"][field] = value
                with self.assertRaises(OperationResultInvalid):
                    validate_operation_result(action, altered)

    def test_explicit_result_rejects_stamp_or_state_drift(self):
        result = success(contract.VERIFY)
        for key, value in (("initial_stamp", 11), ("access_stamp", 14), ("final_stamp", 15),
                           ("model_sha256", "x"*64), ("read_only", False), ("release_completed", False),
                           ("document", dict(result["document"], update_stamp=15)),
                           ("document", dict(result["document"], modified=True)),
                           ("mutation", dict(result["mutation"], may_have_changed=False)),
                           ("mutation", dict(result["mutation"], staging_attempted=True))):
            with self.subTest(key=key), self.assertRaises(OperationResultInvalid):
                validate_operation_result(contract.VERIFY, dict(result, **{key: value}))

    def test_failure_keeps_first_error_and_requires_honest_mutation(self):
        result = success()
        result.update(ok=False, error={"type": "NativeFault", "message": "first fault"},
            cleanup_errors=[{"stage": "release", "error": "cleanup fault"}])
        validate_operation_result(contract.EDIT, result)
        for key in ("scope_attempted", "staging_attempted", "commit_attempted", "may_have_changed"):
            bad = deepcopy(result)
            bad["mutation"][key] = False
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(contract.EDIT, bad)


class ShellEditDaemonTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_fillet_operations.FilletOperationTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        f = self.fixture
        self.feature_id = f.documents.register_feature(f.entry, f.feature)
        self.lease = f.documents.acquire_lease(f.entry, session_id="writer", ttl_seconds=60)
        self.binding = ShellEditBinding(self.feature_id, f.feature, b"opening", "writer", self.lease["lease_id"], "Default", 12)
        f.entry.shell_edit_binding = self.binding
        self.host = patch("swcli.daemon.shell_edits.require_supported_shell_host").start()
        self.native = patch("swcli.hosts.windows_shell_edits.set_shell_thickness", side_effect=self.execute_native).start()

    def execute_native(self, **kwargs):
        kwargs["check_context"](12)
        kwargs["consume"]()
        result = success()
        result["feature_id"] = self.feature_id
        return result

    def call(self, **changes):
        f = self.fixture
        context = dict(documents=f.documents, document_id=f.entry.document_id, session_id="writer",
                       expected_update_stamp=12, lease_id=self.lease["lease_id"])
        context.update(changes)
        return execute_operation(f.app, contract.EDIT, dict(feature_id=self.feature_id, thickness_mm=3), **context)

    def read(self, operation, **changes):
        f = self.fixture
        context = dict(documents=f.documents, document_id=f.entry.document_id, session_id="writer",
                       expected_update_stamp=12, lease_id=self.lease["lease_id"])
        context.update(changes)
        return execute_operation(f.app, operation, {"readback_reference": TOKEN}, **context)

    def test_passive_is_zero_access_zero_activation(self):
        with patch("swcli.hosts.windows_shell_edits._read_definition") as access:
            result = self.read(contract.INSPECT)
        self.assertEqual(result["error"]["type"], "ShellOpeningAccessRequired")
        self.assertFalse(any(result["mutation"].values()))
        validate_operation_result(contract.INSPECT, result)
        self.fixture.activate.assert_not_called()
        access.assert_not_called()

    def test_verify_requires_live_context_and_retires_handles(self):
        f = self.fixture
        f.app.ActiveDoc = f.doc

        def verify(**kwargs):
            for stamp in (12, 13, 14):
                f.stamp = stamp
                kwargs["check_context"](stamp)
            result = success(contract.VERIFY)
            del result["document"]
            return result

        with patch("swcli.hosts.windows_shell_edits.verify_shell_opening", side_effect=verify) as adapter:
            with self.assertRaises(DocumentUpdateConflict):
                self.read(contract.VERIFY, expected_update_stamp=13)
            with self.assertRaises(DocumentLeaseConflict):
                self.read(contract.VERIFY, session_id="wrong")
            adapter.assert_not_called()
            result = self.read(contract.VERIFY)
        validate_operation_result(contract.VERIFY, result)
        self.assertIsNone(f.entry.shell_edit_binding)
        self.assertEqual(result["document"]["update_stamp"], 14)
        with self.assertRaises(EntityReferenceStale):
            f.entry.entities.resolve(f.token, kind="edge", configuration="Default", update_stamp=12)
        f.activate.assert_not_called()

    def test_verify_refuses_drift_during_final_document_description(self):
        f = self.fixture
        f.app.ActiveDoc = f.doc
        def verify(**kwargs):
            f.stamp = 15
            result = success(contract.VERIFY)
            del result["document"]
            return result
        with patch("swcli.hosts.windows_shell_edits.verify_shell_opening", side_effect=verify):
            result = self.read(contract.VERIFY)
        self.assertFalse(result["ok"])
        self.assertEqual(result["cleanup_errors"][0]["stage"], "describe-document")
        self.assertIsNone(f.entry.shell_edit_binding)
        validate_operation_result(contract.VERIFY, result)

    def test_binding_consumed_and_entity_scope_retired_without_rearming(self):
        result = self.call()
        validate_operation_result(contract.EDIT, result)
        self.assertTrue(self.binding.consumed)
        self.native.assert_called_once()
        self.assertIs(self.fixture.app.ActiveDoc, self.fixture.other)
        with self.assertRaises(ShellEditUnavailable):
            self.call()
        with self.assertRaises(EntityReferenceStale):
            self.fixture.entry.entities.resolve(self.fixture.token, kind="edge", configuration="Default", update_stamp=12)

    def test_missing_foreign_or_reopened_binding_refused_before_activation(self):
        for binding in (None, object(), ShellEditBinding("f-abcdef", self.fixture.feature, b"o", "writer", self.lease["lease_id"], "Default", 12)):
            self.fixture.entry.shell_edit_binding = binding
            with self.assertRaises(ShellEditUnavailable):
                self.call()
        self.native.assert_not_called()
        self.fixture.activate.assert_not_called()

    def test_stale_lease_session_configuration_and_host_prevent_adapter(self):
        with self.assertRaises(DocumentUpdateConflict):
            self.call(expected_update_stamp=13)
        with self.assertRaises(DocumentLeaseConflict):
            self.call(session_id="other")
        for key, value in (("update_stamp", 13), ("configuration", "Other"), ("session_id", "other"), ("lease_id", "l-000000000000")):
            original = getattr(self.binding, key)
            setattr(self.binding, key, value)
            with self.assertRaises(ShellEditUnavailable):
                self.call()
            setattr(self.binding, key, original)
        self.host.side_effect = RuntimeError("unsupported host")
        with self.assertRaisesRegex(RuntimeError, "unsupported host"):
            self.call()
        self.fixture.activate.assert_not_called()
        self.native.assert_not_called()

    def test_uncertain_adapter_exception_burns_binding(self):
        self.native.side_effect = RuntimeError("unknown native failure")
        with self.assertRaises(ShellEditUnavailable):
            self.call()
        self.assertTrue(self.binding.consumed)
        with self.assertRaises(ShellEditUnavailable):
            self.call()
        self.native.assert_called_once()

    def test_model_unchanged_preflight_failure_can_be_corrected_without_consumption(self):
        result = success()
        result.update(ok=False, mutation={key: False for key in contract.MUTATION},
                      error={"type": "SelectionNotEmpty", "message": "finish selection"})
        self.native.side_effect = lambda **kwargs: deepcopy(result)
        result = self.call()
        self.assertFalse(result["ok"])
        self.assertFalse(self.binding.consumed)
        self.fixture.entry.entities.resolve(self.fixture.token, kind="edge", configuration="Default", update_stamp=12)

    def test_late_scope_failure_burns_even_without_setter(self):
        result = success()
        result.update(ok=False, mutation={key: key in ("scope_attempted", "may_have_changed") for key in contract.MUTATION},
                      error={"type": "UnknownScope", "message": "access failed"})
        self.native.side_effect = lambda **kwargs: deepcopy(result)
        self.call()
        self.assertTrue(self.binding.consumed)
        with self.assertRaises(ShellEditUnavailable):
            self.call()


if __name__ == "__main__":
    unittest.main()
