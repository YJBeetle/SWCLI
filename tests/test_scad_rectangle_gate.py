"""Real isolated converter and CLI; simulate the CAD host and captured transport."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from swcli.cli import main
from test_batch_model_references import SID, response
from test_batch_reference_wire import ARGS, DOC, LEASE

with patch.object(sys, "path", sys.path.copy()):
    gate = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/ci/verify-scad-rectangle.py"))
host, model, durable, digest = (gate[k] for k in ("host", "model", "durable", "digest"))


class ScadGateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.records = []
        self.requests, self.responses = [], []
        self.business = dict(sent=[], sketch_id=SID, part_sha256="fixture")
        self.alter = lambda i, req: None

    def send(self, encoded):
        req = json.loads(encoded)
        result = response(req)
        self.requests.append(json.loads(encoded))
        self.responses.append(result)
        self.alter(len(self.records), req)
        directory = self.root / "wire" / req["request_id"]
        directory.mkdir(parents=True)
        durable(directory / "request.bin", req)
        durable(directory / "response.bin", result)
        self.records.append(dict(request_id=req["request_id"], success=True, forward_attempts=1,
                                 request_sha256=digest(directory / "request.bin"),
                                 response_sha256=digest(directory / "response.bin")))
        self.business["sent"].append(req["request_id"])
        self.reply = json.dumps(result).encode() + b"\n"

    def cli(self, label, *args, address):
        self.assertEqual((label, address), ("batch", "proxy"))
        argv = ["--session", "test", *args, "--json"]
        durable(self.root / "batch.intent.json", argv)
        socket = MagicMock()
        socket.sendall.side_effect = self.send
        socket.makefile.return_value.readline.side_effect = lambda limit: self.reply
        with patch.dict("os.environ", {"SWCLI_TLS": "0", "SWCLI_TLS_CA_FILE": "", "SWCLI_TLS_SERVER_NAME": "",
                                      "SWCLI_AUTH_TOKEN_FILE": "", "SWCLI_PATH_TRANSLATE_CMD": ""}), \
                patch("swcli.daemon.client.socket.create_connection") as connect, \
                redirect_stdout(io.StringIO()) as out:
            connect.return_value.__enter__.return_value = socket
            self.assertEqual(main(argv), 0, out.getvalue())
        context = dict(session_id="test", document_id=DOC, lease_id=LEASE)
        model.verify_wire(self.requests, self.responses, context, 10, json.loads(out.getvalue()))

    def drive(self, root, endpoint, session, cli):
        durable(root / "plan.json", model.PLAN)
        cli("batch", "batch", str(root / "plan.json"), *ARGS[:-1], address="proxy")
        durable(root / "wire.json", dict(records=self.records, errors=[]))
        return self.business

    def trial(self):
        with patch.object(host, "drive_model_references", side_effect=self.drive):
            return gate["scenario"](self.root, None, "test", self.cli)

    def test_isolated_converter_to_real_cli_and_resolved_requests(self):
        result = self.trial()
        path = self.root / "scad-audit.json"
        self.assertEqual(result["scad_audit_sha256"], digest(path))
        audit = json.loads(path.read_bytes())
        self.assertEqual(len(audit["requests"]), 3)
        self.assertEqual(audit["requests"][1]["parameters"], dict(depth_mm=10, sketch_id=SID))
        self.assertEqual(audit["requests"][2]["operation"], "document.save")
        self.assertEqual(audit["hashes"]["output"], digest(self.root / "scad-output.json"))
        self.assertEqual((self.root / "prism.scad").read_bytes(), gate["SOURCE"])

    def test_parameterized_entry_uses_pinned_bytes_and_original_batch(self):
        def run_host(root, trial, prefix, *, cleanup_batch):
            self.assertEqual((root, prefix, cleanup_batch), (self.root, "scad", True))
            return trial(root, None, "test", self.cli)

        with patch.object(host, "run_host", side_effect=run_host), \
                patch.object(host, "drive_model_references", side_effect=self.drive):
            result = gate["main"](["--parameterized", "--output", str(self.root)])
        self.assertEqual(result["scad_audit_sha256"], digest(self.root / "scad-audit.json"))
        audit = json.loads((self.root / "scad-audit.json").read_bytes())
        hashes = json.loads((self.root / "scad-hashes.json").read_bytes())
        intent = json.loads((self.root / "scad.intent.json").read_bytes())
        self.assertEqual(audit["hashes"], hashes)
        for row in (hashes, intent):
            self.assertEqual(row["fixture"], gate["FIXTURE_SHA256"])
            self.assertEqual(row["source"], row["fixture"])
        self.assertEqual((self.root / "prism.scad").read_bytes(), gate["FIXTURE"].read_bytes())
        self.assertNotEqual(gate["FIXTURE"].read_bytes(), gate["SOURCE"])
        self.assertEqual(json.loads((self.root / "scad-output.json").read_bytes()), model.PLAN[:2])
        self.assertEqual([r["operation"] for r in self.requests], [s["operation"] for s in model.PLAN])
        self.assertEqual(self.requests[1]["parameters"], dict(sketch_id=SID, depth_mm=10))

    def test_default_does_not_depend_on_fixture_and_drift_blocks_parameterized_host(self):
        changed = self.root / "different.scad"
        changed.write_bytes(gate["SOURCE"])  # Equivalent dimensions, wrong source.
        with patch.dict(gate["main"].__globals__, FIXTURE=changed), patch.object(host, "run_host") as run:
            with self.assertRaisesRegex(RuntimeError, "fixture differs"):
                gate["main"](["--parameterized", "--output", str(self.root)])
            run.assert_not_called()
            gate["main"](["--output", str(self.root)])
            run.assert_called_once_with(self.root, gate["scenario"], "scad", cleanup_batch=True)
            self.assertNotIn("fixture", gate["generate"](self.root))

    def test_parameterized_fixture_rechecked_before_batch(self):
        fixture = self.root / "input.scad"
        fixture.write_bytes(gate["FIXTURE"].read_bytes())
        with patch.dict(gate["main"].__globals__, FIXTURE=fixture):
            hashes = gate["generate"](self.root, parameterized=True)
            durable(self.root / "plan.json", model.PLAN)
            fixture.write_bytes(fixture.read_bytes() + b" ")
            with self.assertRaisesRegex(RuntimeError, "fixture differs"):
                gate["checked_plan"](self.root, hashes)

    def test_converter_rejection_before_fixture(self):
        with patch.dict(gate["generate"].__globals__, SOURCE=b"cube(10);"), \
                patch.object(host, "drive_model_references") as run, self.assertRaisesRegex(RuntimeError, "converter"):
            gate["scenario"](self.root, None, "test", self.cli)
        run.assert_not_called()
        self.assertEqual(json.loads((self.root / "scad.exit.json").read_bytes()), 2)

    def test_generated_plan_must_stay_intact(self):
        hashes = gate["generate"](self.root)
        durable(self.root / "plan.json", model.PLAN)
        (self.root / "scad-plan.json").write_text(json.dumps(model.PLAN))
        with self.assertRaisesRegex(RuntimeError, "artifacts changed"):
            gate["checked_plan"](self.root, hashes)

    def test_static_control_file_cannot_replace_generated_file(self):
        self.trial()
        path = self.root / "batch.intent.json"
        argv = json.loads(path.read_bytes())
        argv[-8] = str(self.root / "plan.json")
        path.write_text(json.dumps(argv))
        hashes = json.loads((self.root / "scad-hashes.json").read_bytes())
        with self.assertRaisesRegex(RuntimeError, "CLI did not use"):
            gate["audit"](self.root, hashes, self.business)

    def test_wrong_bound_sketch_rejected_even_with_matching_hash(self):
        def alter(i, req):
            if i == 1:
                req["parameters"] = dict(sketch_id="s-zzzzzz", depth_mm=10.0)
        self.alter = alter
        with self.assertRaisesRegex(RuntimeError, "wire request differs"):
            self.trial()
        self.assertFalse((self.root / "scad-audit.json").exists())
