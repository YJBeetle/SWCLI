"""Public path with a real registry, real guards and simulated COM."""
from copy import deepcopy
from pathlib import Path
import tempfile
from unittest import TestCase, mock

import test_drawing_view_move as private
from swcli import cli, mcp, drawing_view as view
from swcli.daemon import view_generation as generation
from swcli.daemon.documents import DocumentRegistry
from swcli.daemon.operations import execute_operation
from swcli.hosts import windows_drawing_view as host
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client
from swcli.sdk.runtime import ProtocolError


class PublicView(TestCase):
    def setUp(self):
        private_trial = private.TrialTests()
        private_trial.setUp()
        f = self.f = private_trial.f
        self.right = right = f.views[2]
        right.Type, right.UseSheetScale = 7, True
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        directory = Path(tmp.name).resolve()
        self.source = directory / "custom.SLDPRT"
        self.drawing = directory / "original.SLDDRW"
        for path in (self.source, self.drawing):
            path.write_bytes(path.name.encode()*128)
        f.app.Visible = False
        f.app.RevisionNumber = "33.5.0"
        f.app.GetDocuments = [f.doc, f.part]
        f.doc.GetTitle = "drawing"
        f.part.GetTitle = "part"
        f.part.GetModelViewNames = ("*Front", "*Right")
        f.part.GetStandardViewRotation = lambda index: {
            4: (0., 0., 1., 0., 1., 0., -1., -0., -0.),
            1: (1., 0., 0., 0., 1., 0., 0., 0., 1.),
        }[index]
        f.doc.GetPathName = str(self.drawing)
        f.part.GetPathName = right.GetReferencedModelName = str(self.source)
        self.docs = docs = DocumentRegistry(f.app)
        source_id = docs.register(f.part).document_id
        entry = docs.register(f.doc)
        drawing_id = entry.document_id
        docs.set_current(entry, session_id="trial")
        self.params = dict(source_document_id=source_id)
        self.ctx = dict(document_id=drawing_id, expected_update_stamp=7,
                        lease_id=docs.acquire_lease(entry, session_id="trial", ttl_seconds=60)["lease_id"])
        self.history = [
            ("document.create", None, dict(type="part"), dict(document=dict(path="", document_id="part"))),
            ("sketch.rectangle", "part", dict(plane="front",width_mm=40,height_mm=30), dict(sketch=dict(sketch_id="r"))),
            ("feature.extrude", "part", dict(sketch_id="r",depth_mm=8), {}),
            ("sketch.circle", "part", dict(plane="front",center_x_mm=-8,center_y_mm=-3,radius_mm=2), dict(sketch=dict(sketch_id="a"))),
            ("feature.cut-extrude", "part", dict(sketch_id="a",end_condition="through-all"), {}),
            ("sketch.circle", "part", dict(plane="front",center_x_mm=10,center_y_mm=5,radius_mm=3), dict(sketch=dict(sketch_id="b"))),
            ("feature.cut-extrude", "part", dict(sketch_id="b",end_condition="through-all"), {}),
            ("document.save-as", "part", dict(output=str(self.source)), self.saved(self.source)),
            ("document.close", "part", {}, {}),
            ("document.open", None, dict(path=str(self.source), read_only=True, mode="resolved"),
             dict(open_mode=dict(actual_read_only=True, actual="resolved", view_only=False), api_errors=0,
                  document=dict(path=str(self.source), document_id=source_id, modified=False, update_stamp=5))),
            ("document.create", None, dict(type="drawing",projection="third-angle"), dict(document=dict(path="",document_id=drawing_id,update_stamp=7))),
            (view.INSERT, drawing_id, self.params, dict(sheet="图纸1", view="right", configuration="默认")),
            ("document.save-as", drawing_id, dict(output=str(self.drawing)), self.saved(self.drawing)),
        ]
        docs.view_generation = self.replay(self.history)
        self.put = mock.Mock(side_effect=self.shift)

    def shift(self, view_handle, xy):
        self.assertIs(view_handle, self.right)
        self.assertEqual(xy, [.1495, .125])
        view_handle.Position = xy
        view_handle.GetOutline[0] += .001
        view_handle.GetOutline[2] += .001
        view_handle.ModelToViewTransform.ArrayData[9] += .001
        self.f.doc.GetSaveFlag = True  # stamp remains unchanged in 48998737128

    def saved(self, path):
        return dict(document=dict(path=str(path), modified=False, update_stamp=7),
                    api_saved=True, save_errors=0, save_warnings=0)

    def replay(self, steps):
        state = None
        for op, owner, p, result in steps:
            if owner:
                result.setdefault("document", {})["document_id"] = owner
            request = dict(operation=op, parameters=p, document_id=owner, session_id="trial")
            state = generation.advance(generation.pending(state, request), request, dict(result, ok=True))
        return state

    def call(self, op=view.POSITION, **p):
        with mock.patch.object(host, "_put", self.put):
            result = execute_operation(self.f.app, op, dict(self.params, **p), documents=self.docs,
                                       session_id="trial", **self.ctx)
        validate_operation_result(op, result)
        return result

    def ticket(self):
        result = self.call()
        return {k: result[k] for k in ("sheet", "view", "snapshot_id")}

    def test_late_document_change_during_ticket_identity_blocks_move(self):
        from swcli.daemon import drawing_view_operations as operations
        token = self.ticket()
        original = operations._same
        sheet = self.f.doc.GetCurrentSheet

        def changed(app, first, second):
            matched = original(app, first, second)
            if second is sheet:
                self.f.doc.GetUpdateStamp = 8
            return matched

        with mock.patch.object(operations, "_same", side_effect=changed):
            result = self.call(view.MOVE, **token)
        self.assertFalse(result["mutation"]["attempted"])
        self.assertIn("stamp", result["error"]["message"])
        self.put.assert_not_called()

    def test_lock_after_observation_blocks_scale(self):
        from swcli.daemon import drawing_view_operations as operations
        token = self.ticket()
        original = operations._same

        def locked(app, first, second):
            matched = original(app, first, second)
            if second is self.f.doc.GetCurrentSheet:
                self.right.PositionLocked = True
            return matched

        with mock.patch.object(operations, "_same", side_effect=locked), mock.patch.object(host, "_put_scale") as put:
            result = self.call(view.SCALE, **token)
        self.assertFalse(result["mutation"]["attempted"])
        self.assertIn("became locked", result["error"]["message"])
        put.assert_not_called()

    def test_move_and_reopen_same_stamp(self):
        old, fresh = self.ticket(), self.ticket()
        self.assertFalse(self.call(view.MOVE, **old)["mutation"]["attempted"])
        changed = self.call(view.MOVE, **fresh)
        self.assertTrue(changed["ok"], changed)
        self.assertEqual(changed["update_stamp"], 7)
        self.assertFalse(self.call(view.MOVE, **fresh)["mutation"]["attempted"])
        self.put.assert_called_once()
        self.docs.view_generation = None
        self.f.doc.IsOpenedReadOnly, self.f.doc.GetSaveFlag = True, False
        reopened = self.call()
        self.assertEqual(reopened["position_m"], [.1495, .125])
        self.assertNotIn("snapshot_id", reopened)
        self.assertFalse(self.call(view.MOVE, **fresh)["mutation"]["attempted"])

    def test_real_insertion_handler_requires_blank_and_generated_source(self):
        self.docs.view_generation = self.replay(self.history[:11])
        doc = self.f.doc
        doc.GetPathName = ""
        self.docs.refresh_key(self.docs._entries[self.ctx["document_id"]])
        doc.GetViews[0].pop()
        def create(*args):
            self.assertEqual(args, (str(self.source), "*Right", .1485, .125, 0.))
            doc.GetViews[0].append(self.right)
            doc.GetSaveFlag = True
            doc.GetTitle = "renamed drawing"
            return self.right
        with mock.patch.object(host, "_healthy"), mock.patch.object(doc, "CreateDrawViewFromModelView3",
                                                                       side_effect=create) as insert:
            with mock.patch.object(doc.GetCurrentSheet, "TitleBlock", object()):
                self.assertFalse(self.call(view.INSERT)["mutation"]["attempted"])
            self.assertTrue(self.call(view.INSERT)["ok"])
            self.assertFalse(self.call(view.INSERT)["mutation"]["attempted"])
            insert.assert_called_once()

    def test_only_unique_native_spelling_and_confirmed_rotations_before_insert(self):
        self.docs.view_generation = self.replay(self.history[:11])
        doc, part = self.f.doc, self.f.part
        doc.GetPathName = ""
        self.docs.refresh_key(self.docs._entries[self.ctx["document_id"]])
        doc.GetViews[0].pop()
        headers = ("*正视于", "*前视", "*后视", "*左视", "*右视", "*上视", "*下视",
                   "*等轴测", "*上下二等角轴测", "*左右二等角轴测")
        raw = part.GetStandardViewRotation
        with mock.patch.object(host, "_healthy"), mock.patch.object(
                doc, "CreateDrawViewFromModelView3", create=True, return_value=None) as insert:
            for names in (None, (), ("*Right", "*Right"), ("*Right", "*右视"), ("*右视", "*右视"),
                          ("*right",), ("右视",), ("*右視",), ("*右视 ",), ("*Right", False), " *Right"):
                part.GetModelViewNames = names
                with self.subTest(names=names):
                    self.assertFalse(self.call(view.INSERT)["mutation"]["attempted"])
            part.GetModelViewNames = lambda: headers
            for key in (4, 1):
                for invalid in (None, [0.]*9, raw(key)[:8], (True, *raw(key)[1:]),
                                (float("nan"), *raw(key)[1:]), (float("inf"), *raw(key)[1:])):
                    part.GetStandardViewRotation = lambda i: invalid if i == key else raw(i)
                    with self.subTest(key=key, invalid=invalid):
                        self.assertFalse(self.call(view.INSERT)["mutation"]["attempted"])
            insert.assert_not_called()
            part.GetStandardViewRotation = mock.Mock(side_effect=raw)
            part.GetNamedViewRotation = mock.Mock(side_effect=AssertionError)
            result = self.call(view.INSERT)
            self.assertFalse(result["ok"])
            self.assertTrue(result["mutation"]["attempted"])
            self.assertFalse(result["mutation"]["native_succeeded"])
            self.assertEqual(part.GetStandardViewRotation.call_args_list, [mock.call(4), mock.call(1)])
            self.assertFalse(self.call(view.INSERT)["mutation"]["attempted"])
            insert.assert_called_once_with(str(self.source), "*右视", .1485, .125, 0.)

    def test_no_loaded_or_incomplete_recipe_can_write(self):
        for i in range(len(self.history)):
            self.docs.view_generation = self.replay(self.history[:i]+self.history[i+1:])
            with self.assertRaisesRegex(RuntimeError, "generated pair"):
                self.call()
        self.history[3][2]["radius_mm"] = 3
        self.assertIsNone(self.replay(self.history))

    def test_late_drift_and_ambiguous_write(self):
        for obj, field, value in ((self.right, "PositionLocked", True), (self.right, "Type", 6),
                                  (self.right, "GetAlignment", 1), (self.right, "GetBaseView", object()),
                                  (self.right, "GetDependentViewCount", lambda *_: 1),
                                  (self.right, "UseSheetScale", 1), (self.right, "GetAnnotationCount", 1),
                                  (self.right, "GetOutline", [0,.05,.25,.2]),
                                  (self.right, "ScaleDecimal", 1.), (self.f.doc, "IsOpenedReadOnly", True),
                                  (self.f.doc.GetCurrentSheet, "TitleBlock", object()),
                                  (self.f.app, "Visible", True), (self.f.app, "ActiveDoc", self.f.part)):
            token = self.ticket()
            with self.subTest(field=field), mock.patch.object(obj, field, value):
                self.assertFalse(self.call(view.MOVE, **token)["mutation"]["attempted"])
        self.put.assert_not_called()
        token = self.ticket()
        self.put.side_effect = RuntimeError("uncertain")
        result = self.call(view.MOVE, **token)
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.assertFalse(result["ok"])
        self.assertFalse(self.call(view.MOVE, **token)["mutation"]["attempted"])
        self.put.assert_called_once()

        with self.assertRaisesRegex(RuntimeError, "generated pair"):
            self.ticket()

    def test_expiry_during_last_file_read(self):
        from swcli.daemon import drawing_view_operations as ops
        for timer in ("lease", "ticket"):
            token = self.ticket()
            count = 0
            def delayed(path):
                nonlocal count
                count += 1
                if count == 10:
                    if timer == "lease":
                        self.docs._clock = lambda: float("inf")
                    else:
                        clock.return_value = float("inf")
                return generation.fingerprint(path)
            old_clock = self.docs._clock
            with mock.patch.object(ops, "fingerprint", delayed), mock.patch.object(ops.time, "monotonic", return_value=0) as clock:
                result = self.call(view.MOVE, **token)
            self.assertEqual(count, 10)
            self.assertFalse(result["mutation"]["attempted"])
            self.assertIn("expir", result["error"]["message"])
            self.put.assert_not_called()
            self.docs._clock = old_clock
            if timer == "lease":
                self.ctx["lease_id"] = self.docs.acquire_lease(
                    self.docs._entries[self.ctx["document_id"]], session_id="trial", ttl_seconds=60)["lease_id"]

    def test_three_views_refused_and_source_hash_drift(self):
        token = self.ticket()
        self.f.doc.GetViews[0].extend(self.f.views[:2])
        with self.assertRaisesRegex(RuntimeError, "independent right view"):
            self.call()
        self.assertFalse(self.call(view.MOVE, **token)["mutation"]["attempted"])
        self.f.doc.GetViews[0][2:] = []
        token = self.ticket()
        self.source.write_bytes(b"replaced")
        self.assertFalse(self.call(view.MOVE, **token)["mutation"]["attempted"])
        self.put.assert_not_called()

    def test_cli_sdk_mcp_and_bound_receipts(self):
        for op in (view.POSITION, view.MOVE):
            verb = op.rsplit(".",1)[1]
            extra = self.ticket() if op == view.MOVE else {}
            p = dict(self.params, **extra)
            flags = [v for k, value in extra.items() for v in ("--"+k.replace("_","-"), value)]
            args = cli.build_parser().parse_args(["drawing","view",verb,p["source_document_id"],"--document",
                self.ctx["document_id"],"--if-update-stamp","7","--lease",self.ctx["lease_id"],"--json",*flags])
            self.assertEqual(cli._typed_operation(args), (op,p,True,self.ctx["document_id"],7,self.ctx["lease_id"]))
            result = self.call(op, **extra)
            reply = dict(api_version="swcli/v1", request_id=verb, success=True, duration_ms=1, result=result)
            method = getattr(Client(session_id="trial").drawing.view, verb)
            with mock.patch("swcli.sdk.client.call_daemon", return_value=reply):
                self.assertTrue(method(**p, **self.ctx, request_id=verb).success)
            with mock.patch.object(mcp,"call_daemon",return_value=reply):
                self.assertTrue(mcp.DaemonBridge(session_id="trial").call(
                    "execute",dict(operation=op, parameters=p, request_id=verb, **self.ctx))["success"])
            for bad in (dict(source_document_id="d-000000"), dict(position_m=[.149,.125]), dict(session_id="other")):
                with mock.patch("swcli.sdk.client.call_daemon", return_value=dict(reply,result=dict(result,**bad))):
                    with self.assertRaises(ProtocolError):
                        method(**p, **self.ctx, request_id=verb)

    def test_invalid_parameters(self):
        for change in (dict(lease_id=None),dict(expected_update_stamp=True),dict(document_id="active")):
            with self.assertRaises(ValueError):
                validate_operation_request(view.POSITION,self.params,**dict(self.ctx,**change))
        with self.assertRaises(ValueError):
            validate_operation_request(view.MOVE, dict(self.params, **self.ticket(), delta_mm=2), **self.ctx)

    def test_only_the_unique_new_view_can_be_deselected(self):
        import io
        import json
        import os
        from swcli.hosts.native_trace import trace_native_request

        self.docs.view_generation = self.replay(self.history[:11])
        doc = self.f.doc
        doc.GetPathName = ""
        self.docs.refresh_key(self.docs._entries[self.ctx["document_id"]])
        doc.GetViews[0].pop()
        manager = doc.SelectionManager
        selected = []
        manager.GetSelectedObjectCount2 = lambda mark: len(selected)
        manager.GetSelectedObject6 = lambda index, mark: selected[index-1]
        manager.GetSelectedObjectType3 = lambda index, mark: 12
        def create(*args):
            doc.GetViews[0].append(self.right)
            selected.append(self.right)
            doc.GetSaveFlag = True
            return self.right

        def deselect(obj):
            self.assertIs(obj, manager)
            self.assertEqual(selected, [self.right])
            selected.pop()
            return 1

        self.f.part.GetModelViewNames = ("*右视", "private model name", "*前视")
        log = io.StringIO()
        with mock.patch.object(host, "_healthy"), mock.patch.object(doc, "CreateDrawViewFromModelView3",
                side_effect=create, create=True) as insert, mock.patch.object(host, "_deselect_first",
                side_effect=deselect) as release, mock.patch.dict(os.environ, SWCLI_TRACE_NATIVE_CALLS="1"), \
                mock.patch("swcli.hosts.native_trace.sys.stderr", log):
            selected.append(object())
            self.assertFalse(self.call(view.INSERT)["mutation"]["attempted"])
            insert.assert_not_called()
            release.assert_not_called()
            selected.clear()
            with trace_native_request("generated", view.INSERT):
                result = self.call(view.INSERT)
            self.assertTrue(result["ok"], result)
            insert.assert_called_once_with(str(self.source), "*右视", .1485, .125, 0.)
            release.assert_called_once()
            self.assertEqual(selected, [])
        rows = [json.loads(line) for line in log.getvalue().splitlines()]
        self.assertNotIn("private model name", log.getvalue())
        self.assertEqual([row["right_matches"] for row in rows if "right_matches" in row], [["*右视"]])
        self.assertEqual([row["rotation"] for row in rows if "rotation" in row],
                         [list(self.f.part.GetStandardViewRotation(i)) for i in (4, 1)])
        self.assertEqual([(row["call"], row["value"]) for row in rows if "value" in row],
                         [("GetSelectedObjectCount2", 0), ("GetSelectedObjectCount2", 1),
                          ("GetSelectedObjectType3", 12), ("IsSame", 1), ("DeSelect2", 1),
                          ("GetSelectedObjectCount2", 0)])

    def test_unknown_selection_never_cleared_and_failed_deselection_never_retried(self):
        doc, manager = self.f.doc, self.f.doc.SelectionManager
        doc.GetPathName = ""
        params = (self.f.app, doc, self.f.part, doc.GetCurrentSheet, {}, "", False)
        with mock.patch.object(host, "_deselect_first", return_value=1) as release:
            for count, kind, selected in ((True, 12, self.right), (2, 12, self.right), (1, 2, self.right),
                                          (1, 12, None), (1, 12, object()), (1, 12.0, self.right)):
                manager.GetSelectedObjectCount2 = lambda mark: count
                manager.GetSelectedObjectType3 = lambda index, mark: kind
                manager.GetSelectedObject6 = lambda index, mark: selected
                with self.assertRaises(RuntimeError):
                    host.finish_insert(params, self.right, lambda: None)
                release.assert_not_called()
            manager.GetSelectedObjectType3 = lambda index, mark: 12
            with self.assertRaisesRegex(RuntimeError, "selection after"):
                host.finish_insert(params, self.right, lambda: None)
            release.assert_called_once()

    def test_move_and_read_only_reopen_do_not_touch_selection(self):
        token = self.ticket()
        self.f.doc.SelectionManager.GetSelectedObjectCount2 = lambda mark: 1
        with mock.patch.object(host, "_deselect_first") as release:
            self.assertFalse(self.call(view.MOVE, **token)["mutation"]["attempted"])
            self.f.doc.IsOpenedReadOnly = True
            with self.assertRaisesRegex(ValueError, "empty selection"):
                self.call()
            release.assert_not_called()
            self.put.assert_not_called()

    def scale_once(self, handle):
        self.assertIs(handle, self.right)
        handle.ScaleDecimal = 1.
        handle.ScaleRatio = [1., 1.]
        handle.UseSheetScale = False
        handle.ModelToViewTransform.ArrayData[9:13] = [.1525, .125, 0., 1.]
        handle.GetOutline = [.1403, .1058, .1567, .1442]
        self.f.doc.GetSaveFlag = True

    def test_scale_consumes_shared_ticket_and_reopens_without_edit_rights(self):
        stale, token = self.ticket(), self.ticket()
        with mock.patch.object(host, "_put_scale", side_effect=self.scale_once) as setter:
            for invalid in (stale, dict(token, sheet="other"), dict(token, view="other")):
                self.assertFalse(self.call(view.SCALE, **invalid)["mutation"]["attempted"])
            result = self.call(view.SCALE, **token)
            self.assertTrue(result["ok"], result)
            self.assertFalse(result["use_sheet_scale"])
            self.assertEqual(result["scale_ratio"], [1., 1.])
            self.assertEqual(result["position_m"], [.1485, .125])
            for action in view.EDITS:
                self.assertFalse(self.call(action, **token)["mutation"]["attempted"])
            self.docs.view_generation = None
            self.f.doc.IsOpenedReadOnly, self.f.doc.GetSaveFlag = True, False
            read = self.call()
            self.assertNotIn("snapshot_id", read)
            for field in ("use_sheet_scale", "scale_ratio", "outline_m", "transform", "position_m"):
                self.assertEqual(read[field], result[field])
            self.assertFalse(self.call(view.SCALE, **token)["mutation"]["attempted"])
            setter.assert_called_once_with(self.right)
        self.put.assert_not_called()

    def test_scale_never_retries_ambiguous_native_failure(self):
        token = self.ticket()
        with mock.patch.object(host, "_put_scale", side_effect=RuntimeError("put failed")) as setter:
            result = self.call(view.SCALE, **token)
            self.assertFalse(result["ok"])
            self.assertNotIn("snapshot_id", result)
            self.assertEqual(result["mutation"], dict(attempted=True, may_have_changed=True, native_succeeded=False))
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(view.SCALE, dict(result, scale_ratio=[1, 1]))
            self.assertFalse(self.call(view.SCALE, **token)["mutation"]["attempted"])
            self.assertFalse(self.call(view.MOVE, **token)["mutation"]["attempted"])
            setter.assert_called_once()
        self.put.assert_not_called()

    def test_scale_rechecks_ticket_after_final_native_observation(self):
        token = self.ticket()
        observe = host.observe
        def delayed(*args, **kwargs):
            frame = observe(*args, **kwargs)
            if reader.call_count == 3:
                clock.return_value = float("inf")
            return frame
        with mock.patch("swcli.daemon.drawing_view_operations.time.monotonic", return_value=0) as clock, \
                mock.patch.object(host, "observe", side_effect=delayed) as reader, \
                mock.patch.object(host, "_put_scale") as setter:
            result = self.call(view.SCALE, **token)
            self.assertEqual(reader.call_count, 3)
            self.assertFalse(result["mutation"]["attempted"])
            self.assertIn("expir", result["error"]["message"])
            setter.assert_not_called()

    def test_scale_typed_routes_and_bound_receipts(self):
        token = self.ticket()
        p = dict(self.params, **token)
        flags = [v for k, value in token.items() for v in ("--"+k.replace("_","-"), value)]
        args = cli.build_parser().parse_args(["drawing", "view", "scale", p["source_document_id"],
            "--document", self.ctx["document_id"], "--if-update-stamp", "7", "--lease", self.ctx["lease_id"],
            "--json", *flags])
        self.assertEqual(cli._typed_operation(args),
                         (view.SCALE, p, True, self.ctx["document_id"], 7, self.ctx["lease_id"]))
        for change in (dict(lease_id=None), dict(expected_update_stamp=None), dict(document_id="active")):
            with self.assertRaises(ValueError):
                validate_operation_request(view.SCALE, p, **dict(self.ctx, **change))
        for invalid in (dict(p, scale_ratio=[1,1]), dict(p, scale=1), self.params, dict(p, snapshot_id="stale")):
            with self.assertRaises(ValueError):
                validate_operation_request(view.SCALE, invalid, **self.ctx)
        with mock.patch.object(host, "_put_scale", side_effect=self.scale_once):
            result = self.call(view.SCALE, **token)
        self.assertTrue(result["ok"], result)
        reply = dict(api_version="swcli/v1", request_id="scale", success=True, duration_ms=1, result=result)
        method = Client(session_id="trial").drawing.view.scale
        bridge = mcp.DaemonBridge(session_id="trial")
        request = dict(operation=view.SCALE, parameters=p, request_id="scale", **self.ctx)
        with mock.patch("swcli.sdk.client.call_daemon", return_value=reply):
            self.assertTrue(method(**p, **self.ctx, request_id="scale").success)
        with mock.patch.object(mcp, "call_daemon", return_value=reply):
            self.assertTrue(bridge.call("execute", request)["success"])
        for bad in (dict(view="other"), dict(sheet="other"), dict(snapshot_id="dv-"+"0"*64),
                    dict(scale_ratio=[2, 1]), dict(use_sheet_scale=True), dict(use_parent_scale=True),
                    dict(position_m=[.1495,.125]), dict(outline_m=[.1363, .0908, .1607, .1592]),
                    dict(transform=[0,0,1,0,1,0,-1,0,0,.1565,.125,0,2,0,0,0]), dict(read_only=True)):
            changed = dict(reply, result=dict(result, **bad))
            with self.subTest(bad=bad), mock.patch("swcli.sdk.client.call_daemon", return_value=changed):
                with self.assertRaises(ProtocolError):
                    method(**p, **self.ctx, request_id="scale")
            with mock.patch.object(mcp, "call_daemon", return_value=changed):
                refusal = bridge.call("execute", request)
                self.assertFalse(refusal["success"])
                self.assertTrue(refusal["outcome_unknown"])
