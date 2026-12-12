"""Isolated SCAD pipeline, actual public argument parser, simulated host receipts."""
import importlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from swcli import cli
from test_plate_sizes import native_data

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    gate = importlib.import_module("verify-scad-plate")


class ScadPlateGateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.base = ["python", "-I", "-u", "-m", "swcli"]
        self.endpoint = ("127.0.0.1", 11234)
        self.session = "agent"
        self.guard = ["--document", "d-ab12cd", "--lease", "l-ab12cd34ef56", "--if-update-stamp"]
        self.sent = []

    def call(self, label, *argv, expected=0):
        command = [*self.base, "--endpoint", "%s:%d" % self.endpoint, "--session", self.session,
                   "--request-timeout", "120", *argv, "--json"]
        parsed = cli.build_parser().parse_args(command[len(self.base):])
        op, params, as_json, *context = cli._typed_operation(parsed)
        self.assertEqual(context, [self.guard[1], 75 + expected, self.guard[3]])
        self.assertEqual((op, params, as_json), ("feature.two-hole-plate", gate.depths.cases()["cli"], True))
        self.sent.append(list(argv))
        data = dict(request_id="request-" + label, action=op, ok=not expected)
        if expected:
            data.update(error=dict(type="DocumentUpdateConflict"))
        else:
            data.update(dimensions=params, document=dict(document_id=self.guard[1]), session_id=self.session)
        for suffix, value in ((".intent", command), (".exit", expected), ("", data)):
            gate.durable(self.root / (label + suffix + ".json"), value)
        return data

    def exercise(self, root, endpoint, session, call, *, plan, clients):
        self.assertIs(clients, gate.depths.DepthClients)
        self.assertEqual(plan(), gate.depths.cases())
        self.assertIs(type(plan()["cli"]["depth_mm"]), float)  # Converter's JSON, not the integer control.
        gate.durable(root / "daemon.intent.json", self.base + ["daemon", "serve"])
        gate.durable(root / "plate-cli-before.json", dict(document=dict(document_id=self.guard[1], update_stamp=75)))
        gate.durable(root / "plate-cli-lease.json", dict(lease=dict(
            document_id=self.guard[1], session_id=session, lease_id=self.guard[3])))
        for label, code in (("stale", 1), ("create-plate", 0)):
            call("plate-cli-" + label, "feature", "two-hole-plate", *self.guard, str(75 + code), expected=code)
        part = root / "plate-cli-part.SLDPRT"
        part.write_bytes(b"mock")
        params = plan()["cli"]
        metrics = native_data(params)["metrics"]()
        return dict(cases=[dict(route="cli", dimensions=params, initial=metrics,
                                reopened=metrics, sha256=gate.digest(part))])

    def trial(self):
        with patch.object(gate.depths.sizes, "scenario", side_effect=self.exercise):
            return gate.scenario(self.root, self.endpoint, self.session, self.call)

    def test_real_pipeline_and_planned_cli_arguments(self):
        result = self.trial()
        record = self.root / "scad-audit.json"
        self.assertEqual(result["scad_audit_sha256"], gate.digest(record))
        audit = gate.read(record)
        self.assertEqual([r["exit_code"] for r in audit["requests"]], [1, 0])
        self.assertEqual(audit["part_sha256"], result["cases"][0]["sha256"])
        plan = gate.read(self.root / "scad-plan.json")
        self.assertEqual(self.sent, [plan["cli_args"] + self.guard + [stamp] for stamp in ("76", "75")])
        self.assertEqual(audit["hashes"]["scad"], gate.read(self.root / "plan.intent.json")["input_sha256"])
        for row in audit["requests"]:
            name = self.root / row["label"]
            self.assertEqual(row["receipt_sha256"], gate.digest(name.with_suffix(".json")))
            self.assertEqual(row["intent_sha256"], gate.digest(name.with_suffix(".intent.json")))

    def test_reject_changed_files_and_disagreeing_receipts(self):
        business = self.trial()
        (self.root / "scad-audit.json").unlink()
        hashes = gate.read(self.root / "scad-hashes.json")
        for name, change in [
                ("plate.scad", lambda b: b + b" "),
                ("scad-output.json", lambda b: b + b" "),
                ("scad-plan.json", lambda b: b + b" "),
                ("plan.intent.json", lambda b: b.replace(b"scad-output.json", b"other.json")),
                ("plan.exit.json", lambda b: b"false"),
                ("plate-cli-stale.exit.json", lambda b: b"0"),
                ("plate-cli-create-plate.intent.json", lambda b: b.replace(b'"75"', b'"76"')),
                ("plate-cli-create-plate.json", lambda b: b.replace(b'"agent"', b'"other"')),
                ("plate-cli-part.SLDPRT", lambda b: b + b"!")]:
            path = self.root / name
            original = path.read_bytes()
            path.write_bytes(change(original))
            with self.subTest(name=name), self.assertRaises(RuntimeError):
                gate.audit(self.root, hashes, self.session, self.endpoint, business)
            path.write_bytes(original)

    def test_reject_other_valid_geometry_before_clients(self):
        other = self.root / "other.scad"
        other.write_bytes(gate.SOURCE.read_bytes().replace(b"40,", b"41,"))
        with patch.object(gate, "SOURCE", other), self.assertRaisesRegex(RuntimeError, "unexpected SCAD"):
            self.trial()
        self.assertFalse(self.sent)

    def test_reject_malformed_input_before_planning(self):
        bad = self.root / "bad.scad"
        bad.write_bytes(b"include <file>")
        with patch.object(gate, "SOURCE", bad), self.assertRaisesRegex(RuntimeError, "scad failed"):
            self.trial()
        self.assertEqual(gate.read(self.root / "scad.exit.json"), 2)
        self.assertFalse((self.root / "plan.intent.json").exists())
        self.assertFalse(self.sent)

    def test_vm_uses_the_same_no_bytecode_prefix_for_daemon_and_client(self):
        self.base.insert(2, "-B")
        self.trial()
        for extra in ("-s", "-O", "-B"):
            with self.assertRaises(ValueError):
                gate.cli_prefix([*self.base[:2], extra, *self.base[2:], "daemon", "serve"])
