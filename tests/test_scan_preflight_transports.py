"""Preflight clients must agree on independent source and instance evidence."""
import json
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from unittest import TestCase, mock

import test_assembly_scan_preflight as fixtures
from swcli import PROTOCOL_VERSION, cli, mcp
from swcli.scan_preflight import OP
from swcli.sdk import Client, ProtocolError


class PreflightTransportTests(TestCase):
    def setUp(self):
        self.case = case = fixtures.ScanPreflightTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        first, second = case.t.f.components

        def unsupported(kind, info):
            info.value = (2,)
            return (object(),)

        first.GetBodies3 = unsupported
        second.ReferencedConfiguration = "短件"
        case.t.f.bodies[1].GetFaceCount = 745
        self.reply = dict(api_version=PROTOCOL_VERSION, request_id="read", duration_ms=1,
                          success=True, result=case.read())
        self.ctx = dict(document_id=case.t.context["document_id"], expected_update_stamp=7, request_id="read")
        self.sdk = Client(session_id="mates")
        self.bridge = mcp.DaemonBridge(session_id="mates")

    def command(self, reply):
        argv = ["--session", "mates", "--request-id", "read", "assembly", "scan-preflight",
                "--document", self.ctx["document_id"], "--if-update-stamp", "7", "--json"]
        with mock.patch("swcli.cli.call_daemon", return_value=deepcopy(reply)), redirect_stdout(StringIO()) as out:
            code = cli.main(argv)
        return code, json.loads(out.getvalue())

    def execute(self, reply):
        with mock.patch("swcli.mcp.call_daemon", return_value=deepcopy(reply)):
            return self.bridge.call("execute", dict(operation=OP, parameters={}, **self.ctx))

    def sdk_call(self, reply):
        with mock.patch("swcli.sdk.client.call_daemon", return_value=deepcopy(reply)):
            return self.sdk.assembly.scan_preflight(**self.ctx)

    def test_preserves_body_flag_and_mismatched_configuration_face_count(self):
        rows = self.reply["result"]["components"]
        self.assertEqual(rows[0]["component_body_info"], 2)
        self.assertEqual(rows[0]["component_status"], "unsupported_bodies")
        self.assertNotIn("component_face_count", rows[0])
        self.assertEqual(rows[1]["status"], "configuration_mismatch")
        self.assertEqual(rows[1]["component_face_count"], 745)
        self.assertNotIn("source_face_count", rows[1])
        code, payload = self.command(self.reply)
        self.assertEqual(code, 0)
        self.assertEqual(payload["components"], rows)
        self.assertEqual(self.sdk_call(self.reply).require_result()["components"], rows)
        self.assertEqual(self.execute(self.reply), self.reply)

    def test_machined_counts_across_clients_and_invalid_evidence(self):
        self.case.body.GetFaceCount = 2048
        self.case.machined_instance(0, 2049)
        self.case.machined_instance(1, 2048)
        reply = dict(self.reply, result=self.case.read())
        rows = reply["result"]["components"]
        self.assertEqual([row["component_body_info"] for row in rows], [0, 0])
        self.assertEqual([row["component_face_count"] for row in rows], [2049, 2048])
        self.assertEqual([row["component_status"] for row in rows], ["over_limit", "within_limit"])
        self.assertEqual([row["status"] for row in rows], ["within_limit", "configuration_mismatch"])
        self.assertNotIn("source_face_count", rows[1])
        self.assertEqual(self.command(reply), (0, dict(reply["result"], request_id=reply["request_id"])))
        self.assertEqual(self.sdk_call(reply).require_result(), reply["result"])
        self.assertEqual(self.execute(reply), reply)

        for key in ("component_body_info", "component_face_count", "component_status"):
            with self.subTest(missing=key):
                forged = deepcopy(reply)
                del forged["result"]["components"][0][key]
                self.assert_rejected(forged)
        for change in (dict(component_body_info=False), dict(component_body_info=0.0),
                       dict(component_status="within_limit"), dict(component_face_count=0)):
            with self.subTest(change=change):
                forged = deepcopy(reply)
                forged["result"]["components"][0].update(change)
                self.assert_rejected(forged)
        forged = deepcopy(reply)
        row = forged["result"]["components"][1]
        del row["component_face_count"]
        row["component_status"] = "unsupported_bodies"
        self.assert_rejected(forged)

    def assert_rejected(self, reply):
        with self.subTest(client="CLI"):
            code, payload = self.command(reply)
            self.assertEqual(code, 1)
            self.assertTrue(payload["outcome_unknown"])
            self.assertNotIn("components", payload)
        with self.subTest(client="SDK"), self.assertRaises(ProtocolError):
            self.sdk_call(reply)
        with self.subTest(client="MCP"):
            answer = self.execute(reply)
            self.assertFalse(answer["success"])
            self.assertTrue(answer["outcome_unknown"])
            self.assertNotIn("result", answer)

    def test_rejects_inconsistent_body_info_and_mismatched_instance_evidence(self):
        for index, change in ((0, dict(component_body_info=1)), (1, dict(component_body_info=2)),
                              (1, dict(component_status="over_limit")), (1, dict(source_face_count=745))):
            with self.subTest(index=index, change=change):
                forged = deepcopy(self.reply)
                forged["result"]["components"][index].update(change)
                self.assert_rejected(forged)

    def test_rejects_other_request_session_document_or_consistently_stale_stamp(self):
        for field in ("request_id", "session_id", "document_id", "update_stamp"):
            with self.subTest(field=field):
                forged = deepcopy(self.reply)
                result = forged["result"]
                if field == "request_id":
                    forged[field] = "other"
                elif field == "session_id":
                    result[field] = "other"
                elif field == "document_id":
                    result["document"][field] = "d-abcdef" if self.ctx[field] != "d-abcdef" else "d-abcdeg"
                else:
                    result["document"][field] = result["assembly"][field] = 8
                self.assert_rejected(forged)

    def test_refusal_requires_matching_error_when_result_present(self):
        failure = dict(self.reply, success=False, error=dict(code="AssemblyNotActive", message="inactive"),
                       result=dict(action=OP, ok=False, session_id="mates",
                                   error=dict(type="AssemblyNotActive", message="inactive")))
        code, payload = self.command(failure)
        self.assertEqual(code, 1)
        self.assertFalse(payload.get("outcome_unknown", False), payload)
        self.assertEqual(self.sdk_call(failure).raw, failure)
        self.assertEqual(self.execute(failure), failure)
        for field in ("message", "code"):
            with self.subTest(field=field):
                forged = deepcopy(failure)
                forged["error"][field] = "different"
                self.assert_rejected(forged)
