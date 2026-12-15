"""Portable V21 product tests: real dispatcher/registry/contracts, simulated COM.

These are not native evidence. No SOLIDWORKS, SSH or Windows is invoked.
"""
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace as Obj
from unittest import TestCase, mock

from swcli import cli, mcp, projected_view as view
from swcli.daemon.documents import DocumentRegistry
from swcli.daemon.operations import execute_operation
from swcli.daemon import projected_view_operations as ops
from swcli.hosts import windows_projected_view as host
from swcli.hosts.native_trace import trace_native_request
from swcli.operation_schemas import validate_operation_request, OPERATION_CATALOG
from swcli.result_schemas import validate_operation_result, OperationResultInvalid
from swcli.sdk import Client
from swcli.sdk.runtime import ProtocolError


class ProjectedView(TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name).resolve()
        self.source, self.file = root / "source.SLDPRT", root / "drawing.SLDDRW"
        self.source.write_bytes(b"synthetic-part")
        self.file.write_bytes(b"synthetic-drawing")
        self.part = Obj(GetType=1, GetTitle="part", GetPathName=str(self.source), GetSaveFlag=False,
            GetUpdateStamp=5, Extension=Obj(NeedsRebuild2=0), IsOpenedReadOnly=True, IsOpenedViewOnly=False,
            SketchManager=Obj(ActiveSketch=None), ConfigurationManager=Obj(ActiveConfiguration=Obj(Name="默认")))
        self.sheet = Obj(GetName="图纸1", GetProperties2=[6,13,2,1,0,.297,.210,1], GetTemplateName="",
                         TitleBlock=None, GetTemplateSketch=None)
        self.front = self.make_view("原前视", view.FRONT, [.12, .11], 7)
        pseudo = Obj(_oleobj_=True, Type=1, GetReferencedModelName="", GetSketch=None,
                     GetAnnotationCount=0, GetTableAnnotationCount=0, GetSketchPictureCount=0)
        self.selected = []
        self.manager = Obj(GetSelectedObjectCount2=lambda mark: len(self.selected),
            GetSelectedObjectType3=lambda index, mark: 12, GetSelectedObject6=lambda index, mark: self.selected[index-1],
            GetSelectedObjectMark=lambda index: 0)
        self.doc = Obj(GetType=3, GetTitle="drawing", GetPathName=str(self.file), GetSaveFlag=False, GetUpdateStamp=7,
            IsOpenedReadOnly=False, IsOpenedViewOnly=False, IsDetailingMode=False, GetCurrentSheet=self.sheet,
            GetSheetNames=["图纸1"], GetSheetCount=1, GetEditSheet=True, ActiveDrawingView=None,
            SketchManager=Obj(ActiveSketch=None), SelectionManager=self.manager,
            GetViews=[[pseudo, self.front]], GetFirstView=pseudo,
            Extension=Obj(NeedsRebuild2=0, GetOLEObjectCount=lambda _: 0), EditRebuild3=True)
        self.app = Obj(ActiveDoc=self.doc, GetDocumentCount=2, GetDocuments=[self.doc, self.part],
                       IsSame=lambda a,b: int(a is b), Visible=False, RevisionNumber="33.5.0")
        self.native_create = mock.Mock(side_effect=self.create_native)
        self.doc.CreateUnfoldedViewAt3 = self.native_create
        self.docs = DocumentRegistry(self.app)
        self.source_entry = self.docs.register(self.part)
        self.entry = self.docs.register(self.doc)
        self.docs.set_current(self.entry, session_id="v21")
        self.params = dict(source_document_id=self.source_entry.document_id)
        self.ctx = dict(document_id=self.entry.document_id, expected_update_stamp=7,
                       lease_id=self.docs.acquire_lease(self.entry, session_id="v21", ttl_seconds=3600)["lease_id"])
        self.select_mock = mock.Mock(side_effect=self.select_native)
        self.release_mock = mock.Mock(side_effect=self.release_native)
        for patcher in (mock.patch.object(host, "select", self.select_mock),
                        mock.patch.object(host, "_deselect_first", self.release_mock),
                        mock.patch.object(host, "_healthy", return_value={"healthy":True})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def make_view(self, name, rotation, xy, kind):
        x,y = xy
        return Obj(_oleobj_=True, GetName2=name, Type=kind, GetReferencedModelName=str(self.source),
            ReferencedDocument=self.part, ReferencedConfiguration="默认", IsModelLoaded=True, IsLightweight=False,
            PositionLocked=False, GetBaseView=None, GetAlignment=0, GetDependentViewCount=lambda *_: 0,
            UseSheetScale=True, UseParentScale=False, ScaleDecimal=2., ScaleRatio=[2.,1.], Position=list(xy),
            GetOutline=[x-.02,y-.012,x+.02,y+.012], ModelToViewTransform=Obj(ArrayData=rotation+[x,y,0,2,0,0,0]),
            GetAnnotationCount=0, GetTableAnnotationCount=0, GetSketchPictureCount=0)

    def select_native(self, drawing, name):
        self.assertIs(drawing, self.doc)
        self.assertEqual(name, self.front.GetName2)
        self.assertEqual(self.selected, [])
        self.selected.append(self.front)
        return True

    def release_native(self, manager):
        self.assertIs(manager, self.manager)
        self.selected.clear()
        return 1

    def create_native(self, x,y,z,not_aligned):
        self.assertEqual((z,not_aligned), (0.,False))
        self.assertEqual(self.selected, [self.front])
        child = self.make_view("上视", view.TOP, [x,y], 4)
        child.GetBaseView = self.front
        child.GetAlignment, child.UseSheetScale, child.UseParentScale = 2, False, True
        self.front.GetAlignment = 1
        self.front.GetDependentViewCount = lambda *_: 1
        self.doc.GetViews[0].append(child)
        self.doc.GetSaveFlag = True
        # Same native stamp intentionally: a one-shot ticket must still reject replay.
        return child

    def call(self, op=view.INSPECT, **extra):
        result = execute_operation(self.app, op, dict(self.params, **extra), documents=self.docs,
                                   session_id="v21", **self.ctx)
        validate_operation_result(op, result)
        return result

    def ticket(self):
        result = self.call()
        self.assertTrue(result["ok"], result)
        return {k: result[k] for k in ("sheet", "parent_view", "snapshot_id")}

    def test_create_each_projection_preserves_existing_front(self):
        for first in (False, True):
            with self.subTest(first=first):
                if first:
                    self.setUp()
                self.sheet.GetProperties2[4] = int(first)
                before = self.call()
                token = self.ticket()
                result = self.call(view.CREATE, **token)
                self.assertTrue(result["ok"], result)
                self.assertFalse(result["native_verified"])
                self.assertEqual(result["views"][0], dict(before["views"][0], alignment=1, dependent_count=1))
                self.assertEqual(result["views"][1]["base_same"], [1,1])
                self.native_create.assert_called_once_with(.12, .11+(-.05 if first else .05), 0., False)
                self.assertFalse(self.call(view.CREATE, **token)["mutation"]["attempted"])
                self.assertEqual(self.selected, [])

    def test_read_only_rediscovery_issues_no_ticket(self):
        token = self.ticket()
        self.assertTrue(self.call(view.CREATE, **token)["ok"])
        self.doc.GetSaveFlag, self.doc.IsOpenedReadOnly = False, True
        self.entry.projected_view_state.clear()
        result = self.call()
        self.assertTrue(result["ok"], result)
        self.assertNotIn("snapshot_id", result)
        self.assertFalse(self.call(view.CREATE, **token)["mutation"]["attempted"])
        self.assertEqual(self.select_mock.call_count, 1)

    def test_superseded_ticket_and_failed_inspection_invalidate(self):
        old, new = self.ticket(), self.ticket()
        self.assertFalse(self.call(view.CREATE, **old)["mutation"]["attempted"])
        self.assertIn("ticket", self.entry.projected_view_state)
        with mock.patch.object(self.front, "Type", 6):
            self.assertFalse(self.call()["ok"])
        self.assertFalse(self.call(view.CREATE, **new)["mutation"]["attempted"])
        self.native_create.assert_not_called()

    def test_only_empty_sheet_sketch_can_be_active(self):
        active = Obj(GetSketchBlockInstanceCount=0, GetSketchPictureCount=0, GetSketchSegments=None)
        self.doc.GetFirstView.GetSketch = self.doc.SketchManager.ActiveSketch = active
        for obj, attr, value in ((self.sheet, "GetTemplateSketch", active),
                                 (self.doc.GetFirstView, "Type", 7),
                                 (active, "GetSketchSegments", [object()]),
                                 (self.doc.SketchManager, "ActiveSketch", deepcopy(active))):
            with self.subTest(attr=attr), mock.patch.object(obj, attr, value):
                self.assertFalse(self.call()["ok"])
        self.native_create.assert_not_called()
        result = self.call(view.CREATE, **self.ticket())
        self.assertTrue(result["ok"], result)
        self.native_create.assert_called_once()

    def test_preflight_negative_controls_zero_native_write(self):
        changes = [(self.front,"Type",6), (self.front,"Type",True), (self.front,"GetBaseView",self.front),
            (self.front,"GetAlignment",1), (self.front,"GetAlignment",True), (self.front,"PositionLocked",True),
            (self.front,"GetDependentViewCount",lambda *_:1), (self.front,"UseSheetScale",2),
            (self.front,"UseParentScale",True), (self.front,"ReferencedConfiguration","other"),
            (self.front,"ReferencedDocument",deepcopy(self.part)), (self.front,"IsModelLoaded",False),
            (self.front,"IsLightweight",True), (self.front,"ScaleDecimal",1.99),
            (self.front,"GetAnnotationCount",1), (self.front,"GetOutline",[0,.01,.25,.2]),
            (self.front,"Position",[float("nan"),.11]), (self.part,"GetSaveFlag",True),
            (self.part,"IsOpenedReadOnly",False), (self.part.Extension,"NeedsRebuild2",1),
            (self.doc,"IsOpenedReadOnly",True), (self.doc,"IsDetailingMode",True),
            (self.doc,"IsOpenedViewOnly",True), (self.doc,"GetSaveFlag",True),
            (self.doc,"GetEditSheet",False), (self.doc,"ActiveDrawingView",self.front),
            (self.doc.SketchManager,"ActiveSketch",object()), (self.doc.Extension,"NeedsRebuild2",1),
            (self.sheet,"TitleBlock",object()), (self.sheet,"GetProperties2",[6,13,2,1,0,.420,.297,1]),
            (self.app,"Visible",True), (self.app,"RevisionNumber","33.4.0"),
            (self.app,"GetDocumentCount",3), (self.app,"IsSame",lambda *_:True)]
        for obj, key, value in changes:
            token = self.ticket()
            with self.subTest(key=key, value=value), mock.patch.object(obj, key, value):
                result = self.call(view.CREATE, **token)
                self.assertFalse(result["ok"], result)
                self.assertFalse(result["mutation"]["attempted"], result)
        self.native_create.assert_not_called()
        self.select_mock.assert_not_called()

    def test_unknown_equality_and_same_name_replacement(self):
        for invalid in (0, 2, True, 1., None):
            token = self.ticket()
            with mock.patch.object(self.app, "IsSame", return_value=invalid):
                self.assertFalse(self.call(view.CREATE, **token)["mutation"]["attempted"])
        token = self.ticket()
        self.doc.GetViews[0][1] = deepcopy(self.front)
        self.doc.GetViews[0][1].ReferencedDocument = self.part
        self.assertFalse(self.call(view.CREATE, **token)["mutation"]["attempted"])
        self.native_create.assert_not_called()

    def test_independent_same_shape_and_wrong_base_are_not_projection(self):
        self.assertTrue(self.call(view.CREATE, **self.ticket())["ok"])
        self.doc.GetSaveFlag, self.doc.IsOpenedReadOnly = False, True
        child = self.doc.GetViews[0][2]
        for key, value in (("Type",7), ("GetBaseView",None), ("GetBaseView",deepcopy(self.front)),
                           ("GetAlignment",0), ("UseParentScale",False), ("Position",[.12,.06])):
            with self.subTest(key=key), mock.patch.object(child,key,value):
                self.assertFalse(self.call()["ok"])

    def test_unowned_selection_is_not_cleared(self):
        token = self.ticket()
        self.selected.append(object())
        self.assertFalse(self.call(view.CREATE, **token)["mutation"]["attempted"])
        self.release_mock.assert_not_called()
        self.select_mock.assert_not_called()
        self.assertEqual(len(self.selected),1)

    def test_selection_wrong_identity_or_mark_refuses_before_creation(self):
        for mark in (1, True):
            token = self.ticket()
            with mock.patch.object(self.manager,"GetSelectedObjectMark",return_value=mark):
                result = self.call(view.CREATE, **token)
                self.assertFalse(result["mutation"]["attempted"])
                self.assertTrue(result["selection_attempted"])
                self.assertTrue(result["cleanup_errors"])
            # Separate isolated fake drawing, not product rearming.
            self.setUp()
        token = self.ticket()
        self.select_mock.side_effect = lambda *_: self.selected.append(object()) or True
        result = self.call(view.CREATE, **token)
        self.assertFalse(result["mutation"]["attempted"])
        self.assertTrue(result["cleanup_errors"])
        self.native_create.assert_not_called()
        self.release_mock.assert_not_called()

    def test_null_and_exception_creation_never_rearm_or_retry(self):
        for mode in ("null", "exception"):
            if mode == "exception":
                self.setUp()
            token = self.ticket()
            self.native_create.side_effect = None if mode == "null" else RuntimeError("first-native-error")
            self.native_create.return_value = None
            result = self.call(view.CREATE, **token)
            self.assertFalse(result["ok"])
            self.assertEqual(result["mutation"], dict(attempted=True, may_have_changed=True, native_succeeded=False))
            self.assertFalse(self.call(view.CREATE, **token)["mutation"]["attempted"])
            self.assertFalse(self.call()["ok"])
            self.native_create.assert_called_once()
            self.assertEqual(self.selected, [])

    def test_first_error_survives_cleanup_failure(self):
        token = self.ticket()
        self.native_create.side_effect = RuntimeError("first-native-error")
        self.release_mock.side_effect = RuntimeError("cleanup-error")
        result = self.call(view.CREATE, **token)
        self.assertEqual(result["error"]["message"], "first-native-error")
        self.assertEqual(result["cleanup_errors"][0]["message"], "cleanup-error")
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.release_mock.assert_called_once()

    def test_postwrite_failure_and_returned_identity(self):
        for failure in ("rebuild", "wrong-return", "moved-parent", "no-parent-scale"):
            if failure != "rebuild":
                self.setUp()
            token = self.ticket()
            original = self.create_native
            def create(*args):
                child = original(*args)
                if failure == "wrong-return":
                    return deepcopy(child)
                if failure == "moved-parent":
                    self.front.Position[0] += .001
                if failure == "no-parent-scale":
                    child.UseParentScale = False
                return child
            self.native_create.side_effect = create
            if failure == "rebuild":
                self.doc.EditRebuild3 = False
            result = self.call(view.CREATE, **token)
            self.assertFalse(result["ok"], failure)
            self.assertTrue(result["mutation"]["native_succeeded"])
            self.assertNotIn("views", result)
            self.native_create.assert_called_once()

    def test_file_stamp_source_and_expiry_drift(self):
        token = self.ticket()
        self.source.write_bytes(b"replaced")
        self.assertFalse(self.call(view.CREATE, **token)["mutation"]["attempted"])
        for target, name, value in ((self.part, "GetUpdateStamp", 6), (self.doc,"GetUpdateStamp",8)):
            token = self.ticket()
            with mock.patch.object(target, name, value):
                if target is self.doc:
                    with self.assertRaisesRegex(RuntimeError, "changed"):
                        self.call(view.CREATE, **token)
                else:
                    self.assertFalse(self.call(view.CREATE, **token)["mutation"]["attempted"])
        token = self.ticket()
        with mock.patch.object(ops.time,"monotonic",return_value=float("inf")):
            self.assertFalse(self.call(view.CREATE, **token)["mutation"]["attempted"])
        self.native_create.assert_not_called()

    def test_late_expiry_between_selection_and_creation(self):
        token = self.ticket()
        original = host.selected_parent
        count = 0
        def expire(*args):
            nonlocal count
            original(*args)
            count += 1
            if count == 2:
                clock.return_value = float("inf")
        with mock.patch.object(ops.time,"monotonic",return_value=0) as clock, \
             mock.patch.object(host,"selected_parent",side_effect=expire):
            result = self.call(view.CREATE, **token)
        self.assertFalse(result["mutation"]["attempted"])
        self.assertIn("expired",result["error"]["message"])
        self.native_create.assert_not_called()

    def test_terminal_stamp_drift_and_cleanup_child_replacement(self):
        token = self.ticket()
        original = host.selected_parent
        count = 0
        def drift(*args):
            nonlocal count
            original(*args)
            count += 1
            if count == 2:
                self.doc.GetUpdateStamp += 1
        with mock.patch.object(host,"selected_parent",side_effect=drift):
            result = self.call(view.CREATE, **token)
        self.assertFalse(result["mutation"]["attempted"])
        self.native_create.assert_not_called()
        self.setUp()
        token = self.ticket()
        def replace(_):
            old = self.doc.GetViews[0][2]
            replacement = deepcopy(old)
            replacement.ReferencedDocument, replacement.GetBaseView = self.part, self.front
            self.doc.GetViews[0][2] = replacement
            self.selected.clear()
            return 1
        self.release_mock.side_effect = replace
        result = self.call(view.CREATE, **token)
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["native_succeeded"])
        self.assertNotIn("views",result)
        self.native_create.assert_called_once()

    def test_source_lease_and_other_session_or_ticket_binding(self):
        token = self.ticket()
        for key, value in (("sheet","other"),("parent_view","other"),("snapshot_id","pv-"+"0"*64)):
            self.assertFalse(self.call(view.CREATE, **dict(token,**{key:value}))["mutation"]["attempted"])
            token = self.ticket()
        self.docs.acquire_lease(self.source_entry,session_id="other",ttl_seconds=3600)
        self.assertFalse(self.call(view.CREATE,**token)["mutation"]["attempted"])
        self.select_mock.assert_not_called()
        self.setUp()
        token = self.ticket()
        with self.assertRaises(RuntimeError):
            execute_operation(self.app, view.CREATE, dict(self.params,**token),documents=self.docs,
                              session_id="other",**self.ctx)
        with self.assertRaises(RuntimeError):
            execute_operation(self.app, view.CREATE, dict(self.params,**token),documents=self.docs,
                              session_id="v21",**dict(self.ctx,lease_id="l-000000000000"))
        self.native_create.assert_not_called()

    def test_request_contract_and_cli_sdk_mcp_routes(self):
        for op in view.OPERATIONS:
            extra = self.ticket() if op == view.CREATE else {}
            p = dict(self.params, **extra)
            verb = op.rsplit(".",1)[1]
            flags = [v for k,value in extra.items() for v in ("--"+k.replace("_","-"),value)]
            args = cli.build_parser().parse_args(["drawing","projected-view",verb,p["source_document_id"],
                "--document",self.ctx["document_id"],"--if-update-stamp","7","--lease",self.ctx["lease_id"],"--json",*flags])
            self.assertEqual(cli._typed_operation(args), (op,p,True,self.ctx["document_id"],7,self.ctx["lease_id"]))
            result = self.call(op, **extra)
            self.assertTrue(result["ok"], result)
            reply = dict(api_version="swcli/v1",request_id=verb,success=True,duration_ms=1,result=result)
            method = getattr(Client(session_id="v21").drawing.projected_view, verb)
            bridge = mcp.DaemonBridge(session_id="v21")
            with mock.patch("swcli.sdk.client.call_daemon",return_value=reply):
                self.assertTrue(method(**p,**self.ctx,request_id=verb).success)
            with mock.patch.object(mcp,"call_daemon",return_value=reply):
                self.assertTrue(bridge.call("execute",dict(operation=op,parameters=p,request_id=verb,**self.ctx))["success"])
            for bad in (dict(source_document_id="d-000000"), dict(native_verified=True), dict(session_id="other"),
                        dict(parent_view="wrong"), dict(target_position_m=[.12,.06])):
                changed = dict(reply,result=dict(result,**bad))
                with self.subTest(bad=bad), mock.patch("swcli.sdk.client.call_daemon",return_value=changed):
                    with self.assertRaises(ProtocolError):
                        method(**p,**self.ctx,request_id=verb)
                with mock.patch.object(mcp,"call_daemon",return_value=changed):
                    self.assertFalse(bridge.call("execute",dict(operation=op,parameters=p,request_id=verb,**self.ctx))["success"])
        for op in view.OPERATIONS:
            self.assertFalse(OPERATION_CATALOG[op].temporary_activation)
            for invalid in (dict(document_id="active"),dict(lease_id=None),dict(expected_update_stamp=True)):
                with self.assertRaises(ValueError):
                    validate_operation_request(op,self.params,**dict(self.ctx,**invalid))
        for p in (dict(self.params,x_m=.12), dict(self.params,not_aligned=False)):
            with self.assertRaises(ValueError):
                validate_operation_request(view.INSPECT,p,**self.ctx)

    def test_failure_receipts_and_trace_boundaries(self):
        token = self.ticket()
        log = io.StringIO()
        with mock.patch.dict(os.environ,SWCLI_TRACE_NATIVE_CALLS="1"), mock.patch("swcli.hosts.native_trace.sys.stderr",log):
            with trace_native_request("v21-create",view.CREATE):
                result = self.call(view.CREATE, **token)
        self.assertTrue(result["ok"],result)
        events = [json.loads(line) for line in log.getvalue().splitlines()]
        writes = [r for r in events if r["call"] == "CreateUnfoldedViewAt3"]
        self.assertEqual([r["phase"] for r in writes],["begin","end"])
        forbidden = {"CreateDrawViewFromModelView3","Create3rdAngleViews2","Create1stAngleViews2",
                     "Position.put","RemoveAlignment","AlignWithView","UseParentScale.put"}
        self.assertFalse(any(r["call"] in forbidden for r in events))
        self.assertTrue(any(r.get("value") == 1 and r["call"] == "IsSame" for r in events))
        self.assertNotIn(str(self.file),log.getvalue())
        failed = self.call(view.CREATE, **token)
        for invalid in (dict(failed, views=result["views"]),dict(failed,snapshot_id=token["snapshot_id"])):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(view.CREATE,invalid)
