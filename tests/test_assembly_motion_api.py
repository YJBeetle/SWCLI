from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from unittest import mock

from swcli.assembly_motion import scan
from swcli.assembly_motion_contract import OP
from swcli.cli import _print_action_result, _typed_operation, build_parser
from swcli.daemon.operations import DocumentUpdateConflict, execute_operation
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client
from test_multibody_references import MultibodyFixture


class ScanApiTests(MultibodyFixture):
    def setUp(self):
        super().setUp()
        self.foreground.GetType = lambda: 2
        self.assembly = self.registry.register(self.foreground)
        self.ctx = dict(document_id=self.assembly.document_id, expected_update_stamp=12)
        self.params = dict(part_document_id=self.entry.document_id, part_update_stamp=12,
                           angles_deg=[0, 1, 2], transition_divisions=2)
        self.report = scan([0, 1, 2], lambda a: [2.] if a == 1 else [],
                           volume_limit_mm3=3., transition_divisions=2)
        self.host = self.start_patch("windows_assembly_motion.scan_cylinders", return_value=self.report)

    def run_scan(self, **ctx):
        result = execute_operation(self.app, OP, self.params, documents=self.registry,
                                   session_id="reader", **dict(self.ctx, **ctx))
        validate_operation_result(OP, result)
        return result

    def test_dispatch(self):
        result = self.run_scan()
        self.assertTrue(result["ok"], result)
        self.host.assert_called_once_with(self.app, self.foreground, self.doc, [0, 1, 2],
                                          stamp=12, part_stamp=12, transition_divisions=2)
        self.app.ActivateDoc3.assert_not_called()
        with redirect_stdout(StringIO()) as out:
            _print_action_result(result, False)
        self.assertIn("peak (mm^3): 2.0 at (deg): 1", out.getvalue())

    def test_request(self):
        for fields in (dict(angles_deg=[1, 1]), dict(angles_deg=[True]), dict(angles_deg=[1, 0, 3]),
                       dict(angles_deg=[3601]), dict(transition_divisions=0), dict(part_update_stamp=-1),
                       dict(part_document_id=self.ctx["document_id"]), dict(angles_deg=[])):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, dict(self.params, **fields), **self.ctx)
        with self.assertRaises(DocumentUpdateConflict):
            self.run_scan(expected_update_stamp=11)
        self.host.assert_not_called()

    def test_failure_cannot_report_overlap(self):
        self.host.side_effect = RuntimeError("part stamp changed")
        refusal = self.run_scan()
        self.assertFalse(refusal["ok"])
        self.assertIn("part stamp", refusal["error"]["message"])
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, dict(refusal, samples=self.report["samples"]))

    def test_inconsistent_receipts(self):
        result = self.run_scan()
        for key, value in (("peak_index", 0), ("first_hit_index", None), ("added_sample_count", 1),
                           ("hit_runs", []), ("assembly_update_stamp", 11), ("transition_divisions", 3),
                           ("part_document_id", self.ctx["document_id"]), ("angles_deg", [2, 1, 0])):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(result, **{key: value}))
        for key, value in (("angle_deg", 1.25), ("piece_count", 0), ("overlap_mm3", 503)):
            bad = deepcopy(result)
            bad["samples"][2][key] = value
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, bad)

    def test_clients(self):
        args = ["assembly", "scan-cylinders", "--document", self.assembly.document_id,
                "--if-update-stamp", "12", "--part-document", self.entry.document_id,
                "--part-update-stamp", "12", "--angles-deg", "[0,1,2]", "--transition-divisions", "2", "--json"]
        self.assertEqual(_typed_operation(build_parser().parse_args(args)),
                         (OP, self.params, True, *self.ctx.values(), None))
        response = dict(api_version="swcli/v1", request_id="scan", duration_ms=1, success=True,
                        result=self.run_scan())
        with mock.patch("swcli.sdk.client.call_daemon", return_value=response) as sdk, \
             mock.patch("swcli.mcp.call_daemon", return_value=response) as mcp:
            Client(session_id="reader").assembly.scan_cylinders(**self.params, **self.ctx, request_id="scan")
            DaemonBridge(session_id="reader").call("execute", dict(operation=OP, parameters=self.params,
                                                                    request_id="scan", **self.ctx))
        for transport in (sdk, mcp):
            self.assertEqual(transport.call_args.args, (OP, self.params))
            self.assertEqual(transport.call_args.kwargs["expected_update_stamp"], 12)
