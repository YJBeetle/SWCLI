import json
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from types import SimpleNamespace as Obj
import unittest
from unittest import mock

from swcli.cli import build_parser, _typed_operation
from swcli.daemon.operations import OperationContext
from swcli.hosts import windows_variable_preview as host
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.parametric_edits import PREVIEW
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.plan = dict(configuration="Default", scope="all-configurations",
                         changes=[dict(name="depth", expected='"depth"=10', value=12)])
        self.ids = dict(document_id="d-abcdef", expected_update_stamp=7, lease_id="l-123456789abc")
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        path = self.root / "part.SLDPRT"
        path.write_bytes(b"source")

        def part(file, readonly):
            return Obj(GetPathName=str(file), GetTitle=file.name, GetUpdateStamp=7, GetSaveFlag=False,
                       IsOpenedReadOnly=readonly, IsOpenedViewOnly=False, SketchManager=Obj(ActiveSketch=None),
                       ConfigurationManager=Obj(ActiveConfiguration=Obj(Name="Default", IsDerived=False)),
                       SelectionManager=Obj(GetSelectedObjectCount2=lambda mark: 0),
                       GetEquationMgr=Obj(LinkToFile=False), ListAuxiliaryExternalFileReferencesCount=0,
                       Extension=Obj(HasDesignTable=False, ListExternalFileReferencesCount=0, NeedsRebuild2=0))

        self.part = part(path, True)
        app = self.app = Obj(ActiveDoc=self.part, GetDocumentCount=1, Visible=False,
                             GetDocumentDependencies2=lambda *a: None, IsSame=lambda a, b: int(a is b))
        entry = Obj(document=self.part, document_id=self.ids["document_id"])
        docs = mock.Mock()
        docs.resolve.return_value = entry
        docs.acquire_lease.return_value = {"lease_id": "copy"}
        docs.register.side_effect = lambda doc: Obj(document=doc, document_id="d-111111")
        self.ctx = OperationContext(app, PREVIEW, docs, "test", entry=entry, **self.ids)

        def opened(file, **kwargs):
            app.GetDocumentCount = 2
            app.ActiveDoc = part(Path(file), False)
            return dict(ok=True, open_mode=dict(actual="resolved", actual_read_only=False,
                                                view_only=False)), app.ActiveDoc

        def close(title):
            self.assertNotEqual(self.part.GetTitle, title)
            self.assertEqual(app.ActiveDoc.GetTitle, title)
            app.ActiveDoc = self.part
            app.GetDocumentCount = 1

        app.CloseDoc = mock.Mock(side_effect=close)
        self.opened = self.patch("open_windows_document_with_handle", side_effect=opened)
        self.patch("scoped_path")
        self.patch("equations", return_value=[])
        self.patch("tempfile", mkdtemp=lambda **kw: mkdtemp(dir=self.root, **kw))
        self.diff = self.patch("compare", side_effect=[
            dict(ok=True, added_mm3=0, removed_mm3=0, net_mm3=0, intersection_mm3=10),
            dict(ok=True, added_mm3=2, removed_mm3=0, net_mm3=2, intersection_mm3=10)])
        self.edit = self.patch("edit", return_value=dict(ok=True, attempted=True, cleanup_errors=[],
                                                        completed=["depth", "ForceRebuild3"]))

    def patch(self, name, **kwargs):
        patch = mock.patch.object(host, name, **kwargs)
        self.addCleanup(patch.stop)
        return patch.start()

    def test_preview(self):
        result = host.preview(self.ctx, self.plan)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["net_mm3"], 2)
        trial = self.edit.call_args.args[0]
        self.assertIsNot(trial.entry.document, self.part)
        self.assertEqual(trial.lease_id, "copy")
        self.ctx.documents.forget.assert_called_once_with("d-111111")
        self.assertEqual(list(self.root.iterdir()), [Path(self.part.GetPathName)])

    def test_refuse_before_copy(self):
        for obj, key, value in [(self.app, "Visible", True), (self.app, "GetDocumentCount", 2),
                                (self.part, "GetSaveFlag", True), (self.part, "GetUpdateStamp", 8),
                                (self.part, "IsOpenedReadOnly", False), (self.part.Extension, "HasDesignTable", True),
                                (self.part.GetEquationMgr, "LinkToFile", True),
                                (self.part.Extension, "ListExternalFileReferencesCount", -1),
                                (self.part, "ListAuxiliaryExternalFileReferencesCount", 1),
                                (self.app, "GetDocumentDependencies2", lambda *a: ["external"])]:
            with self.subTest(key=key), mock.patch.object(obj, key, value):
                self.assertFalse(host.preview(self.ctx, self.plan)["ok"])
        self.opened.assert_not_called()
        self.edit.assert_not_called()

    def test_invalid_baseline_never_reaches_setter(self):
        self.diff.side_effect = [dict(ok=True, added_mm3=1., removed_mm3=1., net_mm3=0., intersection_mm3=9.)]
        result = host.preview(self.ctx, self.plan)
        self.assertFalse(result["ok"])
        self.assertTrue(result["discarded"] and result["source_unchanged"])
        self.edit.assert_not_called()

    def test_changed_file_is_preserved(self):
        def change(ctx, data):
            Path(ctx.entry.document.GetPathName).write_bytes(b"changed")
            return self.edit.return_value
        self.edit.side_effect = change
        result = host.preview(self.ctx, self.plan)
        self.assertFalse(result["ok"])
        self.assertFalse(result["discarded"])
        self.assertNotIn("net_mm3", result)
        self.assertTrue(result["source_unchanged"])
        self.assertEqual(next(self.root.glob("swcli-preview-*/*.SLDPRT")).read_bytes(), b"changed")

    def test_first_error_survives_cleanup_failure(self):
        self.edit.side_effect = RuntimeError("trial failed")
        self.app.CloseDoc.side_effect = RuntimeError("close failed")
        result = host.preview(self.ctx, self.plan)
        self.assertEqual(result["error"]["message"], "trial failed")
        self.assertTrue(result["copy_attempted"])
        self.assertFalse(result["discarded"])
        self.assertIn("close failed", result["cleanup_errors"])
        self.assertTrue(Path(self.app.ActiveDoc.GetPathName).exists())
        self.ctx.documents.forget.assert_not_called()

    def test_foreground_change_does_not_close_user_document(self):
        def switch(*args):
            self.app.ActiveDoc = self.part
            return self.edit.return_value
        self.edit.side_effect = switch
        result = host.preview(self.ctx, self.plan)
        self.assertFalse(result["ok"])
        self.assertNotIn("net_mm3", result)
        self.app.CloseDoc.assert_not_called()

    def test_source_changed(self):
        def change(*args):
            self.part.GetUpdateStamp += 1
            return self.edit.return_value
        self.edit.side_effect = change
        result = host.preview(self.ctx, self.plan)
        self.assertFalse(result["source_unchanged"])
        self.assertFalse(result["ok"])
        self.assertNotIn("net_mm3", result)

    def test_contract(self):
        validate_operation_request(PREVIEW, self.plan, **self.ids)
        for key in self.ids:
            with self.assertRaises(ValueError):
                validate_operation_request(PREVIEW, self.plan, **dict(self.ids, **{key: None}))
        for plan in (dict(self.plan, restore_before_feature="x"), dict(self.plan, changes=self.plan["changes"]*2)):
            with self.assertRaises(ValueError):
                validate_operation_request(PREVIEW, plan, **self.ids)

    def test_clients_and_receipts(self):
        args = ["document", "preview-variables", "--document", self.ids["document_id"],
                "--if-update-stamp", "7", "--lease", self.ids["lease_id"], "--plan", json.dumps(self.plan), "--json"]
        self.assertEqual(_typed_operation(build_parser().parse_args(args)), (PREVIEW, self.plan, True, *self.ids.values()))
        result = host.preview(self.ctx, self.plan)
        result.update(session_id="test", document=dict(title="part", path="part.SLDPRT", type=1, modified=False,
                      update_stamp=7, document_id=self.ids["document_id"], current=False, active=True))
        validate_operation_result(PREVIEW, result)
        for change in (dict(discarded=False), dict(source_unchanged=False), dict(cleanup_errors=["failed"]),
                       dict(net_mm3=3), dict(completed=["depth"]), dict(ok=False, error=dict(type="X", message="Y"))):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(PREVIEW, dict(result, **change))
        reply = dict(api_version="swcli/v1", request_id="trial", duration_ms=5, success=True, result=result)
        with mock.patch("swcli.sdk.client.call_daemon", return_value=reply) as sdk, \
             mock.patch("swcli.mcp.call_daemon", return_value=reply) as mcp:
            Client(session_id="test").document.preview_variables(**self.plan, **self.ids, request_id="trial")
            DaemonBridge(session_id="test").call("execute", dict(operation=PREVIEW, parameters=self.plan,
                                                                 request_id="trial", **self.ids))
        for transport in (sdk, mcp):
            self.assertEqual(transport.call_args.args, (PREVIEW, self.plan))
