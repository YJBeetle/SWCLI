"""Batch ordering and failure receipts through the existing SDK dispatcher."""

import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from swcli.daemon.client import call_daemon
from swcli.sdk import BatchStep, Client, ProtocolError, TransportError
from test_sdk import document, envelope


DOC = "d-ab12cd"
LEASE = "l-ab12cd345678"
CONTEXT = {"document_id": DOC, "lease_id": LEASE, "expected_update_stamp": 10}


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.client = Client(session_id="batch-test")
        self.save = BatchStep("document.save")

    @patch("swcli.sdk.client.call_daemon")
    def test_empty_and_invalid_plans_never_dispatch(self, call):
        self.assertEqual(self.client.execute_batch([], **CONTEXT), ())
        for invalid in [BatchStep("document.open"), BatchStep("document.save", {"extra": 1}),
                        BatchStep("document.save", expected_update_stamp=True)]:
            with self.subTest(step=invalid), self.assertRaises(ValueError):
                self.client.execute_batch([self.save, invalid], **CONTEXT)
        call.assert_not_called()

    @patch("swcli.sdk.client.call_daemon")
    def test_chains_exact_document_stamp_and_stops_at_first_conflict(self, call):
        def send(operation, parameters, **kwargs):
            request_id = kwargs["request_id"]
            if kwargs["expected_update_stamp"] == 10:
                return envelope({"ok": True, "action": operation, "document": document(10),
                                 "document_after": document(11), "api_saved": True,
                                 "save_errors": 0, "save_warnings": 0,
                                 "save_error_names": [], "save_warning_names": []},
                                request_id=request_id)
            return envelope(success=False, request_id=request_id,
                            error={"code": "DocumentUpdateConflict", "message": "changed"})

        call.side_effect = send
        result = self.client.execute_batch([self.save] * 3, **CONTEXT)
        self.assertEqual([item.status for item in result], ["succeeded", "failed", "not_executed"])
        self.assertEqual([entry.kwargs["expected_update_stamp"] for entry in call.call_args_list], [10, 11])
        for entry, receipt in zip(call.call_args_list, result):
            self.assertEqual(entry.kwargs["session_id"], "batch-test")
            self.assertEqual(entry.kwargs["document_id"], DOC)
            self.assertEqual(entry.kwargs["lease_id"], LEASE)
            self.assertEqual(receipt.response.request_id, receipt.request_id)
        self.assertEqual(len({item.request_id for item in result}), 3)
        self.assertEqual(result[1].response.error.message, "changed")
        self.assertIsNone(result[2].response)

    @patch("swcli.sdk.client.call_daemon")
    def test_update_conflict_after_cut_commit_retains_mutation_and_stops(self, call):
        from test_cut_end_contract import CONTEXT as cut_context, EDIT, parameters, success

        def send(operation, params, **kwargs):
            reply = envelope(success=False, request_id=kwargs["request_id"], error=error)
            reply["result"] = dict(ok=False, action=EDIT, mutation=mutation, cleanup_errors=[],
                                   error=dict(type=error["code"], message=error["message"]))
            return reply

        call.side_effect = send
        committed = success(EDIT)["mutation"]
        for mutation, status, message in [
            (committed, "outcome_unknown", "unexpected document state after rebuild"),
            (dict.fromkeys(committed, False), "failed", "cut document changed before face lookup"),
        ]:
            with self.subTest(status=status):
                call.reset_mock()
                error = dict(code="DocumentUpdateConflict", message=message)
                receipts = Client(session_id="cut-test").execute_batch(
                    [BatchStep(EDIT, parameters(EDIT)), self.save], **cut_context)
                self.assertEqual([r.status for r in receipts], [status, "not_executed"])
                self.assertEqual(receipts[0].response.result["mutation"], mutation)
                self.assertEqual(receipts[0].response.raw["error"], error)
                call.assert_called_once()

    @patch("swcli.sdk.client.call_daemon")
    def test_partial_conflict_without_clear_no_change_proof_is_unknown(self, call):
        def send(operation, params, **kwargs):
            reply = envelope(success=False, request_id=kwargs["request_id"],
                             error=dict(code="DocumentUpdateConflict", message="state changed"))
            reply["result"] = row
            return reply

        call.side_effect = send
        for row in ({"ok": False}, {"mutation": {"attempted": True}},
                    {"mutation": {"committed": True, "may_have_changed": False}}):
            with self.subTest(result=row):
                call.reset_mock()
                receipts = self.client.execute_batch([self.save, self.save], **CONTEXT)
                self.assertEqual([r.status for r in receipts], ["outcome_unknown", "not_executed"])
                self.assertEqual(receipts[0].response.result, row)
                call.assert_called_once()

    @patch("swcli.sdk.client.call_daemon")
    def test_ambiguous_failures_keep_first_evidence(self, call):
        def send(operation, parameters, **kwargs):
            reply = failure
            if reply is None:
                raise TimeoutError("response lost")
            return {**reply, "request_id": kwargs["request_id"]}

        call.side_effect = send
        for failure, error_type in [
            (None, TransportError),
            ({}, ProtocolError),
            (envelope(success=False, error={"code": "WorkerTimeout", "message": "timed out"}), None),
        ]:
            with self.subTest(failure=failure):
                call.reset_mock()
                result = self.client.execute_batch([self.save] * 2, **CONTEXT)
                self.assertEqual([item.status for item in result], ["outcome_unknown", "not_executed"])
                if error_type:
                    self.assertIsInstance(result[0].error, error_type)
                else:
                    self.assertEqual(result[0].response.raw["error"], failure["error"])
                call.assert_called_once()

    @patch("swcli.sdk.client.call_daemon")
    def test_stamp_from_other_document_is_never_reused(self, call):
        def send(operation, parameters, **kwargs):
            return envelope({"ok": True, "action": operation,
                             "document": {**document(11), "document_id": "d-other0"},
                             "document_after": document(11), "api_saved": True,
                             "save_errors": 0, "save_warnings": 0,
                             "save_error_names": [], "save_warning_names": []},
                            request_id=kwargs["request_id"])

        call.side_effect = send
        for stamp in (None, 12):
            call.reset_mock()
            result = self.client.execute_batch([self.save, BatchStep("document.save", expected_update_stamp=stamp)],
                                               **CONTEXT)
            self.assertEqual([item.status for item in result], ["outcome_unknown", "not_executed"])
            self.assertIsInstance(result[0].error, ProtocolError)
            call.assert_called_once()

    @patch("swcli.sdk.client.call_daemon")
    def test_save_chains_only_post_save_stamp_without_registry_id(self, call):
        from test_cli_batch import saved

        def send(operation, parameters, **kwargs):
            if operation != "document.save":
                return envelope(success=False, request_id=kwargs["request_id"],
                                error=dict(code="DocumentUpdateConflict", message="changed concurrently"))
            reply = saved(kwargs["request_id"], 10)
            result = reply["result"]
            result["document"].update(path=r"C:\fixture\part.SLDPRT", modified=True)
            after = result["document_after"]
            after.update(path=result["document"]["path"], update_stamp=post_stamp)
            for key in ("document_id", "current", "active"):
                del after[key]
            return reply

        call.side_effect = send
        for post_stamp, explicit, expected in ((11, None, 11), (10, None, 10), (None, None, None),
                                               (11, 12, 12), (None, 12, 12)):
            with self.subTest(post_stamp=post_stamp, explicit=explicit):
                call.reset_mock()
                edit = BatchStep("document.property-add", dict(name="A", value="one"), explicit)
                receipts = self.client.execute_batch([self.save, edit], **CONTEXT)
                self.assertEqual(receipts[0].status, "succeeded")
                self.assertNotIn("document_id", receipts[0].response.result["document_after"])
                if expected is None:
                    self.assertEqual(receipts[1].status, "not_executed")
                    self.assertIn("stamp", str(receipts[1].error))
                    call.assert_called_once()
                else:
                    self.assertEqual(receipts[1].status, "failed")
                    self.assertEqual(call.call_count, 2)
                    self.assertEqual(call.call_args.kwargs["expected_update_stamp"], expected)

    @patch("swcli.sdk.client.call_daemon")
    def test_contradictory_save_stops_even_with_explicit_next_stamp(self, call):
        from test_cli_batch import saved

        def send(operation, parameters, **kwargs):
            reply = saved(kwargs["request_id"], 10)
            mutate(reply["result"])
            return reply

        call.side_effect = send
        for mutate in (lambda r: r.update(api_saved=False), lambda r: r.update(save_errors=1),
                       lambda r: r.update(save_error_names=["disk"]), lambda r: r.update(session_id="other"),
                       lambda r: r["document"].update(update_stamp=9),
                       lambda r: r["document_after"].update(modified=True),
                       lambda r: r["document_after"].update(document_id="d-other0"),
                       lambda r: r["document_after"].pop("document_id"),  # Missing ID and empty path.
                       lambda r: r["document_after"].update(path="other.SLDPRT"),
                       lambda r: r["document_after"].update(title="other"),
                       lambda r: r["document_after"].update(type=2)):
            for tail in ([], [BatchStep("document.save", expected_update_stamp=12)]):
                with self.subTest(mutate=mutate, tail=tail):
                    call.reset_mock()
                    result = self.client.execute_batch([self.save, *tail], **CONTEXT)
                    self.assertEqual([r.status for r in result], ["outcome_unknown"] + ["not_executed"] * len(tail))
                    self.assertIsInstance(result[0].error, ProtocolError)
                    self.assertIs(result[0].response.raw, result[0].error.raw)
                    call.assert_called_once()


@unittest.skipUnless(os.environ.get("SWCLI_BATCH_NATIVE_PART"), "requires a disposable native part copy")
class NativeBatchTests(unittest.TestCase):
    def test_property_persists_and_later_write_is_skipped(self):
        client = Client()
        source = Path(os.environ["SWCLI_BATCH_NATIVE_PART"])
        folder = tempfile.mkdtemp(prefix="swcli-batch-")
        part = Path(folder) / source.name
        print("native batch artifact", part, flush=True)
        shutil.copyfile(source, part)
        opened = client.document.open(path=str(part)).require_result()["document"]
        doc = opened["document_id"]
        lease = None
        try:
            lease = client.document.lease.acquire(document_id=doc).require_result()["lease"]["lease_id"]
            name = "SWCLI_Batch_Persistence"
            steps = [
                BatchStep("document.property-add", {"name": name, "value": "persisted"}),
                BatchStep("document.save"),
                BatchStep("document.property-set", {"name": name, "value": "refused",
                                                    "expected_value": "wrong"}),
                BatchStep("document.property-set", {"name": name, "value": "must not run"}),
            ]
            with patch("swcli.sdk.client.call_daemon", wraps=call_daemon) as transport:
                results = client.execute_batch(steps, document_id=doc, lease_id=lease,
                                               expected_update_stamp=opened["update_stamp"])
            sent_ids = [call.kwargs["request_id"] for call in transport.call_args_list]
            print("batch transport request IDs", sent_ids, flush=True)
            for item in results:
                print(item.status, item.request_id, item.response.raw if item.response else item.error,
                      flush=True)
            self.assertEqual([item.status for item in results],
                             ["succeeded", "succeeded", "failed", "not_executed"])
            self.assertEqual(sent_ids, [item.request_id for item in results[:3]])
            saved = results[1].response.require_result()
            self.assertIs(saved["api_saved"], True)
            self.assertEqual(saved["save_errors"], 0)
            refused = results[2].response.result
            self.assertEqual(refused["mutation"], {"attempted": False, "may_have_changed": False})
            self.assertIn("no longer matches the expected value", results[2].response.error.message)
        finally:
            client.document.close(document_id=doc, lease_id=lease, discard=True).require_result()

        reply = client.document.open(path=str(part), read_only=True, mode="resolved")
        print("read-only reopen", reply.raw, flush=True)
        reopened = reply.require_result()
        reopened_id = reopened["document"]["document_id"]
        try:
            mode = reopened["open_mode"]
            self.assertIs(mode["actual_read_only"], True)
            self.assertIs(mode["view_only"], False)
            self.assertIs(mode["matches_request"], True)
            self.assertEqual(reopened["api_errors"], 0)
            observation = client.document.properties(document_id=reopened_id,
                                                     name=name).require_result()
            print("reopened", observation, flush=True)
            self.assertEqual(observation["properties"][0]["raw_value"], "persisted")
        finally:
            client.document.close(document_id=reopened_id, discard=True).require_result()
