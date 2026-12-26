"""Reference transport, mutation and terminal receipt regressions without sockets."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from swcli.sdk import BatchStep, Client, ProtocolError
from swcli.secure_transport import ClientSecurity
from test_batch_reference_wire import CONTEXT, COPY, SAVE, cli_plan
from test_cli_batch import saved
from test_sdk_batch_references import SET, add, receipt, ref, row


class ReferenceGuardTests(unittest.TestCase):
    def setUp(self):
        self.client = Client(endpoint="127.0.0.1:3001", session_id="test")
        self.sent = []
        self.replies = []
        self.change = lambda index, reply: None
        daemon = patch("swcli.sdk.client.call_daemon", side_effect=self.send)
        daemon.start()
        self.addCleanup(daemon.stop)
        security = patch("swcli.sdk.client.ClientSecurity.from_environment", return_value=ClientSecurity())
        self.load_security = security.start()
        self.addCleanup(security.stop)

    def send(self, operation, params, **context):
        self.sent.append((operation, params, context))
        uid = context["request_id"]
        if operation == "document.save":
            result = saved(uid, context["expected_update_stamp"])
        else:
            name = params["name"]
            before = row(name, "old", "old") if operation == SET else None
            result = receipt(uid, name, params["value"], params["value"], operation, before=before).response.raw
            result["result"]["document"].update(modified=True, update_stamp=context["expected_update_stamp"])
        self.change(len(self.sent), result)
        self.replies.append(deepcopy(result))
        return result

    def test_changed_endpoint_never_receives_lease_or_value(self):
        def change(index, reply):
            self.client.endpoint = "127.0.0.1:3002"
        self.change = change
        receipts = self.client.execute_batch([add(), COPY, SAVE], **CONTEXT)
        self.assertEqual([r.status for r in receipts], ["succeeded", "not_executed", "not_executed"])
        self.assertIn("endpoint changed", str(receipts[1].error))
        self.assertEqual([context["endpoint"] for _, _, context in self.sent], ["127.0.0.1:3001"])

    def test_drift_after_guard_cannot_redirect_dispatch(self):
        dispatch = self.client._dispatch

        def drift(envelope, transport):
            if self.sent:
                self.client.endpoint = "127.0.0.1:3002"
            return dispatch(envelope, transport)
        with patch.object(self.client, "_dispatch", side_effect=drift):
            result = self.client.execute_batch([add(), COPY], **CONTEXT)
        self.assertEqual([r.status for r in result], ["succeeded", "succeeded"])
        self.load_security.assert_called_once_with()
        self.assertEqual([c["endpoint"] for _, _, c in self.sent], ["127.0.0.1:3001"] * 2)
        self.assertIs(self.sent[0][2]["security"], self.sent[1][2]["security"])

    def test_no_reference_retains_default_transport_and_save_handling(self):
        self.change = lambda i, reply: reply.update(replayed=True)
        result = self.client.execute_batch([SAVE], **CONTEXT)
        self.assertEqual(result[0].status, "succeeded")
        self.load_security.assert_not_called()
        self.assertNotIn("security", self.sent[0][2])

    def test_inconsistent_add_never_advances(self):
        for patch_result in (dict(changed=False), dict(mutation=dict(attempted=True, may_have_changed=False)),
                             dict(changed=False, mutation=dict(attempted=False, may_have_changed=False))):
            with self.subTest(fields=patch_result):
                self.sent.clear()
                self.change = lambda i, reply: reply["result"].update(patch_result)
                result = self.client.execute_batch([add(), COPY, SAVE], **CONTEXT)
                self.assertEqual([r.status for r in result], ["outcome_unknown", "not_executed", "not_executed"])
                self.assertIsInstance(result[0].error, ProtocolError)
                self.assertIn("mutation", str(result[0].error))
                self.assertEqual(result[0].response.raw, self.replies[-1])
                self.assertEqual(len(self.sent), 1)

    def test_exact_no_op_set_can_feed_another_ref_and_save(self):
        def change(index, reply):
            result = reply["result"]
            if index == 2:
                result.update(changed=False, mutation=dict(attempted=False, may_have_changed=False))
            if index == 4:
                result["session_id"] = "test"
                result["save_warnings"] = 1
                for field in ("document", "document_after"):
                    result[field]["path"] = r"C:\fixture\part.SLDPRT"
                for key in ("document_id", "current", "active"):
                    del result["document_after"][key]
        self.change = change
        edit = BatchStep(SET, dict(name="B", expected_value="old", value=ref()))
        result = self.client.execute_batch([add(value="old"), edit, add("C", ref(2)), SAVE], **CONTEXT)
        self.assertEqual([r.status for r in result], ["succeeded"]*4)
        self.assertEqual(self.sent[2][1]["value"], "old")

    def assert_terminal_unknown(self, steps, alter):
        self.sent.clear()
        self.change = lambda i, reply: alter(reply) if i == len(steps) else None
        code, result = cli_plan(("127.0.0.1", 3001), steps)
        self.assertEqual((code, result["ok"], result["error"]["step"]), (1, False, len(steps)))
        self.assertEqual(len(self.sent), len(steps))
        self.assertEqual([r["status"] for r in result["receipts"]],
                         ["succeeded"] * (len(steps)-1) + ["outcome_unknown"])
        last = result["receipts"][-1]
        self.assertEqual(last["response"], self.replies[-1])
        self.assertEqual(last["error"]["type"], "ProtocolError")

    def test_wire_failures_never_become_step_responses(self):
        for break_wire in (lambda r: r.update(request_id="foreign"),
                           lambda r: r["result"].update(action="document.save"),
                           lambda r: r.update(duration_ms=-1),
                           lambda r: r["result"].update(extra=float("nan")),
                           lambda r: r["result"].update(extra=chr(0xd800))):
            with self.subTest(change=break_wire):
                self.sent.clear()
                self.change = lambda i, raw: break_wire(raw)
                first, second = self.client.execute_batch([add(), COPY], **CONTEXT)
                self.assertEqual((first.status, second.status), ("outcome_unknown", "not_executed"))
                self.assertIsInstance(first.error, ProtocolError)
                self.assertIsNone(first.response)
                self.assertEqual(len(self.sent), 1)

    def test_unverified_native_error_cannot_replace_protocol_failure(self):
        self.change = lambda i, raw: raw.update(
            success=False, error=dict(code="Unverified", message="wrong status"))
        code, result = cli_plan(("127.0.0.1", 3001), [add(), COPY])
        self.assertEqual((code, result["ok"], result["error"]["type"]), (1, False, "ProtocolError"))
        first, second = result["receipts"]
        self.assertEqual((first["status"], second["status"]), ("outcome_unknown", "not_executed"))
        self.assertEqual(first["response"], self.replies[0])
        self.assertEqual(len(self.sent), 1)

    def test_invalid_terminal_property_is_not_cli_success(self):
        for alter in (lambda r: r.update(replayed=True),
                      lambda r: r["result"].update(property=None),
                      lambda r: r["result"].update(session_id="other"),
                      lambda r: r["result"].update(scope="configuration", configuration="C"),
                      lambda r: r["result"]["document"].update(document_id="d-others"),
                      lambda r: r["result"]["property"].update(resolution="cached", was_resolved=False),
                      lambda r: r["result"]["property"].update(raw_value="wrong")):
            with self.subTest(alter=alter):
                self.assert_terminal_unknown([add(), COPY], alter)

    def test_nontext_set_retains_native_response(self):
        def numeric(reply):
            for key in ("before", "property"):
                reply["result"][key].update(type="integer", type_code=3)
        self.change = lambda i, r: numeric(r) if i == 2 else None
        edit = BatchStep(SET, dict(name="B", expected_value="old", value=ref()))
        result = self.client.execute_batch([add(), edit], **CONTEXT)
        self.assertIsInstance(result[1].error, ProtocolError)
        self.assertEqual(result[1].response.raw, self.replies[-1])
        self.assertEqual(result[1].status, "outcome_unknown")

    def test_invalid_terminal_save_is_not_cli_success(self):
        for alter in (lambda r: r.update(replayed=True),
                      lambda r: r["result"].update(api_saved=False),
                      lambda r: r["result"].update(save_errors=1),
                      lambda r: r["result"].update(session_id="other"),
                      lambda r: r["result"]["document"].update(document_id="d-others"),
                      lambda r: r["result"]["document_after"].update(document_id="d-others"),
                      lambda r: r["result"]["document_after"].update(path="other"),
                      lambda r: r["result"]["document_after"].update(modified=True)):
            with self.subTest(alter=alter):
                self.assert_terminal_unknown([add(), COPY, SAVE], alter)
