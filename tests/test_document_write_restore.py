"""Real owned-worker restoration failure after the adapter returned a write receipt."""
import json
from unittest import TestCase

import test_restore_write_receipts as restore
from swcli.result_schemas import validate_operation_result


def part():
    return dict(document_id="d-abc123", title="Part", path="part.SLDPRT",
                modified=False, update_stamp=8, type=1, current=True, active=True)


def saved():
    return dict(action="document.save", ok=True, session_id="writer", document=part(),
                document_after=part(), api_saved=True, save_errors=0, save_error_names=[],
                save_warnings=2048, save_warning_names=["xml-invalid"])


class DocumentRestoreTests(TestCase):
    def worker(self, result, *, accepted=True):
        operation = result["action"]
        request = dict(session_id="writer", document_id="d-abc123", request_id="restore",
                       operation=operation, parameters={})
        response = restore.RestoreReceipts().worker(request, result)
        self.assertNotIn("snapshot.SLDPRT", json.dumps(response))
        if not accepted:
            self.assertNotIn("result", response)
            return
        partial = response["result"]
        validate_operation_result(operation, partial)
        self.assertFalse(partial["ok"])
        self.assertNotIn("document", partial)
        self.assertNotIn("document_after", partial)
        return partial

    def test_save_keeps_codes_and_first_error(self):
        for ok in (True, False):
            result = saved()
            if not ok:
                result.update(ok=False, api_saved=False, save_errors=1, save_error_names=["generic-save-error"],
                              error=dict(type="SaveFailed", message="first"))
            with self.subTest(ok=ok):
                partial = self.worker(result)
                self.assertEqual(partial["api_saved"], ok)
                self.assertEqual(partial["save_errors"], result["save_errors"])
                self.assertEqual(partial["save_warnings"], 2048)
                self.assertTrue(partial["error"]["save_attempted"])
                self.assertTrue(partial["error"]["may_have_changed"])
                if not ok:
                    self.assertEqual(partial["error"]["message"], "first")
                    self.assertEqual(partial["error"]["worker_error"]["type"], "NativeCommandRestoreFailed")

    def test_lost_save_response_stays_unknown(self):
        partial = self.worker(dict(action="document.save", ok=False, session_id="writer",
                                   error=dict(type="RuntimeError", message="Save3 RPC failed",
                                              save_attempted=True, may_have_changed=True)))
        self.assertNotIn("api_saved", partial)
        self.assertTrue(partial["error"]["may_have_changed"])

    def test_metadata_first_error_and_postcheck_warning_survive(self):
        for operation in ("document.property-set", "document.property-add", "document.property-delete",
                          "document.units-set", "document.summary-set"):
            with self.subTest(operation=operation):
                result = dict(action=operation, ok=False, session_id="writer",
                              error=dict(type="RuntimeError", message="native write failed"),
                              warnings=[dict(code="document-descriptor-unavailable", message="lost")],
                              mutation=dict(attempted=True, may_have_changed=True))
                partial = self.worker(result)
                self.assertEqual(partial["mutation"], result["mutation"])
                self.assertEqual(partial["error"]["message"], "native write failed")
                self.assertEqual(partial["error"]["worker_error"]["type"], "NativeCommandRestoreFailed")
                self.assertEqual(partial["warnings"], result["warnings"])

    def test_noop_and_completed_summary_keep_distinct_mutation_boundaries(self):
        for changed in (True, False):
            result = dict(action="document.summary-set", ok=True, session_id="writer", document=part(),
                          field="author", before_value="old", value="new" if changed else "old", changed=changed,
                          mutation=dict(attempted=changed, may_have_changed=changed))
            partial = self.worker(result)
            self.assertEqual(partial["mutation"], result["mutation"])
            self.assertIs(partial["changed"], changed)

    def test_no_foreign_or_malformed_receipt(self):
        for change in (dict(document=dict(part(), document_id="d-zzz999")), dict(session_id="other"),
                       dict(api_saved=False), dict(save_errors=1), dict(api_saved="yes")):
            with self.subTest(change=change):
                self.worker(dict(saved(), **change), accepted=False)
