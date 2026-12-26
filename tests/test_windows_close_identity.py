from types import SimpleNamespace as NS
from unittest import TestCase, mock

from swcli.daemon.documents import DocumentRegistry
from swcli.daemon.operations import execute_operation
from swcli.hosts import windows_documents as docs
from swcli.result_schemas import validate_operation_result


def model(name):
    return NS(GetTitle=name, GetPathName="C:/fixture/" + name + ".SLDDRW",
              GetType=3, GetSaveFlag=False, GetUpdateStamp=4)


class CloseIdentityTests(TestCase):
    def setUp(self):
        self.a, self.b = model("A"), model("B")
        self.open = [self.a]
        self.app = NS(GetDocuments=lambda: tuple(self.open), ActiveDoc=self.a,
                      GetDocumentCount=lambda: len(self.open), CloseDoc=mock.Mock(),
                      IsSame=lambda a, b: int(a is b))
        client = NS()
        for patcher in (mock.patch.object(docs.sys, "platform", "win32"), mock.patch.dict(
                "sys.modules", {"win32com": NS(client=client), "win32com.client": client, "pythoncom": NS()})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def close(self):
        return docs.close_active_windows_document(app=self.app, document=self.a)

    def test_same_title_or_stale_object_never_enters_close(self):
        for entries in ([self.a, model("a")], [model("A")]):
            self.open = entries
            self.app.ActiveDoc = entries[0]
            self.assertEqual(self.close()["error"]["type"], "CloseTargetAmbiguous")
        self.app.CloseDoc.assert_not_called()

    def test_incomplete_inventory_after_close(self):
        self.app.CloseDoc.side_effect = lambda _: self.open.clear()
        result = self.close()
        self.assertFalse(result["closed"])
        self.assertEqual(result["error"]["type"], "CloseUnverified")

    def test_count_drift_after_close(self):
        self.app.CloseDoc.side_effect = lambda _: setattr(self.app, "GetDocumentCount", 0)
        self.assertEqual(self.close()["error"]["type"], "CloseUnverified")

    def test_noop_keeps_registry_and_lease(self):
        registry = DocumentRegistry(self.app)
        entry = registry.register(self.a)
        token = registry.acquire_lease(entry, session_id="s", ttl_seconds=30)["lease_id"]
        result = execute_operation(self.app, "document.close", {"discard": True}, documents=registry,
                                   session_id="s", document_id=entry.document_id, lease_id=token)
        validate_operation_result("document.close", result)
        self.assertEqual(result["error"]["type"], "CloseTargetStillOpen")
        self.assertFalse(result["closed"])
        self.assertIs(registry.register(self.a), entry)
        self.assertEqual(registry.active_lease(entry)["lease_id"], token)
        self.app.CloseDoc.assert_called_once_with("A")

    def test_surviving_document_and_implicitly_closed_reference(self):
        for keep in (True, False):
            self.open = [self.a, self.b]
            self.app.ActiveDoc = self.a
            def close(title):
                self.open = [self.b] if keep else []
                self.app.ActiveDoc = self.b if keep else None
            self.app.CloseDoc.side_effect = close
            self.assertTrue(self.close()["closed"])

    def test_new_wrapper_same_title_requires_matching_native_identity(self):
        self.open = [model("A")]
        self.app.ActiveDoc = self.open[0]
        self.app.IsSame = mock.Mock(side_effect=[1, 0])
        self.assertEqual(self.close()["error"]["type"], "CloseTargetAmbiguous")
        self.app.CloseDoc.assert_not_called()
