"""Offline contract checks for the coordinator-owned Windows probe."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from swcli import cli, simple_hole
from simple_hole_fakes import PARAMS, CTX

path=Path(__file__).resolve().parents[1]/"scripts/ci/verify-public-simple-hole.py"
spec=importlib.util.spec_from_file_location("h8_probe",path)
probe=importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class ProbeTests(unittest.TestCase):
    def test_cli_probe_matches_product_parser(self):
        for operation in simple_hole.OPERATIONS:
            context=dict(CTX)
            params=PARAMS if operation==simple_hole.CREATE else {"feature_id":"f-123abc"} if operation==simple_hole.INSPECT else {}
            if operation==simple_hole.INSPECT:context.pop("lease_id")
            parsed=cli.build_parser().parse_args(probe.typed_arguments(operation,params,context))
            self.assertEqual(cli._typed_operation(parsed),(operation,params,True,CTX["document_id"],0,context.get("lease_id")))

    def test_flattened_cli_result_matches_real_formatter(self):
        op = simple_hole.CREATE
        for ok in (True, False):
            result = dict(action=op, ok=ok)
            response = dict(api_version=cli.PROTOCOL_VERSION, request_id="r", duration_ms=0,
                            success=ok, result=result)
            if not ok:
                result["error"] = dict(type="SimpleHoleVerificationFailed", message="probe refused")
                response["error"] = dict(code=result["error"]["type"], message=result["error"]["message"])
            payload = cli._typed_payload(op, response)
            code = 0 if ok else 1
            self.assertEqual(probe.cli_envelope(payload, op, "r", code)["result"], result)
            self.assertEqual(payload["request_id"], "r")
            for change in (dict(request_id="other"), dict(replayed=True), dict(ok=1), dict(action="other")):
                with self.assertRaises(RuntimeError):
                    probe.cli_envelope(dict(payload, **change), op, "r", code)
            with self.assertRaises(RuntimeError):
                probe.cli_envelope(payload, op, "r", 1-code)

    def test_entry_face_is_geometric_and_unique(self):
        row=dict(entity_id="e-123abc",surface_geometry=dict(plane=dict(outward_normal=[0,0,-1],point_mm=[0,0,0])))
        state = dict(update_stamp=40, modified=True)
        other = [dict(entity_id=f"e-{n}") for n in range(5)]
        value = dict(ok=True, scope="single-solid-part-faces", body_count=1,
                     face_count=6, entities=[row, *other],
                     observation=dict(unchanged=True, before=state, after=state))
        self.assertEqual(probe.entry_face(value),"e-123abc")
        for variant in (dict(value, scope="edge"), dict(value, body_count=True), dict(value, face_count=5),
                        dict(value, entities=other), dict(value, entities=[row, row, *other[1:]]),
                        dict(value, observation=dict(unchanged=True, before=state, after={})),
                        dict(value, observation=dict(unchanged=False, before=state, after=state))):
            with self.assertRaises(RuntimeError):probe.entry_face(variant)

    def test_non_windows_or_unapproved_cannot_contact_native(self):
        argv=["--expected-head","a"*40,"--endpoint","127.0.0.1:3811","--session-id","offline",
              "--route","sdk","--phase","create","--output","unused","--thickness-mm","10"]
        with patch.object(probe.subprocess,"check_output") as git,patch.object(probe,"Probe") as client:
            with self.assertRaises(RuntimeError):probe.main(argv)
            with patch.object(probe.sys,"platform","darwin"):
                with self.assertRaises(RuntimeError):probe.main(["--execute-approved-native",*argv])
        git.assert_not_called();client.assert_not_called()

    def test_durable_receipt_never_overwrites_existing_evidence(self):
        with tempfile.TemporaryDirectory() as root:
            target=Path(root)/"receipt.json"
            probe.durable(target,dict(attempted=True))
            with self.assertRaises(FileExistsError):probe.durable(target,dict(attempted=False))
            self.assertIn("true",target.read_text(encoding="utf-8"))
