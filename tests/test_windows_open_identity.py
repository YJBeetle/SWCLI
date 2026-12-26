import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from swcli.daemon.documents import DocumentRegistry
from swcli.daemon.operations import execute_operation
from swcli.result_schemas import validate_operation_result
from tests.save_as_fixture import Variant


class OpenIdentityTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name).resolve()
        self.target = root / "model.SLDPRT"
        self.target.write_bytes(b"part")
        self.other = root / "other" / self.target.name
        self.other.parent.mkdir()

    def run_open(self, reported, kind=1, *, explicit=False):
        previous = SimpleNamespace(GetTitle="Previous", GetPathName="", GetType=1,
                                   GetSaveFlag=True, GetUpdateStamp=10)
        returned = SimpleNamespace(GetTitle=self.target.name, GetPathName=str(reported),
                                   GetType=kind, GetSaveFlag=False, GetUpdateStamp=54,
                                   IsOpenedViewOnly=False, IsOpenedReadOnly=False)
        app = SimpleNamespace(
            ActiveDoc=returned, GetDocuments=[previous, returned], CloseDoc=mock.Mock(),
            OpenDoc6=mock.Mock(return_value=returned), OpenDoc7=mock.Mock(return_value=returned),
            GetOpenDocumentByName=lambda _: None,
            GetOpenDocSpec=lambda _: SimpleNamespace(Error=0, Warning=0),
        )
        registry = DocumentRegistry(app)
        registry.set_current(registry.register(previous), session_id="test")
        client = SimpleNamespace(VARIANT=Variant)
        modules = {"pythoncom": SimpleNamespace(VT_BYREF=0x4000, VT_I4=3),
                   "win32com": SimpleNamespace(client=client), "win32com.client": client}
        params = {"path": str(self.target)}
        if explicit:
            params["mode"] = "resolved"
        with mock.patch.object(sys, "platform", "win32"), mock.patch.dict(sys.modules, modules):
            result = execute_operation(app, "document.open", params, documents=registry, session_id="test")
        validate_operation_result("document.open", result)
        app.CloseDoc.assert_not_called()
        self.assertEqual((app.OpenDoc6.call_count, app.OpenDoc7.call_count),
                         (0, 1) if explicit else (1, 0))
        current = registry.resolve(None, session_id="test")
        self.assertIs(current.document, returned if result["ok"] else previous)
        return result

    def test_same_name_different_file_missing_path_and_wrong_type(self):
        self.other.write_bytes(self.target.read_bytes())
        for explicit in (False, True):
            for reported, kind in ((self.other, 1), ("", 1), (self.target.name, 1),
                                   (self.target, 2), (self.other.with_name("missing.SLDPRT"), 1)):
                with self.subTest(explicit=explicit, path=reported, kind=kind):
                    result = self.run_open(reported, kind, explicit=explicit)
                    self.assertFalse(result["ok"])
                    self.assertEqual(result["error"]["type"], "OpenDocumentMismatch")

    def test_exact_path_and_same_file_alias(self):
        os.link(self.target, self.other)
        for explicit in (False, True):
            for reported in (self.target, self.other):
                with self.subTest(explicit=explicit, path=reported):
                    result = self.run_open(reported, explicit=explicit)
                    self.assertTrue(result["ok"], result)
                    self.assertEqual(result["document"]["path"], str(reported))
