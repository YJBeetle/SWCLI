"""Real SDK, CLI and Windows gate over a portable loopback daemon."""
from contextlib import contextmanager, redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import socketserver
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from swcli.cli import main
from swcli.sdk import BatchStep, Client, ProtocolError
from test_cli_batch import saved
from test_cli_batch_native_gate import gate
from test_sdk import envelope
from test_sdk_batch_references import ADD, SET, DOC, add, receipt, ref, row

LEASE = "l-ab12cd345678"
CONTEXT = dict(document_id=DOC, lease_id=LEASE, expected_update_stamp=10)
ARGS = ["--document", DOC, "--lease", LEASE, "--if-update-stamp", "10", "--json"]
SAVE = BatchStep("document.save")
COPY = add("B", ref())


@contextmanager
def daemon(change=None):
    requests, responses = [], []

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            req = json.loads(self.rfile.readline())
            requests.append(req)
            params = req["parameters"]
            uid = req["request_id"]
            if req["operation"] == "document.save":
                reply = saved(uid, req["expected_update_stamp"])
            else:
                before = row(params["name"], "old", "old") if req["operation"] == SET else None
                value = params["value"]
                reply = receipt(uid, params["name"], value, value, req["operation"], before=before,
                                session_id=req["session_id"]).response.raw
                reply["result"]["document"].update(update_stamp=10 + len(requests), modified=True)
            if change:
                change(len(requests), reply)
            responses.append(reply)
            self.wfile.write(json.dumps(reply).encode() + b"\n")

    with socketserver.TCPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, args=(.01,), daemon=True)
        thread.start()
        try:
            yield server.server_address, requests, responses
        finally:
            server.shutdown()
            thread.join()


def cli_plan(address, steps):
    plan = [dict(operation=s.operation, parameters=s.parameters) for s in steps]
    with patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(plan).encode()))), \
            redirect_stdout(io.StringIO()) as stdout:
        rc = main(["--endpoint", "%s:%s" % address, "--session", "test", "batch", "-", *ARGS])
    return rc, json.loads(stdout.getvalue())


class ReferenceWireTests(unittest.TestCase):
    def setUp(self):
        settings = patch.dict("os.environ", {"SWCLI_TLS": "0", "SWCLI_TLS_CA_FILE": "",
                                              "SWCLI_TLS_SERVER_NAME": "", "SWCLI_AUTH_TOKEN_FILE": "",
                                              "SWCLI_PATH_TRANSLATE_CMD": ""})
        settings.start()
        self.addCleanup(settings.stop)

    def test_sdk_resolves_evaluation_preserves_context_and_explicit_stamp(self):
        def evaluate(index, reply):
            if index == 1:
                reply["result"]["property"]["evaluated_value"] = "文字"

        with daemon(evaluate) as (address, requests, responses):
            client = Client(endpoint="%s:%s" % address, session_id="test")
            steps = [add(), BatchStep(SET, {"name": "B", "value": ref(), "expected_value": "old"}, 20),
                     add("C", ref(2)), SAVE]
            result = client.execute_batch(steps, **CONTEXT)
        self.assertEqual([r.status for r in result], ["succeeded"] * 4)
        self.assertEqual([r["expected_update_stamp"] for r in requests], [10, 20, 12, 13])
        self.assertEqual(requests[1]["parameters"], dict(name="B", value="文字", expected_value="old", expected_type="text"))
        self.assertEqual(requests[2]["parameters"], dict(name="C", value="文字"))
        self.assertEqual(steps[1].parameters["value"], ref())
        self.assertEqual(len({r.request_id for r in result}), 4)
        for request, item in zip(requests, result):
            self.assertEqual(request["request_id"], item.request_id)
            self.assertEqual((request["lease_id"], request["document_id"], request["session_id"]),
                             (LEASE, DOC, "test"))

    def test_invalid_tail_sends_nothing(self):
        with daemon() as (address, requests, _):
            client = Client(endpoint="%s:%s" % address)
            for steps in ([add(), COPY, add("C", ref(3))], [add(), SAVE, COPY],
                          [add(), COPY, BatchStep(SET, {"name": "C", "value": ref()})],
                          [add(), COPY, BatchStep("document.save", {"extra": True})],
                          [add(), COPY, add("C", ref(field="session_id"))]):
                with self.subTest(steps=steps):
                    with self.assertRaises(ValueError):
                        client.execute_batch(steps, **CONTEXT)
                    code, reply = cli_plan(address, steps)
                    self.assertEqual((code, reply["receipts"], reply["error"]["type"]), (2, [], "InvalidBatch"))
            with self.assertRaises(ValueError):
                client.execute_batch([BatchStep(ADD, add().parameters, 11), COPY], **CONTEXT)
            self.assertEqual(requests, [])

    def test_context_is_fixed_before_io_and_midflight_session_drift_blocks_copy(self):
        def drift(index, reply):
            client.session_id = "changed"

        with daemon(drift) as (address, requests, _):
            client = Client(endpoint="%s:%s" % address, session_id="test")
            for field, value in (("document_id", "no"), ("lease_id", "no"), ("expected_update_stamp", True)):
                with self.assertRaises(ValueError):
                    client.execute_batch([add(), COPY], **{**CONTEXT, field: value})
            self.assertEqual(requests, [])
            result = client.execute_batch([add(), COPY], **CONTEXT)
            self.assertEqual(len(requests), 1)
            self.assertEqual([r.status for r in result], ["succeeded", "not_executed"])
            self.assertIn("session changed", str(result[1].error))

    def test_unusable_source_never_sends_placeholder_even_with_literal_stamp(self):
        def change(index, reply):
            alter(reply)
        for reason, alter in (
            ("session", lambda r: r["result"].update(session_id="other")),
            ("cached", lambda r: r["result"]["property"].update(resolution="cached")),
            ("document ID", lambda r: r["result"]["document"].update(document_id="d-others")),
            ("replayed", lambda r: r.update(replayed=True)),
        ):
            with self.subTest(reason=reason), daemon(change) as (address, requests, responses):
                client = Client(endpoint="%s:%s" % address, session_id="test")
                result = client.execute_batch([add(), BatchStep(ADD, COPY.parameters, 12), SAVE], **CONTEXT)
                self.assertEqual(len(requests), 1)
                self.assertEqual(result[0].response.raw, responses[0])
                if reason in ("session", "document ID"):
                    # A wrong target invalidates the write itself, even before a dependent step.
                    self.assertEqual([r.status for r in result], ["outcome_unknown", "not_executed", "not_executed"])
                    self.assertIsInstance(result[0].error, ProtocolError)
                    self.assertIn(reason, str(result[0].error))
                else:
                    self.assertEqual([r.status for r in result], ["succeeded", "not_executed", "not_executed"])
                    self.assertIn("batch reference blocked", str(result[1].error))

    def test_cli_preserves_prior_receipts_after_local_or_remote_failure(self):
        for stage in ("missing-value", "cached", "conflict", "unknown", "bad-id"):
            def change(index, reply):
                if stage == "missing-value" and index == 1:
                    reply["result"]["property"] = None
                if stage == "cached" and index == 1:
                    reply["result"]["property"].update(resolution="cached", was_resolved=False)
                if index == 2:
                    if stage == "bad-id":
                        reply["request_id"] = "other"
                    else:
                        code = "WorkerTimeout" if stage == "unknown" else "DocumentUpdateConflict"
                        reply.update(envelope(success=False, request_id=reply["request_id"],
                                              error=dict(code=code, message="stop")))
                        del reply["result"]

            with self.subTest(stage=stage), daemon(change) as (address, requests, responses):
                code, payload = cli_plan(address, [add(), COPY, SAVE])
                items = payload["receipts"]
                self.assertEqual(items[0]["response"], responses[0])
                if stage == "missing-value":
                    self.assertEqual((code, payload["error"]["step"]), (1, 1))
                    self.assertEqual(items[0]["error"]["type"], "ProtocolError")
                    expected = ["outcome_unknown", "not_executed", "not_executed"]
                else:
                    self.assertEqual((code, payload["error"]["step"]), (1, 2))
                    status = {"cached": "not_executed", "conflict": "failed"}.get(stage, "outcome_unknown")
                    if stage == "cached":
                        self.assertIn("batch reference blocked", items[1]["error"]["message"])
                        self.assertNotIn("response", items[1])
                    expected = ["succeeded", status, "not_executed"]
                self.assertEqual([r["status"] for r in items], expected)
                self.assertEqual(len(requests), 1 if stage in ("missing-value", "cached") else 2)
                self.assertNotIn("response", items[-1])

    def test_cli_reference_gate_with_proxy_and_readonly_reopen(self):
        def native_save_shape(index, reply):
            if index == 3:
                result = reply["result"]
                for field in ("document", "document_after"):
                    result[field].update(path=str(part), title="batch")
                for field in ("document_id", "current", "active"):
                    del result["document_after"][field]

        with tempfile.TemporaryDirectory() as tmp, daemon(native_save_shape) as (endpoint, requests, responses):
            root = Path(tmp)
            part = root / "batch.SLDPRT"
            observed = []

            def cli(label, *args, address=None, expected=0):
                observed.append(label)
                if label == "fixture":
                    part.write_bytes(b"mock part")
                if label == "batch":
                    with redirect_stdout(io.StringIO()) as out:
                        code = main(["--session", "test", "--endpoint", address, *args, "--json"])
                    self.assertEqual(code, expected)
                    reply = json.loads(out.getvalue())
                    received.update(reply)
                    return reply
                return dict(document=dict(type=1, path="" if label == "create" else str(part),
                                          document_id="d-123456" if label == "reopen" else DOC,
                                          modified=False, update_stamp=10),
                            api_errors=0, closed=True, count=0,
                            lease=dict(lease_id=LEASE, document_id=DOC, session_id="test"),
                            open_mode=dict(actual_read_only=True, actual="resolved",
                                           matches_request=True, view_only=False),
                            properties=[dict(name=args[-1], raw_value="persisted")])

            received = {}
            result = gate["drive_references"](root, endpoint, "test", cli)
            self.assertTrue(result["copied"])
            self.assertEqual(observed[-5:], ["reopen", "properties", "copied", "finish", "final"])
            self.assertEqual([r["parameters"] for r in requests],
                             [s.get("parameters", {}) for s in gate["REFERENCE_WIRE"]])
            self.assertEqual([r["expected_update_stamp"] for r in requests], [10, 11, 12])
            self.assertNotIn("document_id", responses[-1]["result"]["document_after"])
            for field, value in (("document_id", "d-others"), ("title", "wrong"), ("type", 2),
                                 ("path", "other.SLDPRT"), ("modified", True)):
                altered = deepcopy(received)
                altered["receipts"][-1]["response"]["result"]["document_after"][field] = value
                raw = [r["response"] for r in altered["receipts"]]
                with self.subTest(field=field), self.assertRaises(RuntimeError):
                    gate["verify_references"](altered, requests, raw,
                                              dict(document_id=DOC, lease_id=LEASE, session_id="test"), 10)
            for field, value in (("parameters", COPY.parameters), ("session_id", "other"),
                                 ("lease_id", "other"), ("expected_update_stamp", 10)):
                changed = deepcopy(requests)
                changed[1][field] = value
                with self.assertRaises(RuntimeError):
                    gate["verify_references"](received, changed, responses,
                                              dict(document_id=DOC, lease_id=LEASE, session_id="test"), 10)
