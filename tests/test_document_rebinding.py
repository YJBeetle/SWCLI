"""The document, not its mutable name, owns the lease and the handles."""

import unittest
from unittest.mock import Mock, patch

from swcli.daemon import operations
from swcli.daemon.documents import (
    DocumentLeaseConflict, DocumentNotFound, DocumentPathConflict, DocumentRegistry,
)
import test_daemon


def part(name):
    return test_daemon.DaemonProtocolTests.FakeDocument(name, f"C:/{name}.SLDPRT")


class RebindingTests(unittest.TestCase):
    def setUp(self):
        self.a = part("A")
        self.app = test_daemon.DaemonProtocolTests.FakeApp([self.a], self.a)
        self.app.IsSame = lambda a, b: int(a is b)
        self.registry = DocumentRegistry(self.app)
        self.entry = self.registry.register(self.a)
        self.registry.set_current(self.entry, session_id="editor")
        self.lease = self.registry.acquire_lease(
            self.entry, session_id="editor", ttl_seconds=60
        )["lease_id"]

    def assert_owner(self):
        self.assertIs(self.registry.resolve(None, session_id="editor"), self.entry)
        self.assertEqual(self.registry.active_lease(self.entry)["lease_id"], self.lease)

    def discard(self, session_id):
        return operations.execute_operation(
            self.app, "document.close", {"discard": True},
            documents=self.registry, document_id="active", session_id=session_id,
        )

    @patch("swcli.daemon.operations.close_active_windows_document")
    def test_interactive_save_as_does_not_bypass_lease(self, close):
        self.entry.surface_cursors["old"] = object()
        for path in (self.a.path, "C:/changed.SLDPRT", "C:/renamed.SLDPRT"):
            self.a.path = path
            with self.assertRaises(DocumentLeaseConflict):
                self.discard("other")
            self.assertIs(self.registry.resolve("active"), self.entry)
            self.assert_owner()
        self.assertFalse(self.entry.surface_cursors)
        close.assert_not_called()

    def test_new_wrapper_and_first_save_preserve_session_and_lease(self):
        self.a.path = ""
        self.registry.refresh_key(self.entry)
        wrapper = part("saved")
        self.a.path = wrapper.path
        self.app.IsSame = lambda a, b: int({a, b} <= {self.a, wrapper})
        self.app.ActiveDoc = wrapper
        self.app.documents = [wrapper]
        self.assert_owner()
        self.assertIs(self.registry.resolve("active"), self.entry)
        self.assertIs(self.entry.document, wrapper)

    def test_original_path_reopened_first_is_a_distinct_document(self):
        reopened = part("A")
        self.a.path = "C:/renamed.SLDPRT"
        self.app.documents.insert(0, reopened)
        other = self.registry.register(reopened)
        self.assertIsNot(self.entry, other)
        self.assertIsNone(self.registry.active_lease(other))
        self.assert_owner()
        self.assertEqual(len(self.registry.list(session_id="editor")["documents"]), 2)

    def test_stale_proxy_key_does_not_grant_second_handle(self):
        self.app.ActiveDoc = part("different-name")
        self.app.IsSame = lambda a, b: 1
        with self.assertRaises(DocumentPathConflict):
            self.registry.resolve("active")
        self.assert_owner()

    def test_inconsistent_native_identity_cannot_reassign_lease(self):
        self.app.ActiveDoc = part("A")
        for values in ((1, 0), (2, 2), (True, True)):
            self.app.IsSame = Mock(side_effect=values)
            with self.assertRaises(DocumentPathConflict):
                self.registry.resolve("active")
            self.assert_owner()

    def test_missing_or_ambiguous_inventory_preserves_live_lease(self):
        self.app.GetDocumentCount = lambda: 1
        for documents in ([], [self.a, part("A")]):
            self.app.documents = documents
            with self.assertRaises(DocumentPathConflict):
                self.registry.sync()
            self.assertEqual(self.registry.active_lease(self.entry)["lease_id"], self.lease)
        self.app.documents = []
        self.app.GetDocumentCount = lambda: 0
        with self.assertRaises(DocumentNotFound):
            self.registry.resolve(self.entry.document_id)
        self.assertIsNone(self.registry.active_lease(self.entry))

    @patch("swcli.daemon.operations.close_active_windows_document")
    def test_unconfirmed_close_preserves_binding_and_lease(self, close):
        close.return_value = dict(ok=True, action="document.close", closed=False)
        result = operations.execute_operation(
            self.app, "document.close", {"discard": True}, documents=self.registry,
            session_id="editor", document_id="active", lease_id=self.lease,
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["type"], "CloseUnverified")
        self.assertTrue(result["document"]["current"])
        self.assertTrue(result["document"]["active"])
        self.assert_owner()

    def test_closing_last_assembly_retires_implicitly_closed_part(self):
        assembly = part("assembly")
        assembly.document_type = 2
        self.app.documents.append(assembly)
        self.app.ActiveDoc = assembly
        target = self.registry.register(assembly)

        def cascade(**kwargs):
            self.app.documents.clear()
            self.app.ActiveDoc = None
            self.a.GetPathName = Mock(spec=[], side_effect=AttributeError("<unknown>.GetPathName"))
            return dict(ok=True, action="document.close", closed=True)

        with patch("swcli.daemon.operations.close_active_windows_document", side_effect=cascade):
            result = operations.execute_operation(
                self.app, "document.close", {}, documents=self.registry,
                document_id=target.document_id, session_id="editor",
            )
        self.assertTrue(result["closed"])
        reopened = part("assembly")
        reopened.document_type = 2
        self.app.documents = [part("A"), reopened]
        self.app.ActiveDoc = reopened
        self.assertNotEqual(self.registry.register(reopened).document_id, target.document_id)
        self.a.GetPathName.assert_not_called()
        self.assertIsNone(self.registry.active_lease(self.entry))

    def test_assembly_reopen_preserves_other_document_and_lease(self):
        hidden = part("hidden")
        assembly = part("assembly")
        assembly.document_type = 2
        self.app.documents.extend([hidden, assembly])
        self.app.ActiveDoc = assembly
        previous = self.registry.register(hidden)
        target = self.registry.register(assembly)
        wrapper = part("A")
        self.app.IsSame = lambda a, b: int(a is b or {a, b} <= {self.a, wrapper})

        def cascade(**kwargs):
            self.app.documents = [wrapper]
            self.app.ActiveDoc = self.a
            hidden.GetPathName = Mock(spec=[], side_effect=AttributeError("<unknown>.GetPathName"))
            return dict(ok=True, action="document.close", closed=True)

        with patch("swcli.daemon.operations.close_active_windows_document", side_effect=cascade):
            result = operations.execute_operation(
                self.app, "document.close", {}, documents=self.registry,
                document_id=target.document_id, session_id="editor",
            )
        self.assertTrue(result["closed"])
        # Reopen directly, with no document.list to synchronize the registry.
        replacement = part("assembly")
        replacement.document_type = 2
        new_child = part("hidden")
        self.app.documents.extend([replacement, new_child])
        self.app.ActiveDoc = replacement
        self.assertNotEqual(self.registry.register(replacement).document_id, target.document_id)
        self.assertNotEqual(self.registry.register(new_child).document_id, previous.document_id)
        hidden.GetPathName.assert_not_called()
        self.assert_owner()

    def test_nonempty_close_does_not_revoke_leases_on_ambiguous_evidence(self):
        other = part("B")
        renamed = part("renamed")
        for docs, active, count in (
            ([other, other], other, 2), ([other], None, 1), ([other], self.a, 1),
            ([part("B")], other, 1), ([other], part("B"), 1),
            ([other], other, 2), ([other], other, -1),
            ([renamed], renamed, 1), ([other], other, True), ([other], other, 1.0),
        ):
            with self.subTest(documents=docs, active=active, count=count):
                r = DocumentRegistry(self.app)
                entry = r.register(self.a)
                r.register(other)
                r.register(part("C"))
                lease = r.acquire_lease(entry, session_id="owner", ttl_seconds=60)
                target = r.register(part("assembly"))
                self.app.ActiveDoc = active
                self.app.GetDocumentCount = lambda: count
                self.app.GetDocuments = lambda: docs
                r.forget_closed(target.document_id)
                self.assertEqual(r.active_lease(entry)["lease_id"], lease["lease_id"])

    def test_close_stops_retirement_when_count_drifts_during_identity_checks(self):
        other = part("B")
        self.registry.register(other)
        assembly = self.registry.register(part("assembly"))
        self.app.documents = [other]
        self.app.ActiveDoc = other
        self.app.GetDocumentCount = Mock(spec=[], side_effect=[1, 2])
        self.registry.forget_closed(assembly.document_id)
        self.assertEqual(self.app.GetDocumentCount.call_count, 2)
        self.assertEqual(self.registry.active_lease(self.entry)["lease_id"], self.lease)

    def test_close_never_expires_other_lease_on_uncertain_inventory(self):
        for count, docs, active in ((1, [], None), (0, [self.a], None), (0, [], self.a),
                                    (False, [], None), (0, False, None), (0, [], None)):
            with self.subTest(count=count, docs=docs, active=active):
                target = self.registry.register(part("assembly"))
                self.app.GetDocumentCount = lambda: count
                self.app.GetDocuments = (Mock(spec=[], side_effect=AttributeError("busy"))
                                         if type(count) is int and count == 0 and docs == [] and active is None
                                         else lambda: docs)
                self.app.ActiveDoc = active
                self.registry.forget_closed(target.document_id)
                self.assertEqual(self.registry.active_lease(self.entry)["lease_id"], self.lease)
