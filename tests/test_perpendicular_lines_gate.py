"""Offline tests of candidate gate evidence parsing. Never launches its host."""
import importlib.util
import json
from pathlib import Path
import sys
import unittest
from unittest import mock


class PerpendicularGateTests(unittest.TestCase):
    def gate(self):
        path = Path(__file__).resolve().parents[1] / "scripts/ci/verify-public-perpendicular-lines.py"
        spec = importlib.util.spec_from_file_location("g19_gate_under_test", path)
        module = importlib.util.module_from_spec(spec)
        with mock.patch.object(sys, "path", sys.path[:]):
            spec.loader.exec_module(module)
        return module

    def events(self):
        return [dict(event="swcli.native-call", operation="sketch.perpendicular-lines",
                     stage="perpendicular-lines", call="AddRelation.PERPENDICULAR", request_id=surface,
                     sequence=40, worker_pid=123, phase=phase)
                for surface in ("cli", "sdk", "mcp") for phase in ("begin", "end")]

    def test_writer_and_reader_use_current_document_commands(self):
        from tempfile import TemporaryDirectory
        from swcli.cli import build_parser
        parser = build_parser()
        gate = self.gate()
        client = mock.Mock()
        class ReachedReader(Exception):
            pass

        def cli(label, *args, **kwargs):
            parser.parse_args([*args, "--json"])
            if kwargs.get("expected", 0) is None:
                return {"ok": False}
            if label == "initial":
                return {"count": 0}
            if label == "cli-new":
                return {"document": {"document_id": "d-ab12cd", "update_stamp": 1}}
            if label == "cli-lease":
                return {"lease": {"lease_id": "l-ab12cd34ef56"}}
            if label == "cli-create":
                return {"sketch_id": "s-ab12cd", "update_stamp": 2}
            if label == "cli-save":
                path = Path(args[2])
                path.write_bytes(b"test")
                return dict(api_saved=True, save_errors=0, save_warnings=0,
                            document=dict(modified=False, path=str(path)))
            if label == "cli-close":
                return {"closed": True}
            if label == "cli-open":
                return dict(document=dict(document_id="d-cd34ef", modified=False, update_stamp=3),
                            open_mode=dict(actual="resolved", actual_read_only=True,
                                           view_only=False, matches_request=True))
            if label == "cli-sketches":
                return {"sketches": [{"sketch_id": "s-cd34ef"}]}
            self.fail(label)

        client.mcp.side_effect = ReachedReader()
        with TemporaryDirectory() as root, mock.patch.object(gate.importlib, "import_module") as mod, \
             mock.patch.object(gate, "durable"), mock.patch.object(gate, "geometry"), \
             mock.patch.object(gate, "check"), self.assertRaises(ReachedReader):
            mod.return_value.Clients.return_value = client
            gate.scenario(Path(root), None, None, cli)
        self.assertEqual(client.mcp.call_args.args[2], {"sketch_id": "s-cd34ef"})

    def test_real_native_trace_contract(self):
        gate = self.gate()
        self.assertEqual(gate.verify_native_trace("diagnostic\n" + "\n".join(map(json.dumps, self.events()))), 3)

    def test_incomplete_error_duplicate_retry_and_cross_process_pairs_refused(self):
        gate = self.gate()
        for case in ("empty", "missing", "error", "retry", "same-request", "pid", "reorder"):
            events = self.events()
            if case == "empty": events = []
            if case == "missing": events.pop()
            if case == "error": events[-1]["phase"] = "error"
            if case == "retry": events += events[:2]
            if case == "same-request":
                for event in events: event["request_id"] = "one"
            if case == "pid": events[-1]["worker_pid"] += 1
            if case == "reorder": events.reverse()
            with self.subTest(case=case), self.assertRaises(RuntimeError):
                gate.verify_native_trace("\n".join(map(json.dumps, events)))

    def test_main_refuses_without_explicit_admission_before_host_import(self):
        gate = self.gate()
        with mock.patch.object(sys, "argv", ["gate", "--output", "unused", "--expected-head", "0" * 40]), \
             mock.patch.object(gate.importlib, "import_module") as imported, self.assertRaises(RuntimeError):
            gate.main()
        imported.assert_not_called()
