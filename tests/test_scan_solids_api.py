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
