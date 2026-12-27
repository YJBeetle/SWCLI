"""Portable adapter and SDK response validation. No native foreground assumptions."""
import json
import unittest
from unittest.mock import patch

from swcli.sdk import Client, ProtocolError, RemoteError, TransportError
from swcli.sdk.drafting_audit import MAX_DOCUMENTS, DraftingTarget, audit_drafting
from test_sdk import document, envelope
import test_document_drafting_standard as fixtures


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.client = Client(session_id="review")
        self.host = fixtures.DocumentDraftingStandardTests()
        self.host.setUp()
        self.plan = [DraftingTarget(f"d-{i:06d}", 20+i) for i in range(5)]
        self.calls = []
        self.change = {}

    def send(self, operation, parameters, **kw):
        i = len(self.calls)
        self.calls.append(kw)
        target = self.plan[i]
        self.assertEqual((operation, parameters), ("document.drafting-standard", {}))
        self.assertEqual((kw["document_id"], kw["expected_update_stamp"]),
                         (target.document_id, target.expected_update_stamp))
        self.assertEqual(kw["session_id"], "review")
        self.assertIsNone(kw["lease_id"])
        doc = dict(document(target.expected_update_stamp), document_id=target.document_id, active=i==0)
        result = dict(action=operation, ok=True, session_id="review", document=doc, **self.host.expected())
        raw = envelope(result, request_id=kw["request_id"])
        if i in self.change:
            self.change[i](raw, result)
        return raw

    def audit(self, n):
        with patch("swcli.sdk.client.call_daemon", side_effect=self.send):
            report = audit_drafting(self.client, self.plan[:n])
        self.host.assert_no_mutation()
        self.assertEqual([row.target for row in report.receipts], self.plan[:n])
        self.assertEqual(len(set(call["request_id"] for call in self.calls)), len(self.calls))
        json.dumps(report.to_dict(), allow_nan=False)
        return report

    def test_invalid_final_target_rejects_entire_plan(self):
        with patch("swcli.sdk.client.call_daemon") as send:
            for targets in [[], self.plan[:1], [self.plan[0]] * 2,
                            [DraftingTarget(f"d-{i:06d}", 1) for i in range(MAX_DOCUMENTS+1)],
                            *([self.plan[0], DraftingTarget(name, stamp)] for name, stamp in
                              [("active", 4), ("d-zzzzzi", 3), ("d-ab12cd", True), ("d-ab12cd", -1),
                               ("d-000000", 21), ("d-000001", None)])]:
                with self.subTest(targets=targets), self.assertRaises(ValueError):
                    audit_drafting(self.client, targets)
            send.assert_not_called()

    def test_same_title_distinct_targets_and_exact_paths(self):
        def different(raw, result):
            self.host.font.Bold = True
            self.host.units[3] = 4
            self.host.native["Integer", 13, 0] = 2
            self.host.native["Toggle", 57, 0] = True
            result.update(self.host.expected())
        self.change[2] = different
        report = self.audit(3)
        a, b, c = report.receipts
        self.assertEqual([a.status, b.status, c.status], ["baseline", "match", "different"])
        self.assertEqual(a.response.result["document"]["title"], c.response.result["document"]["title"])
        details = {d.path: (d.baseline, d.observed) for d in c.differences}
        self.assertEqual(details["standard", "value"], ("gb", "iso"))
        self.assertEqual(details["observed_defaults", "length_units", "decimal_places"], (2, 4))
        self.assertEqual(details["observed_defaults", "display", "grid.display", "value"], (False, True))
        self.assertEqual(details["observed_defaults", "annotation_font", "font", "bold"], (False, True))
        self.assertEqual(report.to_dict()["baseline_id"], self.plan[0].document_id)
        self.assertEqual(len(self.calls), 3)

    def test_baseline_not_replaced_after_failure(self):
        def refused(raw, result):
            raw.clear()
            raw.update(envelope(success=False, request_id=self.calls[0]["request_id"],
                                error=dict(code="DocumentUpdateConflict", message="stamp changed")))
        self.change[0] = refused
        report = self.audit(3)
        a, b, c = report.receipts
        self.assertEqual([a.status, b.status, c.status], ["failed", "no_baseline", "no_baseline"])
        self.assertIsInstance(a.error, RemoteError)
        self.assertEqual(a.to_dict()["error"]["code"], "DocumentUpdateConflict")
        self.assertIsNotNone(b.response)

    def test_binding_failures_do_not_look_like_matches(self):
        self.change = {
            1: lambda w, r: r.update(session_id="other"),
            2: lambda w, r: r["document"].update(update_stamp=12),
            3: lambda w, r: r["document"].update(document_id=self.plan[0].document_id),
            4: lambda w, r: w.update(replayed=True),
        }
        rows = self.audit(5).receipts
        self.assertEqual([r.status for r in rows], ["baseline"] + ["failed"] * 4)
        self.assertTrue(all(r.error is not None for r in rows[1:]))

    def test_missing_snapshot_wrong_coverage_and_timeout_do_not_hide_next_target(self):
        def timeout(raw, result):
            raise TimeoutError("unreachable")
        self.change = {
            1: lambda w, r: r.pop("observed_defaults"),
            2: lambda w, r: r["observed_defaults"]["coverage"]["display"].reverse(),
            3: timeout,
        }
        rows = self.audit(5).receipts
        self.assertEqual([r.status for r in rows], ["baseline", "failed", "failed", "failed", "match"])
        self.assertIsInstance(rows[1].error, ProtocolError)
        self.assertIsInstance(rows[3].error, TransportError)
        self.assertIsNotNone(rows[3].request_id)
        self.assertEqual(len(self.calls), 5)

    def test_mixed_types_and_unknown_standard(self):
        self.host.native["Integer", 13, 103] = 999

        def assembly(raw, result):
            self.host.document.GetType = lambda: 2
            result.update(self.host.expected())
            result["document"]["type"] = 2
        self.change[2] = assembly
        a, b, c = self.audit(3).receipts
        self.assertEqual((a.status, b.status, c.status), ("baseline", "indeterminate", "incompatible"))
        self.assertIn(("observed_defaults", "base_standards", "geometric_tolerance", "value"), b.unknown)

    def test_never_continue_with_different_peer(self):
        self.change[0] = lambda w, r: setattr(self.client, "session_id", "switched")
        result = self.audit(3)
        self.assertEqual(result.session_id, "review")
        self.assertEqual([r.status for r in result.receipts], ["baseline", "not_executed", "not_executed"])
        self.assertEqual(len(self.calls), 1)
