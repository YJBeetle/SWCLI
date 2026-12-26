"""Check request-bound scan receipts through all public transports."""

import json
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

from swcli import PROTOCOL_VERSION, cli
from swcli.assembly_motion import scan
from swcli.assembly_motion_contract import OP
from swcli.mcp import DaemonBridge
from swcli.sdk import Client, ProtocolError
import test_assembly_motion_api as cylinders


class CylinderReplyTests(unittest.TestCase):
    def setUp(self):
        self.f = cylinders.ScanApiTests()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()

    def check_entries(self, result, accepted):
        params, ctx = self.f.params, self.f.ctx
        response = dict(api_version=PROTOCOL_VERSION, request_id="scan", duration_ms=1, success=True, result=result)
        args = ["--session", "reader", "--request-id", "scan", "assembly", "scan-cylinders",
                "--document", ctx["document_id"], "--if-update-stamp", "12",
                "--part-document", params["part_document_id"], "--part-update-stamp", "12",
                "--angles-deg", json.dumps(params["angles_deg"]), "--transition-divisions", "2", "--json"]
        if params.get("measure_gap"):
            args.append("--measure-gap")
        with patch("swcli.cli.call_daemon", return_value=response), redirect_stdout(StringIO()) as output:
            self.assertEqual(cli.main(args), 0 if accepted else 1)
            payload = json.loads(output.getvalue())
            self.assertTrue(payload["ok"] if accepted else payload["outcome_unknown"])
        with patch("swcli.sdk.client.call_daemon", return_value=response):
            call = Client(session_id="reader").assembly.scan_cylinders
            if accepted:
                self.assertEqual(call(**params, **ctx, request_id="scan").require_result(), result)
            else:
                with self.assertRaises(ProtocolError):
                    call(**params, **ctx, request_id="scan")
        with patch("swcli.mcp.call_daemon", return_value=response):
            reply = DaemonBridge(session_id="reader").call("execute", dict(
                operation=OP, parameters=params, request_id="scan", **ctx))
            self.assertIs(reply["success"], accepted)
            if not accepted:
                self.assertTrue(reply["outcome_unknown"])

    def test_missing_hit_or_gap(self):
        full = self.f.run_scan()
        self.assertEqual(full["samples"][full["first_hit_index"]]["angle_deg"], 1)
        self.check_entries(full, True)
        self.f.params["angles_deg"] = [0]
        self.f.host.return_value = scan([0], lambda _: [], volume_limit_mm3=503.)
        partial = self.f.run_scan()
        self.f.params["angles_deg"] = [0, 1, 2]
        self.check_entries(partial, False)
        self.f.params["measure_gap"] = True
        self.check_entries(full, False)
        self.check_entries(partial, False)
        self.f.params["angles_deg"] = [0]
        self.f.host.return_value.update(gaps=[dict(angle_deg=0, gap_mm=20., points_mm=[[0, 0, 5], [0, 0, 25]])],
                                        min_gap_index=0)
        self.check_entries(self.f.run_scan(), True)

    def test_source_stamp_session_and_motion(self):
        result = self.f.run_scan()
        other = next(name for name in ("d-zzzzzz", "d-yyyyyy", "d-xxxxxx")
                     if name not in (result["part_document_id"], self.f.ctx["document_id"]))
        for changed in (dict(part_document_id=other), dict(part_update_stamp=11),
                        dict(session_id="other"), dict(assembly_update_stamp=11,
                        document=dict(result["document"], update_stamp=11))):
            with self.subTest(changed=changed):
                self.check_entries(dict(result, **changed), False)
        self.f.params["phase_deg"] = 12
        shifted = self.f.run_scan()
        del self.f.params["phase_deg"]
        self.check_entries(shifted, False)


class FailedSolidReplyTests(unittest.TestCase):
    def test_failure_must_not_supply_distances(self):
        from swcli.result_schemas import OperationResultInvalid, validate_operation_result
        from test_solid_translation_api import SolidTranslationApiTests, OP as solids

        f = SolidTranslationApiTests()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.host.side_effect = ValueError("native translation measure failed")
        failure = f.fixture.run_scan()
        self.assertFalse(failure["ok"])
        self.assertEqual(failure["error"]["message"], "native translation measure failed")
        row = dict(angle_deg=0., state="positive_witness", distance_mm=1., points_mm=[[0., 0., 0.], [1., 0., 0.]])
        forged = dict(failure, distance_observations=[row])
        with self.assertRaisesRegex(OperationResultInvalid, "failed scan"):
            validate_operation_result(solids, forged)
        response = f.envelope(forged)
        with patch("swcli.cli.call_daemon", return_value=response), redirect_stdout(StringIO()) as output:
            self.assertEqual(cli.main(f.cli_args(f.params)), 1)
            self.assertTrue(json.loads(output.getvalue())["outcome_unknown"])
        with patch("swcli.sdk.client.call_daemon", return_value=response), self.assertRaises(ProtocolError):
            f.client.assembly.scan_solids(**f.params, **f.context, request_id="scan")
        with patch("swcli.mcp.call_daemon", return_value=response):
            self.assertTrue(f.bridge.call("execute", f.args(f.params))["outcome_unknown"])
