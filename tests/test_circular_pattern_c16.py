"""Portable C16 product-contract and gate tests, never native evidence."""

from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
import math
from pathlib import Path
from runpy import run_path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from jsonschema import Draft202012Validator
from swcli import circular_pattern as contract
from swcli import cli
from swcli.daemon import operations
from swcli.hosts import windows_circular_patterns as native
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import OPERATION_SCHEMAS, validate_operation_request
from swcli.result_schemas import OperationResultInvalid, operation_result_schema, validate_operation_result
from swcli.sdk import Client, ProtocolError

OP = "feature.circular-pattern"
CONTEXT = dict(document_id="d-ab12cd", expected_update_stamp=12, lease_id="l-ab12cd34ef56")
PARAMS = dict(feature_id="f-ab12cd", entity_id="e-ab12cd", pitch_deg=25, total_instances=3)
CENTERS = {
    (25, 3): [[-25.227469622805, -4.645148296631624], [-21.298469127818947, -7.632275759742358], [-19, -12]],
    (30, 3): [[-27.0980762113533, -3.97372055837117], [-21.9737205583712, -6.90192378864668], [-19, -12]],
    (45, 2): [[-24.3431457505076, -5.10050506338834], [-19, -12]],
}
BAD_PAIRS = ((25, 2), (25, 4), (30, 2), (45, 3), (21, 4), (30, 4), (20, 4),
             (22.5, 4), (120, 3), (120, 4), (360, 2), (25.00001, 3), (-25, 3),
             (True, 3), (25, True), (25, 3.0), ("25", 3), (math.nan, 3), (math.inf, 3))


def success(pitch=25, count=3):
    return dict(ok=True, action=OP, **dict(PARAMS, pitch_deg=pitch, total_instances=count),
                feature=dict(feature_id="f-c12345", name="Pattern1", type="CirPattern"),
                mutation=dict(attempted=True, creation_returned=True, may_have_changed=True),
                verification=dict(passed=True, seed_matches=True, axis_matches=True, pitch_deg=pitch,
                                  total_instances=count, hole_centers_xy_mm=deepcopy(CENTERS[pitch, count])),
                rebuilt=True, diagnostics=dict(healthy=True, truncated=False, issue_count=0, issues=[],
                                                scanned_feature_count=5, limit=200),
                before_volume_mm3=18000 - 16 * math.pi, after_volume_mm3=18000 - count * 16 * math.pi,
                cleanup_errors=[])


def envelope(result, request_id="c16-request"):
    return dict(api_version="swcli/v1", success=True, request_id=request_id, duration_ms=1, result=result)


def argv(pitch=25, count=3):
    return ["feature", "circular-pattern", "f-ab12cd", "e-ab12cd", "--pitch-deg", str(pitch),
            "--total-instances", str(count), "--document", CONTEXT["document_id"],
            "--if-update-stamp", "12", "--lease", CONTEXT["lease_id"], "--json"]


class C16SchemaTests(unittest.TestCase):
    def test_all_three_pairs_share_count_without_schema_conflict(self):
        request = Draft202012Validator(OPERATION_SCHEMAS[OP])
        result = Draft202012Validator(operation_result_schema(OP))
        Draft202012Validator.check_schema(result.schema)
        for pitch, count in CENTERS:
            with self.subTest(pitch=pitch, count=count):
                params = dict(PARAMS, pitch_deg=pitch, total_instances=count)
                request.validate(params)
                validate_operation_request(OP, params, **CONTEXT)
                result.validate(success(pitch, count))
                validate_operation_result(OP, success(pitch, count))
        self.assertEqual(set(contract.CIRCULAR_PATTERN_PAIRS), set(CENTERS))

    def test_exact_pair_cartesian_product_is_not_opened(self):
        schema = Draft202012Validator(OPERATION_SCHEMAS[OP])
        for pitch in (21, 25, 30, 45, 120, 360):
            for count in (2, 3, 4):
                params = dict(PARAMS, pitch_deg=pitch, total_instances=count)
                self.assertEqual(schema.is_valid(params), (pitch, count) in CENTERS)

    def test_bad_pairs_types_modes_and_missing_context_are_refused(self):
        for pitch, count in BAD_PAIRS:
            with self.subTest(pitch=pitch, count=count), self.assertRaises(ValueError):
                validate_operation_request(OP, dict(PARAMS, pitch_deg=pitch, total_instances=count), **CONTEXT)
        for extra in (dict(equal_spacing=True), dict(reverse_direction=True), dict(direction2=True),
                      dict(skipped_instances=[1]), dict(feature_id="e-ab12cd"), dict(entity_id="f-ab12cd")):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                validate_operation_request(OP, dict(PARAMS, **extra), **CONTEXT)
        for key in CONTEXT:
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_operation_request(OP, PARAMS, **dict(CONTEXT, **{key: None}))

    def test_partial_failure_remains_valid_and_preserves_first_error(self):
        failure = dict(ok=False, action=OP, error=dict(type="NativeFailure", message="first error"),
                       mutation=dict(attempted=True, creation_returned=True, may_have_changed=True),
                       cleanup_errors=[dict(stage="ReleaseSelectionAccess", error="second error")])
        for extra in ({}, dict(total_instances=3), dict(pitch_deg=25),
                      dict(pitch_deg=25, total_instances=3), dict(feature=success()["feature"])):
            with self.subTest(extra=extra):
                validate_operation_result(OP, dict(failure, **extra))
        for extra in (dict(pitch_deg=25, total_instances=2),
                      dict(pitch_deg=30, verification=success()["verification"])):
            with self.subTest(extra=extra), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(failure, **extra))

    def test_same_count_proof_cannot_lie_about_pitch_or_centers(self):
        for change in (dict(pitch_deg=30), dict(total_instances=2),
                       dict(verification=success(30, 3)["verification"]),
                       dict(verification=success(45, 2)["verification"]),
                       dict(feature_id="f-c12345"), dict(after_volume_mm3=18000),
                       dict(before_volume_mm3=18000), dict(rebuilt=False),
                       dict(cleanup_errors=[dict(stage="release", error="failed")])):
            with self.subTest(change=change), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(success(), **change))

    def test_center_multiset_has_exact_cardinality_dimensions_and_coordinates(self):
        centers = CENTERS[25, 3]
        for points in (centers[:2], centers + [centers[0]], [centers[0], centers[0], centers[2]],
                       CENTERS[30, 3], [[*p, 0] for p in centers], [[p[0]] for p in centers],
                       [[p[0], -30 - p[1]] for p in centers],
                       [[math.nan, p[1]] for p in centers], [[math.inf, p[1]] for p in centers]):
            bad = success()
            bad["verification"]["hole_centers_xy_mm"] = points
            with self.subTest(points=points), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, bad)
        reordered = success()
        reordered["verification"]["hole_centers_xy_mm"].reverse()
        validate_operation_result(OP, reordered)
        # The helper itself must not silently zip away missing/extra coordinates.
        for points in (centers[:2], centers + [centers[0]], [[*p, 0] for p in centers]):
            bad = success()
            bad["verification"]["hole_centers_xy_mm"] = points
            with self.assertRaises(ValueError):
                contract.validate_success(bad)

    def test_public_discovery_states_candidate_boundary(self):
        self.assertIn("25 degrees", OPERATION_SCHEMAS[OP]["description"])
        self.assertIn("pending Windows native acceptance", operation_result_schema(OP)["description"])
        self.assertIn("25 degrees", Client().feature.circular_pattern.__doc__)
        output = io.StringIO()
        with redirect_stdout(output), self.assertRaises(SystemExit) as exit:
            cli.build_parser().parse_args(["feature", "circular-pattern", "--help"])
        self.assertEqual(exit.exception.code, 0)
        self.assertIn("25/3", output.getvalue())


class C16PublicRoutesTests(unittest.TestCase):
    def test_actual_loopback_cli_sdk_mcp_reject_before_fake_worker(self):
        # Real transport and server validation; the worker is a Mock, never CAD.
        import threading
        from swcli.daemon.server import SwclidServer

        manager = Mock()
        manager.call.side_effect = lambda req: envelope(
            success(req["parameters"]["pitch_deg"], req["parameters"]["total_instances"]), req["request_id"])
        with SwclidServer(("127.0.0.1", 0), manager) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            endpoint = "%s:%s" % server.server_address
            try:
                for pitch, count in CENTERS:
                    params = dict(PARAMS, pitch_deg=pitch, total_instances=count)
                    with redirect_stdout(io.StringIO()):
                        self.assertEqual(cli.main(["--endpoint", endpoint, *argv(pitch, count)]), 0)
                    self.assertTrue(Client(endpoint=endpoint).feature.circular_pattern(**params, **CONTEXT).ok)
                    response = DaemonBridge(endpoint=endpoint).call("execute", dict(
                        operation=OP, parameters=params, **CONTEXT))
                    self.assertEqual(response["result"], success(pitch, count))
                self.assertEqual(manager.call.call_count, 9)
                manager.reset_mock()
                for pitch, count in ((25, 2), (25, 4), (30, 2), (45, 3), (21, 4), (120, 4)):
                    output = io.StringIO()
                    with redirect_stdout(output):
                        self.assertNotEqual(cli.main(["--endpoint", endpoint, *argv(pitch, count)]), 0)
                    self.assertEqual(json.loads(output.getvalue())["error"]["type"], "ValueError")
                    response = DaemonBridge(endpoint=endpoint).call("execute", dict(operation=OP,
                        parameters=dict(PARAMS, pitch_deg=pitch, total_instances=count), **CONTEXT))
                    self.assertFalse(response["success"])
                    self.assertEqual(response["error"]["code"], "ValueError")
                manager.call.assert_not_called()
            finally:
                server.shutdown()
                thread.join(timeout=5)
                self.assertFalse(thread.is_alive())

    def test_cli_sdk_mcp_preserve_every_pair_and_context(self):
        for pitch, count in CENTERS:
            params = dict(PARAMS, pitch_deg=pitch, total_instances=count)
            raw = envelope(success(pitch, count))
            with self.subTest(route="cli", pitch=pitch):
                self.assertEqual(cli._typed_operation(cli.build_parser().parse_args(argv(pitch, count))),
                                 (OP, params, True, *CONTEXT.values()))
                output = io.StringIO()
                with patch("swcli.cli.call_daemon", return_value=raw) as wire, redirect_stdout(output):
                    self.assertEqual(cli.main(["--request-id", "c16-request", *argv(pitch, count)]), 0)
                self.assertEqual(json.loads(output.getvalue())["verification"], raw["result"]["verification"])
                self.assertEqual(wire.call_args.args[:2], (OP, params))
            with self.subTest(route="sdk", pitch=pitch), patch("swcli.sdk.client.call_daemon", return_value=raw) as wire:
                response = Client(session_id="c16").feature.circular_pattern(**params, **CONTEXT, request_id="c16-request")
                self.assertTrue(response.ok)
                self.assertEqual(response.result, raw["result"])
                self.assertEqual(wire.call_args.args[:2], (OP, params))
                for key, value in CONTEXT.items():
                    self.assertEqual(wire.call_args.kwargs[key], value)
            with self.subTest(route="mcp", pitch=pitch), patch("swcli.mcp.call_daemon", return_value=raw) as wire:
                response = DaemonBridge(session_id="c16").call("execute", dict(
                    operation=OP, parameters=params, **CONTEXT, request_id="c16-request"))
                self.assertEqual(response, raw)
                self.assertEqual(wire.call_args.args[:2], (OP, params))
                for key, value in CONTEXT.items():
                    self.assertEqual(wire.call_args.kwargs[key], value)

    def test_sdk_invalid_inputs_never_submit(self):
        with patch("swcli.sdk.client.call_daemon") as wire:
            for pitch, count in BAD_PAIRS:
                with self.subTest(pitch=pitch, count=count), self.assertRaises(ValueError):
                    Client().feature.circular_pattern(**dict(PARAMS, pitch_deg=pitch, total_instances=count), **CONTEXT)
            wire.assert_not_called()

    def test_sdk_stale_error_partial_failure_and_malformed_receipt_never_retry(self):
        partial = success()
        partial.update(ok=False, error=dict(type="NativeFailure", message="first"),
                       cleanup_errors=[dict(stage="release", error="second")])
        for raw in (envelope(partial), dict(api_version="swcli/v1", success=False,
                    request_id="c16-request", duration_ms=1,
                    error=dict(code="DocumentUpdateConflict", message="stale"))):
            with patch("swcli.sdk.client.call_daemon", return_value=raw) as wire:
                response = Client().feature.circular_pattern(**PARAMS, **CONTEXT, request_id="c16-request")
                self.assertFalse(response.ok)
                self.assertEqual(response.raw, raw)
                wire.assert_called_once()
        bad = success()
        bad["verification"] = success(30, 3)["verification"]
        with patch("swcli.sdk.client.call_daemon", return_value=envelope(bad)) as wire:
            with self.assertRaises(ProtocolError):
                Client().feature.circular_pattern(**PARAMS, **CONTEXT, request_id="c16-request")
            wire.assert_called_once()

    def test_daemon_adapter_forwards_candidate_without_substitution(self):
        context = Mock()
        context.documents.resolve_feature.return_value = "exact-seed"
        def execute(context, values, operation, fields, create):
            return create(app=1, document=2, binding=3, **{key: values[key] for key in fields})
        with patch.object(operations, "_create_entity_feature", execute), \
                patch.object(native, "create_circular_pattern") as create:
            operations.feature_circular_pattern(context, PARAMS)
        create.assert_called_once_with(app=1, document=2, binding=3, seed="exact-seed", pitch_deg=25, total_instances=3)


class C16NativeGuardTests(unittest.TestCase):
    def test_unknown_pairs_refuse_before_state_or_host_access_on_both_entries(self):
        with patch("swcli.hosts.windows_feature_inspection._state") as state, \
                patch("swcli.hosts.windows_fillets._supported_chamfer_host") as host:
            for pitch, count in BAD_PAIRS:
                with self.subTest(pitch=pitch, count=count):
                    result, feature = native.create_circular_pattern(app=object(), document=object(),
                        binding=object(), seed=object(), pitch_deg=pitch, total_instances=count)
                    self.assertFalse(result["ok"])
                    self.assertIsNone(feature)
                    self.assertEqual(result["mutation"], dict(attempted=False, creation_returned=False, may_have_changed=False))
                    with self.assertRaises(ValueError):
                        native.create_fixture_pattern(None, None, None, 5, {}, pitch_deg=pitch, total_instances=count)
            state.assert_not_called()
            host.assert_not_called()

    def test_candidate_geometry_rejects_legacy_same_volume_and_duplicate(self):
        from test_circular_pattern import hole
        for pitch, count in CENTERS:
            observed = native.verify_fixture_geometry([hole(*point) for point in CENTERS[pitch, count]],
                                                     18000 - count * 16 * math.pi, count, pitch_deg=pitch)
            self.assertEqual(observed, [tuple(point) for point in CENTERS[pitch, count]])
        for points in (CENTERS[30, 3], [CENTERS[25, 3][0]] * 3, CENTERS[25, 3][:2]):
            with self.assertRaises(RuntimeError):
                native.verify_fixture_geometry([hole(*point) for point in points], 18000 - 48 * math.pi, 3, pitch_deg=25)

    def test_definition_readback_refuses_unknown_modes_and_releases_access(self):
        seed, axis = object(), object()
        for drift in ({}, dict(Spacing=math.radians(30)), dict(TotalInstances=2),
                      dict(EqualSpacing=True), dict(Direction2=True), dict(BodyPattern=True),
                      dict(GeometryPattern=True), dict(InstancesToVary=True), dict(VarySketch=True),
                      dict(ReverseDirection=True), dict(PatternFeatureArray=[object()]),
                      dict(Axis=object()), dict(GetSkippedItemCount=1), dict(GetPatternFeatureCount=True),
                      dict(GetPatternFaceCount=False), dict(GetPatternBodyCount=0.0)):
            data = SimpleNamespace(**dict(native._settings(False, 25, 3),
                PatternFeatureArray=[seed], Axis=axis, GetAxisType=1, GetPatternFeatureCount=1,
                GetPatternFaceCount=0, GetPatternBodyCount=0, GetSkippedItemCount=0,
                AccessSelections=Mock(return_value=True), ReleaseSelectionAccess=Mock()))
            for key, value in drift.items():
                setattr(data, key, value)
            with patch("swcli.hosts.windows_fillets._null_dispatch", return_value=None), \
                    patch("swcli.hosts.windows_entity_references.resolve_verified_reference", return_value=axis), \
                    patch.object(native, "_same", side_effect=lambda app, a, b: a is b):
                args = (None, SimpleNamespace(Extension=object()), SimpleNamespace(GetDefinition=data),
                        seed, SimpleNamespace(reference="axis"), False)
                if drift:
                    with self.subTest(drift=drift), self.assertRaises(RuntimeError):
                        native.observe_fixture_pattern(*args, pitch_deg=25, total_instances=3)
                else:
                    proof = native.observe_fixture_pattern(*args, pitch_deg=25, total_instances=3)
                    self.assertEqual(proof["settings"]["Spacing"], math.radians(25))
                data.ReleaseSelectionAccess.assert_called_once()


class C16GateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gate = run_path(str(Path(__file__).resolve().parents[1] / "scripts/ci/verify-circular-pattern-c16.py"))

    def test_all_routes_and_fixtures_use_exact_constants_and_negative_controls(self):
        for route in ("cli", "sdk", "mcp"):
            for name, (pitch, count, centers) in self.gate["FIXTURES"].items():
                gate = self.gate["factory"](route, name, "b" * 40)
                self.assertEqual((gate.pitch, gate.total_instances), (pitch, count))
                for actual, expected in zip(centers, CENTERS[pitch, count]):
                    self.assertLess(math.dist(actual, expected), 1e-10)
                self.assertIn((21, 4), gate.negative_pairs)
                self.assertIn((25, 2), gate.negative_pairs)
                instance = object.__new__(gate)
                instance.record = {}
                instance.mark_scope()
                self.assertFalse(instance.record["full_native_acceptance"])
                self.assertEqual(len(instance.record["evidence_limits"]), 4)

    def test_gate_calls_typed_sdk_and_mcp_with_context_and_replay(self):
        for route, transport in (("sdk", "swcli.sdk.client.call_daemon"), ("mcp", "swcli.mcp.call_daemon")):
            gate = self.gate["factory"](route, "25x3", "b" * 40)
            instance = object.__new__(gate)
            instance.endpoint, instance.session, instance.request_timeout_seconds = "127.0.0.1:18495", "c16", 120
            instance.record = {"events": [], "cleanup_errors": []}
            instance.checkpoint = Mock()
            request_args = tuple(argv()[:8]) + ("--if-update-stamp", "12")
            raw = dict(envelope(success()), replayed=True)
            with self.subTest(route=route), patch(transport, return_value=raw) as wire:
                result = instance.command(*request_args, document=CONTEXT["document_id"],
                                          lease=CONTEXT["lease_id"], request_id="c16-request")
                self.assertEqual(result, success())
                self.assertTrue(instance.record["events"][-1]["result"]["replayed"])
                self.assertEqual(instance.record["events"][-1]["raw_reply"], raw)
                self.assertEqual(wire.call_args.args[:2], (OP, PARAMS))
                for key, value in CONTEXT.items():
                    self.assertEqual(wire.call_args.kwargs[key], value)

    def test_reader_requires_matching_completed_writer(self):
        receipt = dict(route="sdk", fixture="25x3", source_head="b" * 40, success=True, cleanup_errors=[])
        opts = dict(route="sdk", fixture="25x3", source_head="b" * 40)
        self.gate["check_writer"](receipt, **opts)
        for patch_fields in (dict(route="cli"), dict(fixture="30x3"), dict(source_head="c" * 40),
                             dict(success=False), dict(cleanup_errors=["failed"])):
            with self.subTest(patch_fields=patch_fields), self.assertRaises(RuntimeError):
                self.gate["check_writer"](dict(receipt, **patch_fields), **opts)

    def test_transport_refusal_keeps_zero_write_and_stamp(self):
        normalize = self.gate["present_reply"]
        result = success()
        result.update(ok=False, error=dict(type="RuntimeError", message="exact sole Cut required"),
                      mutation=dict(attempted=False, creation_returned=False, may_have_changed=False))
        raw = dict(success=False, error=dict(code="RuntimeError", message="exact sole Cut required"), result=result)
        self.assertEqual(normalize(raw), result)
        with self.assertRaises(RuntimeError):
            normalize(dict(raw, result=success()))
        with self.assertRaises(RuntimeError):
            normalize(dict(raw, error=dict(code="Other", message="different")))

    def test_gate_preserves_replay_partial_failure_and_rejects_wrong_schema(self):
        normalize = self.gate["present_reply"]
        result = success()
        self.assertTrue(normalize(dict(envelope(result), replayed=True))["replayed"])
        result.update(ok=False, error=dict(type="NativeFailure", message="first"))
        self.assertEqual(normalize(envelope(result)), result)
        bad = success()
        bad["verification"] = success(30, 3)["verification"]
        with self.assertRaises(OperationResultInvalid):
            normalize(envelope(bad))
        with self.assertRaises(SystemExit):
            self.gate["main"](["--route", "cli", "--fixture", "21x4", "--source-head", "b" * 40])


if __name__ == "__main__":
    unittest.main()
