"""Portable controls for the isolated Windows length gate."""
from contextlib import nullcontext, redirect_stderr
import importlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from swcli.daemon import server
from swcli.hosts import windows_line_constraints, windows_line_length
from swcli.hosts.native_trace import trace_native_request
from test_windows_line_length import GeneratedPart

with patch.object(sys, "path", sys.path.copy()):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ci"))
    gate = importlib.import_module("verify-public-line-length")


class Toggle:
    GetProcessID = 42

    def __init__(self, original=True, fail=None):
        self.value, self.fail, self.calls = original, fail, []

    def GetUserPreferenceToggle(self, code):
        return self.value

    def SetUserPreferenceToggle(self, code, value):
        self.calls.append((code, value))
        self.value = value
        if self.fail is value:
            raise ValueError("setter changed the preference then failed")


class LengthGateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "public-line-length"
        self.root.mkdir()
        self.head = "a" * 40
        self.request = dict(operation=gate.WRITE, session_id="session", document_id="doc", lease_id="lease",
                            expected_update_stamp=20, request_id="one", parameters=dict(sketch_id="sketch"))
        gate.durable(self.root / "admitted.json", dict(cad_identity=dict(pid=42), session="session",
                                                      daemon_pid=os.getppid()))

    def test_dedicated_route_and_sources(self):
        env = dict(gate.EXPECTED, GITHUB_RUN_ID="193", GITHUB_SHA=self.head, GITHUB_WORKFLOW_SHA=self.head,
                   RUNNER_TEMP=str(self.root.parent))
        gate.hosted_route(env, self.head, self.root, self.head)
        for key in env:
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                gate.hosted_route({**env, key: "bad"}, self.head, self.root, self.head)
        for head, root in (("b" * 40, self.root), (self.head, self.root / "sub")):
            with self.assertRaises(RuntimeError):
                gate.hosted_route(env, self.head, root, head)

    def test_failed_disable_and_business_failure_restore_before_propagating(self):
        for failure in (False, None, True):
            app = Toggle(fail=failure)
            evidence = {}
            with self.assertRaisesRegex(ValueError, "setter changed" if failure is False else "business"):
                with gate.temporary_prompt(app, evidence):
                    self.assertIs(app.value, False)
                    raise ValueError("business")
            self.assertIs(evidence["final"], True)
            self.assertEqual(app.calls, [(10, False), (10, True)])
            self.assertEqual(bool(evidence["errors"]), failure is True)

    def test_restore_exception_fails_even_if_readback_matches(self):
        with self.assertRaisesRegex(RuntimeError, "cleanup failed"):
            with gate.temporary_prompt(Toggle(fail=True), {}):
                pass
        app = Toggle(original=False)
        with gate.temporary_prompt(app, {}):
            self.assertIs(app.value, False)
        self.assertEqual(app.calls, [])

    def test_no_suppression_for_stale_unrelated_or_reused_permits(self):
        gate.durable(self.root / "permit-cli.json", self.request)
        self.assertEqual(gate.permitted(self.root, self.request), "cli")
        for changes in ({"operation": "document.list"}, {"request_id": "stale"}):
            self.assertIsNone(gate.permitted(self.root, {**self.request, **changes}))
        for key in ("parameters", "lease_id", "session_id", "document_id", "expected_update_stamp"):
            with self.assertRaises(RuntimeError):
                gate.permitted(self.root, {**self.request, key: None})
        gate.durable(self.root / "prompt-cli.json", {})
        with self.assertRaises(RuntimeError):
            gate.permitted(self.root, self.request)

    def test_owner_sta_wraps_only_the_approved_request(self):
        app = Toggle()
        gate.durable(self.root / "permit-cli.json", self.request)
        requests = [dict(self.request, request_id="other"), self.request]
        dispatch = server.execute_operation

        def worker(*args):
            for request in requests:
                self.assertIs(server._wait_for_worker_request(None, None, app), request)
                with server.native_api_sequence(app, enabled=True):
                    self.assertIs(server.execute_operation, dispatch)
                    self.assertIs(app.value, request is not self.request)
                self.assertIs(app.value, True)

        with patch.object(server, "_worker_main", worker), patch.object(server, "native_api_sequence",
                return_value=nullcontext()) as sequence, patch.object(server, "_wait_for_worker_request",
                side_effect=requests) as wait, patch.object(gate, "hosted") as hosted:
            gate.hosted_worker(self.head, self.root, None, None, None, False, 60, False)
            self.assertIs(server._wait_for_worker_request, wait)
            self.assertIs(server.native_api_sequence, sequence)
            hosted.assert_called_once_with(self.head, self.root)
        self.assertEqual(app.calls, [(10, False), (10, True)])
        evidence = gate.load(self.root / "prompt-cli.json")
        self.assertEqual(evidence["request_id"], "one")
        self.assertIs(evidence["final"], True)

    def test_actual_product_traces_and_tampered_controls(self):
        stderr = io.StringIO()
        with patch.dict(os.environ, SWCLI_TRACE_NATIVE_CALLS="1"), redirect_stderr(stderr), patch.multiple(
                windows_line_length, _variant=lambda kind, value: value,
                _annotation_location=lambda app, sketch, x, y: (x, y, 0)), patch.multiple(
                windows_line_constraints, _native_windows=lambda: True,
                _running_command=lambda app: dict(ui_active=False),
                _diagnose_features=lambda *args: dict(healthy=True, truncated=False)):
            for route in gate.ROUTES:
                part = GeneratedPart()
                toggle = Toggle(original=route != "sdk")
                part.app.GetUserPreferenceToggle = toggle.GetUserPreferenceToggle
                part.app.SetUserPreferenceToggle = toggle.SetUserPreferenceToggle
                rid = route + "-drive"
                evidence = dict(request_id=rid, cad_pid=42, worker_pid=os.getpid())
                with trace_native_request(rid, gate.WRITE), gate.temporary_prompt(part.app, evidence):
                    self.assertTrue(part.write()["ok"])
                gate.durable(self.root / f"permit-{route}.json", dict(self.request, request_id=rid))
                gate.durable(self.root / f"prompt-{route}.json", evidence)
                gate.durable(self.root / f"constraints-{rid}.json", dict(request_id=rid))
                for mode in ("writer", "reader"):
                    rid = route + "-" + mode
                    gate.durable(self.root / f"constraints-{rid}.json", dict(request_id=rid))
                    if mode == "reader":
                        part = GeneratedPart()
                        part.reopen()
                    with trace_native_request(rid, gate.READ):
                        self.assertTrue(part.inspect()["ok"])
        path = self.root / "daemon.stderr"
        receipt = dict(worker_pid=os.getpid(), requests={"create": "r0"})
        raw = stderr.getvalue()
        path.write_text(raw)
        self.assertEqual(len(gate.verify_trace(self.root, receipt)["requests"]), 9)
        for old in ("Set.restore", "Dimension.SetSystemValue3", "GetDisplayDimension", "EditRebuild3"):
            path.write_text(raw.replace(old, "unexpected", 1))
            with self.subTest(old=old), self.assertRaises(RuntimeError):
                gate.verify_trace(self.root, receipt)
        path.write_text(raw)
        with self.assertRaises(RuntimeError):
            gate.verify_trace(self.root, dict(receipt, worker_pid=999999999))
        prompt = self.root / "prompt-cli.json"
        prompt.write_text(json.dumps(dict(gate.load(prompt), final=False)))
        with self.assertRaises(RuntimeError):
            gate.verify_trace(self.root, receipt)

    def test_cli_creation_and_fresh_reader_ids(self):
        from swcli import cli
        from test_line_length_api import driven
        from test_public_line_constraints import CTX, doc, receipt, SKETCH

        parser = cli.build_parser()
        path = self.root / "constraints-cli-part.SLDPRT"
        reader = dict(doc(True), path=str(path))

        def invoke(label, *args, expected=0):
            name = label.removeprefix("constraints-cli-")
            if name in ("drive", "reader", "writer", "stale", "duplicate"):
                parsed = parser.parse_args([*args, "--json"])
                op, params, _, owner, stamp, lease = cli._typed_operation(parsed)
                fresh = name == "reader"
                writing = name not in ("writer", "reader")
                self.assertEqual(op, gate.WRITE if writing else gate.READ)
                self.assertEqual(stamp, int(name == "stale"))
                self.assertEqual(lease, CTX["lease_id"] if writing else None)
                self.assertEqual(owner, doc(fresh)["document_id"])
                self.assertEqual(params["sketch_id"], "s-222222" if fresh else SKETCH)
                if expected == 1:
                    return dict(error=dict(type="DocumentUpdateConflict"))
                self.assertTrue(parsed.request_id)
                if name == "drive":
                    self.assertEqual(parsed.request_id, gate.load(self.root / "permit-cli.json")["request_id"])
                return dict(driven(op), document=reader if fresh else doc(), sketch_id=params["sketch_id"])
            if name == "lease":
                return dict(lease=dict(session_id="agent", document_id=CTX["document_id"], lease_id=CTX["lease_id"]))
            if name == "create-lines":
                return receipt(gate.constraints.CREATE)
            if name.endswith("-profiles"):
                return dict(sketches=[dict(absorbed=False,
                                            sketch_id="s-222222" if name.startswith("reader") else SKETCH)])
            if name == "save":
                path.write_bytes(bytes(512))
                return dict(api_saved=True, save_errors=0, save_warnings=0, document=reader)
            if name == "open":
                return dict(api_errors=0, api_warnings=0, document=reader,
                            open_mode=dict(actual_read_only=True, view_only=False, actual="resolved",
                                           matches_request=True))
            return dict(document=reader if name == "after" else doc(), closed=True, count=0)

        client = gate.Clients(self.root, ("127.0.0.1", 54100), "agent", invoke)
        self.assertEqual(gate.exercise(client, self.root, "cli")["length_mm"], 11)
