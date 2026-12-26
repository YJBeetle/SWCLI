"""Portable checks of the hosted batch gate, including the actual CLI over TCP."""
import contextlib
from copy import deepcopy
import io
import json
from pathlib import Path
import runpy
import socketserver
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from swcli.cli import main
from test_cli_batch import added_property, saved
from test_sdk import envelope

with patch.object(sys, "path", sys.path.copy()):
    gate = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/ci/verify-cli-batch.py"))


class GateTests(unittest.TestCase):
    def test_public_cli_wire_and_readback(self):
        name = gate["NAME"]
        requests, responses = [], []

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                req = json.loads(self.rfile.readline())
                requests.append(req)
                uid = req["request_id"]
                if len(requests) == 1:
                    reply = added_property(uid)
                    reply["result"]["name"] = name
                    reply["result"]["property"].update(name=name, raw_value="persisted", evaluated_value="persisted")
                elif len(requests) == 2:
                    reply = saved(uid, 12)
                    reply["result"]["document"]["modified"] = True
                else:
                    reply = envelope(success=False, request_id=uid, error={
                        "code": "ValueError", "message": "no longer matches the expected value"})
                    reply["result"] = dict(ok=False, action=req["operation"], session_id=req["session_id"],
                                           document=responses[1]["result"]["document_after"], name=name, scope="document",
                                           mutation=dict(attempted=False, may_have_changed=False),
                                           error=dict(type="ValueError", message=reply["error"]["message"]),
                                           before=responses[0]["result"]["property"])
                responses.append(reply)
                self.wfile.write(json.dumps(reply).encode() + b"\n")

        with tempfile.TemporaryDirectory() as tmp, socketserver.TCPServer(("127.0.0.1", 0), Handler) as server:
            root = Path(tmp)
            part = root / "batch.SLDPRT"
            doc, lease = "d-ab12cd", "l-ab12cd345678"
            batch = {}

            def cli(label, *args, address=None, expected=0):
                if label == "fixture":
                    part.write_bytes(b"synthetic fixture")
                if label == "batch":
                    with contextlib.redirect_stdout(io.StringIO()) as out:
                        code = main(["--session", "bracket", "--endpoint", address, *args, "--json"])
                    self.assertEqual(code, expected)
                    batch.update(json.loads(out.getvalue()))
                    return batch
                return dict(document=dict(type=1, path="" if label == "create" else str(part),
                                          document_id="d-123456" if label == "reopen" else doc,
                                          modified=False, update_stamp=0),
                            mode="resolved", api_errors=0, closed=True, count=0,
                            lease=dict(lease_id=lease, document_id=doc, session_id="bracket"),
                            open_mode=dict(actual_read_only=True, actual="resolved",
                                           matches_request=True, view_only=False),
                            properties=[dict(name=name, raw_value="persisted")])

            thread = threading.Thread(target=server.serve_forever, args=(.01,), daemon=True)
            thread.start()
            try:
                with patch.dict("os.environ", {"SWCLI_TLS": "0", "SWCLI_TLS_CA_FILE": "",
                                               "SWCLI_TLS_SERVER_NAME": "", "SWCLI_AUTH_TOKEN_FILE": ""}):
                    result = gate["drive"](root, server.server_address, "bracket", cli)
            finally:
                server.shutdown()
                thread.join()
            self.assertNotIn(result["skipped"], result["sent"])
            self.assertEqual(len(result["sent"]), 3)
            context = dict(document_id=doc, lease_id=lease, session_id="bracket")
            for field in ("expected_update_stamp", "request_id", "document_id", "lease_id"):
                invalid = deepcopy(requests)
                invalid[1][field] = "different"
                with self.subTest(field=field), self.assertRaises(RuntimeError):
                    gate["verify_batch"](batch, invalid, responses, context, 0)
            with self.assertRaises(RuntimeError):
                gate["verify_batch"](batch, requests + requests[-1:], responses, context, 0)
            for index, field, replacement in [(1, "api_saved", False), (1, "save_errors", 1),
                                               (2, "mutation", {"attempted": True, "may_have_changed": True})]:
                changed = deepcopy(batch)
                changed["receipts"][index]["response"]["result"][field] = replacement
                raw = [entry["response"] for entry in changed["receipts"][:3]]
                with self.subTest(field=field), self.assertRaises(RuntimeError):
                    gate["verify_batch"](changed, requests, raw, context, 0)
