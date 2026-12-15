"""Offline controls for the single pinned active sheet change, with no actual CAD."""
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

from swcli import drawing_sheet_edits as edits
from swcli.daemon.documents import DocumentRegistry
from swcli.daemon.operations import execute_operation
from swcli.hosts import windows_blank_sheet_rename as native
from swcli.hosts.windows_open_modes import open_modes_host_scope
from swcli.result_schemas import validate_operation_result, OperationResultInvalid


class BlankRename(unittest.TestCase):
    def setup_context(self, context):
        value = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        return value

    def setUp(self):
        self.setup_context(open_modes_host_scope(True))
        self.path = Path(self.setup_context(TemporaryDirectory())).resolve() / "copy.SLDDRW"
        self.contents = bytes(26553)
        self.path.write_bytes(self.contents)
        self.setup_context(patch.object(native, "BLANK_SHA256", hashlib.sha256(self.contents).hexdigest()))
        self.setup_context(patch.object(native, "_runtime", return_value=True))
        self.tabs = [Obj(GetID=row["id"], GetName=row["name"], TitleBlock=None,
                         GetTemplateName="", GetTemplateSketch=None,
                         GetProperties2=(6, 13, 1, 1, False, .297, .210, True))
                     for row in edits.blank_rows(False)]
        self.views = [Obj(_oleobj_=True, Type=1, GetReferencedModelName="", GetAnnotationCount=0,
                          GetTableAnnotationCount=0, GetSketchPictureCount=0, GetSketch=Obj(
                              GetSketchBlockInstanceCount=0, GetSketchPictureCount=0,
                              GetSketchSegments=None, GetSketchPoints2=None)) for _ in range(2)]
        self.doc = d = Obj(
            GetType=3, GetTitle="copy", GetPathName=str(self.path), IsOpenedReadOnly=False,
            IsOpenedViewOnly=False, IsDetailingMode=False, GetSaveFlag=False, GetUpdateStamp=104,
            GetSheetCount=2, GetSheetNames=lambda: tuple(t.GetName for t in self.tabs),
            Sheet=lambda name: next(t for t in self.tabs if t.GetName == name),
            GetViews=((self.views[1],), (self.views[0],)), GetCurrentSheet=self.tabs[1],
            GetEditSheet=True, ActiveDrawingView=None, SketchManager=Obj(ActiveSketch=None),
            SelectionManager=Obj(GetSelectedObjectCount2=lambda _: 0),
            Extension=Obj(GetOLEObjectCount=lambda _: 0, NeedsRebuild2=0))
        self.app = Obj(Visible=False, RevisionNumber="33.5.0", GetDocumentCount=1, ActiveDoc=d,
                       IsSame=lambda a, b: int(a is b), GetDocuments=lambda: (d,))
        self.docs = DocumentRegistry(self.app)
        self.replace = Mock(side_effect=self.change)
        self.real_bind = native._bind_set_name
        self.bind = self.setup_context(patch.object(native, "_bind_set_name", return_value=self.replace))
        self.params = dict(expected_sheets=edits.blank_rows(False), expected_current_sheet_id=10,
                           sheet_id=10, expected_name="E22-Blank-2", new_name="E22-Checked")
        self.mode = dict(actual="unknown", actual_read_only=False, view_only=False, detailing_mode=False,
                         lightweight_count=0, resolved_count=0, unloaded_count=0)

    def open(self, **kwargs):
        result = dict(ok=True, open_mode=self.mode, api_errors=0, api_warnings=0,
                      document=dict(path=str(self.path), type=3, modified=False, update_stamp=104))
        with patch("swcli.daemon.operations.open_windows_document_with_handle", return_value=(result, self.doc)):
            execute_operation(self.app, "document.open", dict(path=str(self.path), mode="resolved", **kwargs),
                              documents=self.docs, session_id="mine")
        self.entry = self.docs.resolve(None, session_id="mine")
        self.lease = self.docs.acquire_lease(self.entry, session_id="mine", ttl_seconds=60)["lease_id"]

    def call(self, op=edits.RENAME, params=None):
        result = execute_operation(self.app, op, params or self.params, documents=self.docs,
                                   session_id="mine", document_id=self.entry.document_id,
                                   expected_update_stamp=self.doc.GetUpdateStamp, lease_id=self.lease)
        validate_operation_result(op, result)
        return result

    def change(self):
        self.assertIsNone(self.entry.blank_sheet_binding)
        self.tabs[1].GetName = "E22-Checked"
        self.doc.GetSaveFlag = True

    def test_only_active_sheet_changes_without_stamp_increment_or_save(self):
        self.open()
        result = self.call()
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["changed"] and result["native_write_available"])
        self.assertEqual(result["scope"], "private-e22-blank-fixed-v1")
        self.assertFalse(result["persistence_verified"])
        self.assertEqual(result["update_stamp"], 104)
        self.assertEqual(result["sheets"], edits.blank_rows(True))
        self.assertEqual(result["previous_sheets"], edits.blank_rows(False))
        self.assertEqual(self.path.read_bytes(), self.contents)
        self.replace.assert_called_once_with()
        self.assertIs(self.bind.call_args.args[0], self.tabs[1])
        for delta in (dict(scope=edits.SCOPE), dict(native_write_available=False), dict(current_sheet_id=5),
                      dict(sheets=edits.blank_rows(False)), dict(persistence_verified=True)):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(edits.RENAME, dict(result, **delta))

    def test_reply_rejects_drift_in_stamp_and_target(self):
        self.open()
        result = self.call()
        request = dict(request_id="r", session_id="mine", document_id=self.entry.document_id,
                       parameters=self.params, expected_update_stamp=104)
        response = dict(api_version="swcli/v1", request_id="r", success=True, result=result, duration_ms=0)
        edits.validate_reply(edits.RENAME, response, request)
        for change in (dict(expected_update_stamp=105), dict(parameters=dict(self.params, new_name="wrong"))):
            with self.assertRaises(ValueError):
                edits.validate_reply(edits.RENAME, response, dict(request, **change))

    def test_only_exact_request_and_no_reorder(self):
        self.open()
        for p in (dict(self.params, new_name="Other"),
                  dict(self.params, expected_name="Sheet1", sheet_id=5)):
            self.assertFalse(self.call(params=p)["mutation"]["attempted"])
        r = self.call(edits.REORDER, dict(expected_sheets=edits.blank_rows(False),
                                          expected_current_sheet_id=10, order=[10, 5]))
        self.assertEqual(r["error"]["type"], "DrawingSheetNativeUnverified")
        self.assertFalse(r["mutation"]["attempted"])
        self.assertFalse(self.call(params=dict(self.params, new_name="E22-Blank-2"))["changed"])
        self.replace.assert_not_called()

    def test_source_and_open_session_required(self):
        self.path.write_bytes(b"a" * 26553)
        self.open()
        self.assertIsNone(self.entry.blank_sheet_binding)
        self.path.write_bytes(self.contents)
        self.assertFalse(self.call()["mutation"]["attempted"])
        self.replace.assert_not_called()

    def test_same_bytes_new_file_is_not_the_opened_source(self):
        self.open()
        new = self.path.with_suffix(".tmp")
        new.write_bytes(self.contents)
        new.replace(self.path)
        self.assertFalse(self.call()["mutation"]["attempted"])
        self.replace.assert_not_called()

    def test_interactive_open_cannot_become_eligible(self):
        with open_modes_host_scope(False):
            self.open()
        self.assertIsNone(self.entry.blank_sheet_binding)
        self.assertFalse(self.call()["mutation"]["attempted"])
        self.replace.assert_not_called()

    def test_cross_session_and_foreign_registry_document(self):
        self.open()
        binding = self.entry.blank_sheet_binding
        from dataclasses import replace
        for update in (dict(session_id="someone-else"), dict(document=Obj())):
            self.entry.blank_sheet_binding = replace(binding, **update)
            self.assertFalse(self.call()["mutation"]["attempted"])
        self.replace.assert_not_called()

    def test_open_observation_errors_never_authorize_change(self):
        self.mode["observation_error"] = {"type": "Unknown"}
        self.open()
        self.assertIsNone(self.entry.blank_sheet_binding)
        self.assertFalse(self.call()["mutation"]["attempted"])
        self.replace.assert_not_called()

    def test_nonempty_and_unknown_views_or_state(self):
        self.open()
        for obj, field, value in (
                (self.views[0], "GetAnnotationCount", False), (self.views[1], "GetTableAnnotationCount", 1),
                (self.views[1], "GetSketchPictureCount", 1), (self.views[1], "GetReferencedModelName", "x"),
                (self.views[0].GetSketch, "GetSketchSegments", (1,)),
                (self.views[1].GetSketch, "GetSketchPoints2", (1,)),
                (self.views[0].GetSketch, "GetSketchBlockInstanceCount", 1),
                (self.doc.Extension, "GetOLEObjectCount", lambda _: 1), (self.doc.Extension, "NeedsRebuild2", 1),
                (self.doc, "GetViews", ((self.views[0],), (self.views[1], Obj()))),
                (self.doc, "GetViews", ((self.views[0],), (self.views[0],))),
                (self.tabs[0], "TitleBlock", Obj()), (self.tabs[1], "GetTemplateName", "template"),
                (self.doc, "GetCurrentSheet", self.tabs[0]), (self.doc, "GetUpdateStamp", 105),
                (self.app, "Visible", True), (self.app, "GetDocumentCount", 2),
                (self.app, "RevisionNumber", "33.4.0"), (self.doc, "IsOpenedReadOnly", True)):
            with self.subTest(field=field), patch.object(obj, field, value):
                result = self.call()
                self.assertFalse(result["ok"], result)
                self.assertFalse(result["mutation"]["attempted"])
        self.replace.assert_not_called()

    def test_lease_invalidated_before_write(self):
        self.open()
        def expire(sheet):
            self.docs.release_lease(self.lease, session_id="mine")
            return self.replace
        self.bind.side_effect = expire
        result = self.call()
        self.bind.assert_called_once()
        self.assertFalse(result["mutation"]["attempted"])
        self.replace.assert_not_called()

    def test_postwrite_lease_loss_fails_without_snapshot(self):
        self.open()
        def expired():
            self.change()
            self.docs.release_lease(self.lease, session_id="mine")
        self.replace.side_effect = expired
        self.assert_write_failure()

    def assert_write_failure(self):
        result = self.call()
        self.assertFalse(result["ok"])
        self.assertEqual(result["mutation"], dict(attempted=True, may_have_changed=True))
        self.assertNotIn("sheets", result)
        self.assertIsNone(self.entry.blank_sheet_binding)
        self.replace.assert_called_once()

    def test_void_setter_did_nothing(self):
        self.open()
        self.replace.side_effect = lambda: None
        self.assert_write_failure()

    def test_mutation_failure_ticket_cannot_replay(self):
        self.open()
        self.replace.side_effect = RuntimeError("COM outcome unknown")
        self.assert_write_failure()
        self.assertFalse(self.call()["mutation"]["attempted"])
        self.replace.assert_called_once()

    def test_wrong_native_return_is_not_a_success(self):
        self.open()
        self.replace.side_effect = lambda: True
        self.assert_write_failure()

    def test_new_content_after_write(self):
        self.open()
        def added():
            self.change()
            self.views[0].GetAnnotationCount = 1
        self.replace.side_effect = added
        self.assert_write_failure()

    def test_wrong_stamp_after_write(self):
        self.open()
        def bumped():
            self.change()
            self.doc.GetUpdateStamp += 1
        self.replace.side_effect = bumped
        self.assert_write_failure()

    def test_typed_dispatch(self):
        com = Obj(VT_VOID=24, VT_BSTR=8, DISPATCH_METHOD=1, MakeIID=str, IID_IDispatch="dispatch")
        dispatch = Obj(GetIDsOfNames=Mock(return_value=4), InvokeTypes=Mock(return_value=None))
        tab = Obj(_oleobj_=Obj(QueryInterface=Mock(return_value=dispatch)))
        with patch.dict("sys.modules", {"pythoncom": com}):
            self.real_bind(tab)()
        tab._oleobj_.QueryInterface.assert_called_once_with(native.SHEET_IID, "dispatch")
        dispatch.InvokeTypes.assert_called_once_with(4, 0, 1, (24, 0), ((8, 1),), "E22-Checked")
