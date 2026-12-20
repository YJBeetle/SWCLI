from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from unittest import mock

from swcli.assembly_motion import scan
from swcli.assembly_motion_contract import NAMED
from swcli.cli import _print_action_result, _typed_operation, build_parser
from swcli.daemon.operations import DocumentUpdateConflict, execute_operation
from swcli.hosts.windows_assembly_pose import _ANCHOR, _START
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client
import test_edge_operations
from test_multibody_references import MultibodyFixture

OP = "assembly.scan-solids"


class ScanSolidsApiTests(MultibodyFixture):
    def setUp(self):
        super().setUp()
        self.foreground.GetType = lambda: 2
        assembly = self.registry.register(self.foreground)
        self.moving_doc = test_edge_operations.EdgeOperationTests.document("Moving")
        self.moving_doc.GetPathName = lambda: r"C:\models\moving.SLDPRT"
        self.app.GetDocuments = lambda: (self.doc, self.foreground, self.moving_doc)
        moving = self.registry.register(self.moving_doc)
        self.context = dict(document_id=assembly.document_id, expected_update_stamp=12)
        self.parameters = dict(
            part_document_id=self.entry.document_id, part_update_stamp=12,
            moving_part_document_id=moving.document_id, moving_part_update_stamp=12,
            fixed_component="固定件-1", moving_component="转子-2",
            rotation_axis=[0, 1, 0], pivot_mm=[-2, 0, 17], phase_deg=15,
            angles_deg=[0, 1, 2], transition_divisions=2,
        )
        self.report = dict(
            scan([0, 1, 2], lambda angle: [2.] if angle == 1 else [],
                 volume_limit_mm3=3., transition_divisions=2),
            source_volumes_mm3=[9., 3.],
            placements=[
                dict(name=name, configuration=configuration, transform=list(transform),
                     reference_sha256=digit * 64)
                for name, configuration, transform, digit in (
                    ("固定件-1", "Default", _ANCHOR, "a"),
                    ("转子-2", "Other", _START, "b"),
                )
            ],
        )
        self.host = self.start_patch("windows_assembly_motion.scan_solids", return_value=self.report)

    def run_scan(self, **context):
        result = execute_operation(self.app, OP, self.parameters, documents=self.registry,
                                   session_id="reader", **dict(self.context, **context))
        validate_operation_result(OP, result)
        return result

    def test_dispatches_to_solid_host_with_both_bound_sources(self):
        result = self.run_scan()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["profile"], "named-solid-pair")
        self.assertEqual(result["source_volumes_mm3"], [9., 3.])
        self.assertEqual(result["placements"], self.report["placements"])
        self.assertEqual(result["moving_part_document_id"], self.parameters["moving_part_document_id"])
        self.host.assert_called_once()
        self.assertEqual(self.host.call_args.args, (self.app, self.foreground, self.doc, [0, 1, 2]))
        for name, value in (
            ("stamp", 12), ("part_stamp", 12), ("moving_stamp", 12),
            ("fixed_component", "固定件-1"), ("moving_component", "转子-2"),
            ("rotation_axis", [0, 1, 0]), ("pivot_mm", [-2, 0, 17]), ("phase_deg", 15),
        ):
            self.assertEqual(self.host.call_args.kwargs[name], value, name)
        self.assertIs(self.host.call_args.kwargs["moving_part"], self.moving_doc)
        self.app.ActivateDoc3.assert_not_called()

    def test_incomplete_or_invalid_requests_are_rejected(self):
        validate_operation_request(OP, self.parameters, **self.context)
        for name in (
            "part_document_id", "part_update_stamp", "moving_part_document_id",
            "moving_part_update_stamp", "fixed_component", "moving_component",
            "rotation_axis", "pivot_mm",
        ):
            with self.subTest(missing=name), self.assertRaises(ValueError):
                validate_operation_request(
                    OP, {key: value for key, value in self.parameters.items() if key != name},
                    **self.context,
                )
        for override in (
            dict(moving_part_document_id=self.entry.document_id),
            dict(moving_part_document_id=self.context["document_id"]),
            dict(moving_part_update_stamp=True), dict(part_update_stamp=-1),
            dict(moving_component=self.parameters["fixed_component"]),
            dict(rotation_axis=[0, 0, 0]), dict(pivot_mm=[0, 1]),
            dict(measure_gap=True), dict(measure_gap=False),
        ):
            with self.subTest(override=override), self.assertRaises(ValueError):
                validate_operation_request(OP, dict(self.parameters, **override), **self.context)
        with self.assertRaises(DocumentUpdateConflict):
            self.run_scan(expected_update_stamp=11)
        self.host.assert_not_called()

    def test_native_failure_does_not_report_a_partial_success(self):
        self.host.side_effect = RuntimeError("moving part stamp changed")
        result = self.run_scan()
        self.assertFalse(result["ok"])
        self.assertIn("moving part stamp", result["error"]["message"])
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, dict(result, samples=self.report["samples"]))

    def test_receipt_requires_valid_volume_bounds_and_placements(self):
        result = self.run_scan()
        for name in ("placements", "source_volumes_mm3"):
            with self.subTest(missing=name), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, {key: value for key, value in result.items() if key != name})
        for volumes in ([9.], [9., 3., 4.], [9., 0.], [-9., 3.], [True, 3.],
                        [9., float("inf")], [float("nan"), 3.], [1., 9.], [9., 1.]):
            with self.subTest(volumes=volumes), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(result, source_volumes_mm3=volumes))
        corrupted = deepcopy(result)
        corrupted["placements"][1]["name"] = result["placements"][0]["name"]
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, corrupted)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, dict(result, profile=NAMED))

    def test_cli_forwards_both_sources_and_pose(self):
        args = [
            "assembly", "scan-solids", "--document", self.context["document_id"],
            "--if-update-stamp", "12", "--part-document", self.parameters["part_document_id"],
            "--part-update-stamp", "12", "--moving-part-document", self.parameters["moving_part_document_id"],
            "--moving-part-update-stamp", "12", "--fixed-component", "固定件-1",
            "--moving-component", "转子-2", "--rotation-axis", "[0,1,0]", "--pivot-mm", "[-2,0,17]",
            "--phase-deg", "15", "--angles-deg", "[0,1,2]", "--transition-divisions", "2", "--json",
        ]
        self.assertEqual(_typed_operation(build_parser().parse_args(args)),
                         (OP, self.parameters, True, *self.context.values(), None))
        with redirect_stdout(StringIO()) as output:
            _print_action_result(self.run_scan(), False)
        self.assertIn("peak (mm^3): 2.0 at (deg): 1", output.getvalue())

    def test_sdk_and_mcp_forward_both_sources_and_pose(self):
        response = dict(api_version="swcli/v1", request_id="scan", duration_ms=1, success=True,
                        result=self.run_scan())
        with mock.patch("swcli.sdk.client.call_daemon", return_value=response) as sdk, \
             mock.patch("swcli.mcp.call_daemon", return_value=response) as mcp:
            Client(session_id="reader").assembly.scan_solids(**self.parameters, **self.context,
                                                            request_id="scan")
            DaemonBridge(session_id="reader").call(
                "execute", dict(operation=OP, parameters=self.parameters, request_id="scan", **self.context),
            )
        for transport in (sdk, mcp):
            self.assertEqual(transport.call_args.args, (OP, self.parameters))
            for key, value in self.context.items():
                self.assertEqual(transport.call_args.kwargs[key], value)

    def gears(self):
        for key in ("rotation_axis", "pivot_mm", "phase_deg"):
            self.parameters.pop(key)
        self.parameters.update(
            driver_gear=dict(teeth=20, axis=[0, 0, 1], pivot_mm=[-3, 0, 3], phase_deg=10),
            follower_gear=dict(teeth=30, axis=[1, 0, 0], pivot_mm=[0, 0, 4], phase_deg=120))
        angles = [row["angle_deg"] for row in self.report["samples"]]
        self.report.update(
            gear_motion=dict(driver_teeth=20, follower_teeth=30, rotation_axis=[0, 0, 1],
                             pivot_mm=[-3, 0, 28], phase_deg=10,
                             follower=dict(follower_axis=[1, 0, 0], follower_ratio=-2/3,
                                           follower_pivot_mm=[0, 0, -1], follower_phase_deg=120)),
            driver_angles_deg=[10+a for a in angles], follower_angles_deg=[120-a*2/3 for a in angles])
        return self.start_patch("windows_assembly_motion.scan_gear_pair", return_value=self.report)

    def test_gear_dispatch_and_receipt(self):
        from swcli.gear_motion import LocalGear
        scanner = self.gears()
        result = self.run_scan()
        self.assertTrue(result["ok"], result)
        self.host.assert_not_called()
        scanner.assert_called_once()
        self.assertEqual(scanner.call_args.kwargs["driver"], LocalGear(**self.parameters["driver_gear"]))
        self.assertEqual(scanner.call_args.kwargs["follower"], LocalGear(**self.parameters["follower_gear"]))
        self.assertEqual(result["driver_angles_deg"], [10, 10.5, 11, 11.5, 12])
        self.assertEqual(result["follower_ratio"], -2/3)
        for key, value in (("rotation_axis", [1, 0, 0]), ("pivot_mm", [-3, 0, 3]),
                           ("follower_pivot_mm", [0, 0, 4]), ("phase_deg", 0), ("follower_phase_deg", 10),
                           ("follower_ratio", -1), ("follower_axis", [0, 0, 1]), ("driver_angles_deg", [10]),
                           ("follower_angles_deg", [120]), ("driver_gear", dict(result["driver_gear"], teeth=21))):
            with self.subTest(key=key), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(result, **{key: value}))
        for key in ("driver_gear", "follower_gear", "driver_angles_deg", "follower_angles_deg", "follower_ratio"):
            with self.subTest(missing=key), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, {k: v for k, v in result.items() if k != key})
        bad = deepcopy(result)
        bad["placements"][0]["transform"][10] += .001
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, bad)
        scanner.side_effect = ValueError("gear axes do not intersect")
        refusal = self.run_scan()
        self.assertFalse(refusal["ok"])
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, dict(refusal, driver_gear=self.parameters["driver_gear"]))

    def test_exclusive_modes_and_complete_gears(self):
        from jsonschema import Draft202012Validator
        from swcli.operation_schemas import OPERATION_SCHEMAS
        validator = Draft202012Validator(OPERATION_SCHEMAS[OP])
        validator.validate(self.parameters)
        old = dict(self.parameters, follower_axis=[0, 1, 0], follower_pivot_mm=[0, 0, 0],
                   follower_phase_deg=0, follower_ratio=-1)
        self.gears()
        validator.validate(self.parameters)
        for key in ("rotation_axis", "phase_deg", "pivot_mm", "follower_axis", "follower_pivot_mm",
                    "follower_phase_deg", "follower_ratio"):
            bad = dict(self.parameters, **{key: old[key]})
            self.assertFalse(validator.is_valid(bad))
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_operation_request(OP, bad, **self.context)
        for keys in [("driver_gear",), ("follower_gear",), ("driver_gear", "follower_gear")]:
            bad = {k: v for k, v in self.parameters.items() if k not in keys}
            self.assertFalse(validator.is_valid(bad))
            with self.assertRaises(ValueError):
                validate_operation_request(OP, bad, **self.context)
        for fields in (dict(teeth=True), dict(teeth=0), dict(axis=[1, 1, 1]), dict(phase_deg=float("nan")),
                       dict(extra=0), dict(pivot_mm=[0, 0, 1001])):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                validate_operation_request(OP, dict(self.parameters, driver_gear=dict(
                    self.parameters["driver_gear"], **fields)), **self.context)

    def test_clients_bind_gear_pair_to_request(self):
        import json
        from swcli.cli import main
        from swcli.sdk import ProtocolError
        self.gears()
        args = [
            "assembly", "scan-solids", "--document", self.context["document_id"],
            "--if-update-stamp", "12", "--part-document", self.parameters["part_document_id"],
            "--part-update-stamp", "12", "--moving-part-document", self.parameters["moving_part_document_id"],
            "--moving-part-update-stamp", "12", "--fixed-component", "固定件-1", "--moving-component", "转子-2",
            "--driver-gear", json.dumps(self.parameters["driver_gear"]),
            "--follower-gear", json.dumps(self.parameters["follower_gear"]),
            "--angles-deg", "[0,1,2]", "--transition-divisions", "2", "--json",
        ]
        parser = build_parser()
        self.assertEqual(_typed_operation(parser.parse_args(args)),
                         (OP, self.parameters, True, *self.context.values(), None))
        with self.assertRaises(ValueError):
            _typed_operation(parser.parse_args(args + ["--phase-deg", "0"]))
        result = self.run_scan()
        response = dict(api_version="swcli/v1", request_id="scan", duration_ms=1, success=True, result=result)
        with mock.patch("swcli.sdk.client.call_daemon", return_value=response) as sdk, \
             mock.patch("swcli.mcp.call_daemon", return_value=response) as mcp:
            client = Client(session_id="reader")
            bridge = DaemonBridge(session_id="reader")
            arguments = dict(operation=OP, parameters=self.parameters, request_id="scan", **self.context)
            self.assertEqual(client.assembly.scan_solids(**self.parameters, **self.context,
                                                        request_id="scan").require_result(), result)
            self.assertTrue(bridge.call("execute", arguments)["success"])
            for transport in (sdk, mcp):
                self.assertEqual(transport.call_args.args, (OP, self.parameters))
            argv = ["--session", "reader", "--request-id", "scan", *args]
            with mock.patch("swcli.cli.call_daemon", return_value=response), redirect_stdout(StringIO()) as out:
                self.assertEqual(main(argv), 0)
                self.assertEqual(json.loads(out.getvalue())["driver_angles_deg"], result["driver_angles_deg"])
            # A different pair with identical ratio and poses is internally consistent.
            bad = deepcopy(result)
            bad["driver_gear"]["teeth"], bad["follower_gear"]["teeth"] = 40, 60
            validate_operation_result(OP, bad)
            for replacement in (bad, dict(result, moving_part_update_stamp=13),
                                dict(result, session_id="other"), dict(result, part_update_stamp=10)):
                response["result"] = replacement
                with self.assertRaises(ProtocolError):
                    client.assembly.scan_solids(**self.parameters, **self.context, request_id="scan")
                self.assertFalse(bridge.call("execute", arguments)["success"])
            with mock.patch("swcli.cli.call_daemon", return_value=dict(response, result=bad)), \
                 redirect_stdout(StringIO()) as out:
                self.assertEqual(main(argv), 1)
                self.assertEqual(json.loads(out.getvalue())["error"]["type"], "ProtocolError")

    def test_bound_failure_and_legacy_defaults(self):
        from swcli.assembly_motion_contract import validate_reply
        self.parameters.pop("phase_deg")
        self.parameters.pop("transition_divisions")
        self.report.update(scan([0, 1, 2], lambda a: [], volume_limit_mm3=3.))
        request = dict(request_id="scan", parameters=self.parameters, session_id="reader", **self.context)
        response = dict(api_version="swcli/v1", duration_ms=1, request_id="scan",
                        success=True, result=self.run_scan())
        validate_reply(OP, response, request)
        with self.assertRaises(ValueError):
            validate_reply(OP, response, dict(request, expected_update_stamp=13))
        with self.assertRaises(ValueError):
            validate_reply(OP, response, dict(request, request_id="other"))
        self.host.side_effect = ValueError("stale input")
        failure = self.run_scan()
        response.update(result=failure, success=False,
                        error=dict(code=failure["error"]["type"], message=failure["error"]["message"]))
        validate_reply(OP, response, request)
        response["error"]["message"] = "foreign failure"
        with self.assertRaises(ValueError):
            validate_reply(OP, response, request)

    def adaptive(self):
        scanner = self.gears()
        self.parameters.pop("transition_divisions")
        self.parameters.update(angles_deg=[-9, 9], adaptive_depth=4, follower_offset_mm=1.79)
        self.report.update(scan([-9, 9], lambda a: [1.] if abs(a) < 2.5 else [],
                                volume_limit_mm3=3, adaptive_depth=4))
        angles = [r["angle_deg"] for r in self.report["samples"]]
        self.report.update(follower_offset_mm=1.79, driver_angles_deg=[10+a for a in angles],
                           follower_angles_deg=[120-a*2/3 for a in angles])
        return scanner

    def test_adaptive_dispatch_and_replay(self):
        scanner = self.adaptive()
        result = self.run_scan()
        self.assertTrue(result["ok"], result)
        self.assertEqual(scanner.call_args.kwargs["adaptive_depth"], 4)
        self.assertEqual(scanner.call_args.kwargs["follower_offset_mm"], 1.79)
        self.assertNotIn("observe_gap", scanner.call_args.kwargs)
        self.assertEqual(result["hit_runs"][0]["entry_deg"], [-2.8125, -2.25])
        self.assertEqual(result["hit_runs"][0]["exit_deg"], [2.25, 2.8125])
        self.assertEqual(result["midpoint_probe_count"], 1)
        self.assertIs(result["continuous_clearance_verified"], False)
        for key, value in (("adaptive_depth", 3), ("transition_divisions", 2), ("midpoint_probe_count", 2),
                           ("continuous_clearance_verified", True), ("added_sample_count", 8),
                           ("samples", result["samples"][1:]), ("samples", result["samples"][::-1]),
                           ("follower_offset_mm", float("nan"))):
            with self.subTest(key=key), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(result, **{key: value}))
        for key in ("adaptive_depth", "midpoint_probe_count", "continuous_clearance_verified"):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, {k: v for k, v in result.items() if k != key})
        self.report["follower_offset_mm"] = -1.79
        refusal = self.run_scan()
        self.assertFalse(refusal["ok"])
        self.assertNotIn("samples", refusal)

    def test_axial_offset_requires_coupling_and_adaptive_budget(self):
        from jsonschema import Draft202012Validator
        from swcli.operation_schemas import OPERATION_SCHEMAS
        validator = Draft202012Validator(OPERATION_SCHEMAS[OP])
        for override in (dict(adaptive_depth=1), dict(follower_offset_mm=0., transition_divisions=1)):
            bad = dict(self.parameters, **override)
            self.assertFalse(validator.is_valid(bad))
            with self.assertRaises(ValueError):
                validate_operation_request(OP, bad, **self.context)
        self.adaptive()
        validator.validate(self.parameters)
        for override in (dict(adaptive_depth=0), dict(adaptive_depth=True), dict(adaptive_depth=13),
                         dict(follower_offset_mm=1001), dict(follower_offset_mm=False), dict(transition_divisions=2)):
            bad = dict(self.parameters, **override)
            self.assertFalse(validator.is_valid(bad))
            with self.assertRaises(ValueError):
                validate_operation_request(OP, bad, **self.context)
        result = self.run_scan()
        result.update(angles_deg=list(range(130)), samples=[
            dict(angle_deg=i, overlap_mm3=0., piece_count=0) for i in range(130)])
        with self.assertRaisesRegex(OperationResultInvalid, "128"):
            validate_operation_result(OP, result)

    def test_adaptive_clients_bind_even_when_discrete_results_match(self):
        import json
        from swcli.cli import main
        from swcli.sdk import ProtocolError
        self.adaptive()
        p = self.parameters
        argv = ["--session", "reader", "--request-id", "scan", "assembly", "scan-solids",
                "--document", self.context["document_id"], "--if-update-stamp", "12",
                "--part-document", p["part_document_id"], "--part-update-stamp", "12",
                "--moving-part-document", p["moving_part_document_id"], "--moving-part-update-stamp", "12",
                "--fixed-component", p["fixed_component"], "--moving-component", p["moving_component"],
                "--angles-deg", "[-9,9]", "--driver-gear", json.dumps(p["driver_gear"]),
                "--follower-gear", json.dumps(p["follower_gear"]), "--adaptive-depth", "4",
                "--follower-offset-mm", "1.79", "--json"]
        reply = dict(api_version="swcli/v1", request_id="scan", duration_ms=1, success=True, result=self.run_scan())
        with mock.patch("swcli.cli.call_daemon", return_value=reply) as cli, \
             mock.patch("swcli.sdk.client.call_daemon", return_value=reply) as sdk, \
             mock.patch("swcli.mcp.call_daemon", return_value=reply) as mcp:
            client = Client(session_id="reader")
            bridge = DaemonBridge(session_id="reader")
            args = dict(operation=OP, parameters=p, request_id="scan", **self.context)
            with redirect_stdout(StringIO()):
                self.assertEqual(main(argv), 0)
            self.assertEqual(client.assembly.scan_solids(**p, **self.context, request_id="scan")
                             .require_result()["added_sample_count"], 9)
            self.assertTrue(bridge.call("execute", args)["success"])
            for transport in (cli, sdk, mcp):
                self.assertEqual(transport.call_args.args, (OP, p))
            reply["result"]["follower_offset_mm"] = 1.81
            with redirect_stdout(StringIO()):
                self.assertEqual(main(argv), 1)
            with self.assertRaises(ProtocolError):
                client.assembly.scan_solids(**p, **self.context, request_id="scan")
            self.assertFalse(bridge.call("execute", args)["success"])
