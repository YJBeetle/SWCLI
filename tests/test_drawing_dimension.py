"""Portable D9 product tests. All native objects are simulated, not G0 proof."""
from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
from types import SimpleNamespace as Obj
from unittest import TestCase, mock

from swcli import cli, drawing_dimension as d9, mcp
from swcli.daemon.operations import execute_operation
from swcli.daemon import drawing_dimension_operations as ops
from swcli.hosts import windows_drawing_dimension as host, windows_entity_references as refs
from swcli.hosts.windows_edge_observation import EdgeBinding
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client
from swcli.sdk.runtime import ProtocolError
import test_drawing_view_public as public


class D9ProductTests(TestCase):
    def setUp(self):
        baseline = public.PublicView()
        baseline.setUp()
        self.addCleanup(baseline.doCleanups)
        self.base, self.f, self.docs, self.ctx = baseline, baseline.f, baseline.docs, baseline.ctx
        f, self.view = self.f, baseline.right
        f.part.GetConfigurationCount = 1
        f.part.SelectionManager = Obj(GetSelectedObjectCount2=lambda _: 0)
        self.view.ModelToViewTransform.ArrayData = [1.,0.,0.,0.,1.,0.,0.,0.,1.,.10,.08,0.,2.,0.,0.,0.]
        self.view.ScaleRatio = [2., 1.]
        mock.patch("swcli.hosts.windows_dimensions._variant", side_effect=lambda kind, v: v).start()
        f.app.GetUserPreferenceToggle = mock.Mock(return_value=True)
        self.project = lambda p: [.1 + 2*p[0], .08, p[2]]
        f.app.GetMathUtility = Obj(_FlagAsMethod=lambda name: None, CreatePoint=lambda p:
                                  Obj(MultiplyTransform=lambda t: Obj(ArrayData=self.project(p))))
        f.doc.GetCurrentSheet.GetProperties2[2:4] = [1., 1.]
        source = self.docs.resolve(baseline.params["source_document_id"], session_id="trial")
        self.edge, self.body = object(), object()
        mock.patch.object(host, "_dispatch", side_effect=lambda v: v).start()
        self.visible = object()
        self.view.GetVisibleComponents = [Obj(GetModelDoc2=f.part)]
        self.view.GetVisibleEntities2 = lambda component, kind: [self.visible] if kind == 1 else []
        self.view.GetCorrespondingEntity = lambda edge: self.visible if edge is self.edge else None
        f.part.Extension.GetCorrespondingEntity2 = lambda edge: self.edge if edge is self.visible else None
        self.binding = EdgeBinding(self.edge, self.body, b"original-edge")
        entity, = source.entities.register_edges([self.binding], configuration="默认", update_stamp=5)
        self.source_entry = source
        self.p = dict(source_document_id=source.document_id, source_update_stamp=5, entity_id=entity,
                      configuration="默认", sheet="图纸1", view="right", x_mm=137., y_mm=91.)
        self.raw = dict(ok=True, observation=dict(unchanged=True, after=dict(configuration="默认", update_stamp=5,
                        modified=False, editing=False)), edges=[dict(kind="edge", curve_kind="line", parameter_data=dict(
                        coordinate_system="part-model", interpretation="native-edge-parameter-data",
                        curve_and_edge_same_direction=True, start_point_mm=[0.,0.,0.], end_point_mm=[40.,0.,0.]))])
        self.observer = mock.patch.object(host, "observe_part_edges_with_handles", return_value=(self.raw, [self.binding])).start()
        self.resolver = mock.patch.object(refs, "_resolve_native", return_value=(self.edge, 0)).start()
        self.addCleanup(mock.patch.stopall)
        self.forbidden = []
        for obj, field in ((f.doc, "AddHorizontalDimension2"), (self.view, "SelectEntity"),
                           (f.doc, "ClearSelection2"), (f.doc, "EditRebuild3"), (f.doc, "Save3"),
                           (f.app, "ActivateDoc3")):
            patch = mock.patch.object(obj, field, side_effect=AssertionError("D9 must not mutate " + field), create=True)
            self.forbidden.append(patch.start())

    def call(self, operation=d9.PREFLIGHT, **changes):
        result = execute_operation(self.f.app, operation, dict(self.p, **changes), documents=self.docs,
                                   session_id="trial", **self.ctx)
        validate_operation_result(operation, result)
        for function in self.forbidden:
            function.assert_not_called()
        return result

    def request(self, operation, **changes):
        return dict(operation=operation, parameters=dict(self.p, **changes), request_id="d9", session_id="trial", **self.ctx)

    def reply(self, operation, result):
        response = dict(api_version="swcli/v1", request_id="d9", success=result["ok"], duration_ms=1, result=result)
        if not result["ok"]:
            response["error"] = dict(code=result["error"]["type"], message=result["error"]["message"])
        return response

    def argv(self, operation):
        values = ["--session", "trial", "--request-id", "d9", "drawing", "dimension", operation.rsplit(".", 1)[1],
                  self.p["source_document_id"], "--document", self.ctx["document_id"], "--if-update-stamp", "7",
                  "--lease", self.ctx["lease_id"], "--json"]
        for key, value in self.p.items():
            if key != "source_document_id":
                values.extend(["--" + key.replace("_", "-"), str(value)])
        return values

    def test_empty_sheet_sketch_requires_exact_owner(self):
        doc = self.f.doc
        doc.SketchManager.ActiveSketch = doc.GetFirstView.GetSketch
        self.assertIsNotNone(doc.SketchManager.ActiveSketch)
        result = self.call()
        self.assertTrue(result["ok"], result)
        self.assertFalse(result["ready"])
        doc.GetCurrentSheet.GetTemplateSketch = doc.SketchManager.ActiveSketch
        self.assertFalse(self.call()["ok"])

    def test_live_preflight_collects_context_but_never_claims_association(self):
        result = self.call()
        self.assertTrue(result["ok"], result)
        self.assertFalse(result["ready"])
        self.assertFalse(result["native_verified"])
        self.assertFalse(result["association_verified"])
        self.assertNotIn("snapshot_id", result)
        obs = result["observation"]
        self.assertEqual(obs["target_parameter_points_m"], [[0.,0.,0.],[.04,0.,0.]])
        self.assertEqual(obs["insertion_point_sheet_m"], [.137,.091,0.])
        self.assertEqual(obs["sheet_scale_ratio"], [1,1])
        self.assertEqual(obs["view_scale_ratio"], [2,1])
        self.assertEqual(obs["raw_model_to_view_transform"][9:11], [.10,.08])
        self.assertNotEqual(obs["view_position_m"], [.10,.08])
        self.assertTrue(obs["visibility_verified"])
        self.assertEqual(self.observer.call_count, 2)

        self.assertTrue(obs["dimension_input_prompt_enabled"])
        self.assertEqual(obs["target_view_points_m"], [[.1,.08,0.],[.18,.08,0.]])
        self.f.app.GetUserPreferenceToggle.assert_called_with(10)

    def test_projection_shape_horizontal_and_repeatability(self):
        for bad in (None, [1, 2], [True, 0, 0], [float("nan"), 0, 0], [0, 0, 0]):
            with self.subTest(bad=bad):
                self.project = lambda p: bad
                self.assertNotIn("observation", self.call())
        self.project = lambda p: [p[0], p[0], 0]
        self.assertFalse(self.call()["ok"])
        self.project = mock.Mock(side_effect=[[0,0,0],[1,0,0],[0,0,0],[2,0,0]])
        self.assertFalse(self.call()["ok"])

    def test_prompt_must_be_boolean_and_stable_even_if_creation_disabled(self):
        toggle = self.f.app.GetUserPreferenceToggle
        toggle.return_value = False
        self.assertFalse(self.call()["observation"]["dimension_input_prompt_enabled"])
        for values in ([True, False], [1], [None]):
            toggle.side_effect = values
            self.assertFalse(self.call()["ok"])
        toggle.reset_mock()
        self.assertFalse(self.call(d9.CREATE)["ok"])
        toggle.assert_not_called()

    def test_visibility_rejects_ambiguous_missing_and_changed_edges(self):
        for items in ([], [None], [object()], [self.visible, self.visible]):
            with mock.patch.object(self.view, "GetVisibleEntities2", return_value=items):
                self.assertFalse(self.call()["ok"])
        with mock.patch.object(self.view, "GetVisibleEntities2", side_effect=[[self.visible], [object()]]):
            self.assertFalse(self.call()["ok"])
        with mock.patch.object(self.view, "GetVisibleComponents", [Obj(GetModelDoc2=object())]):
            self.assertFalse(self.call()["ok"])
        with mock.patch.object(self.f.part.Extension, "GetCorrespondingEntity2", return_value=object()):
            self.assertFalse(self.call()["ok"])

    def test_creation_gate_cannot_touch_com_or_registry(self):
        class Trap:
            def __getattr__(self, name):
                raise AssertionError("COM/registry touched: " + name)
        for docs in (None, Trap()):
            result = execute_operation(Trap(), d9.CREATE, self.p, documents=docs, session_id="trial", **self.ctx)
            validate_operation_result(d9.CREATE, result)
            self.assertFalse(result["ok"])
            self.assertEqual(result["error"]["type"], d9.GATE_ERROR)
            self.assertFalse(any(result["mutation"].values()))
        self.observer.assert_not_called()

    def test_create_is_repeated_refusal_not_a_retry_of_native_writes(self):
        for _ in range(3):
            self.assertEqual(self.call(d9.CREATE)["error"]["type"], d9.GATE_ERROR)
        self.observer.assert_not_called()

    def test_wrong_native_context_and_same_text_annotation_substitutes_are_refused(self):
        f, v = self.f, self.view
        cases = [
            (f.app, "Visible", True), (f.app, "RevisionNumber", "unknown"),
            (f.app, "GetDocumentCount", True), (f.app, "ActiveDoc", f.part),
            (f.doc, "IsOpenedReadOnly", 0), (f.doc, "IsOpenedViewOnly", True),
            (f.doc, "IsDetailingMode", True), (f.doc, "GetSaveFlag", True),
            (f.doc, "GetEditSheet", False), (f.doc, "ActiveDrawingView", v),
            (f.doc.Extension, "NeedsRebuild2", False),
            (f.doc.SelectionManager, "GetSelectedObjectCount2", lambda _: 1),
            (f.doc.SketchManager, "ActiveSketch", object()),
            (f.part, "IsOpenedReadOnly", False), (f.part, "GetConfigurationCount", 2),
            (f.part, "GetUpdateStamp", True), (f.part, "GetSaveFlag", True),
            (f.part.SelectionManager, "GetSelectedObjectCount2", lambda _: 1),
            (v, "ReferencedDocument", object()), (v, "ReferencedConfiguration", "wrong"),
            (v, "Type", 6), (v, "Type", True), (v, "GetBaseView", object()),
            (v, "PositionLocked", True), (v, "GetAlignment", True),
            (v, "GetDependentViewCount", lambda *_: 1), (v, "IsLightweight", True),
            (v, "IsModelLoaded", False), (v, "UseParentScale", True), (v, "UseSheetScale", 1),
            (v, "GetAnnotationCount", 1),  # same-text free dimension/note/overridden dimension
            (f.doc.GetFirstView, "GetAnnotationCount", 1),  # same-text sheet sketch dimension
            (v, "GetTableAnnotationCount", 1),  # hole table is not a model dimension
            (f.doc.GetFirstView.GetSketch, "GetSketchSegments", [object()]),
            (v, "ModelToViewTransform", Obj(ArrayData=[0.]*16)),
            (v, "ModelToViewTransform", Obj(ArrayData=[True]*16)),
        ]
        for obj, field, value in cases:
            with self.subTest(field=field, value=value), mock.patch.object(obj, field, value):
                result = self.call()
                self.assertFalse(result["ok"], result)
                self.assertNotIn("observation", result)

    def test_wrong_names_cross_document_entities_and_stale_source_stamp(self):
        for change in (dict(sheet="wrong"), dict(view="wrong"), dict(configuration="wrong"),
                       dict(entity_id="e-000000"), dict(source_update_stamp=6)):
            with self.subTest(change=change):
                self.assertFalse(self.call(**change)["ok"])

    def test_source_registry_retired_handle_never_revives(self):
        self.source_entry.entities.retire_scope()
        self.assertFalse(self.call()["ok"])

    def test_old_reference_status_unknown_deleted_suppressed_and_null_are_refused(self):
        for value, status in ((None,0), (self.edge,True), (self.edge,1), (self.edge,2), (self.edge,4),
                              (self.edge,2147483647), (self.edge,0.0), (object(),0)):
            self.resolver.return_value = value, status
            with self.subTest(status=status):
                self.assertFalse(self.call()["ok"])

    def test_replaced_equal_geometry_missing_and_duplicate_target_are_refused(self):
        for bindings in ([], [EdgeBinding(object(),self.body,b"new")], [self.binding,self.binding],
                         [EdgeBinding(self.edge,object(),b"original-edge")]):
            self.observer.return_value = self.raw, bindings
            self.assertFalse(self.call()["ok"])

    def test_target_geometry_does_not_follow_wrong_kind_orientation_or_units(self):
        for field, value in (("curve_and_edge_same_direction",False), ("start_point_mm",[True,0,0]),
                             ("end_point_mm",[float("nan"),0,0]), ("end_point_mm",[0,0,0]),
                             ("end_point_mm",[40,1,0]), ("end_point_mm",[40,0,1]),
                             ("coordinate_system","sheet"), ("interpretation","guessed")):
            raw = deepcopy(self.raw)
            raw["edges"][0]["parameter_data"][field] = value
            self.observer.return_value = raw, [self.binding]
            with self.subTest(field=field):
                self.assertFalse(self.call()["ok"])
        raw = deepcopy(self.raw)
        raw["edges"][0]["curve_kind"] = "circle"
        self.observer.return_value = raw, [self.binding]
        self.assertFalse(self.call()["ok"])

    def test_partial_or_changed_observation_never_publishes_ready_context(self):
        for raw in (dict(ok=False,error=dict(type="Partial",message="incomplete")),
                    dict(self.raw, observation=dict(self.raw["observation"], unchanged=False))):
            self.observer.return_value = raw, []
            self.assertFalse(self.call()["ok"])

    def test_foreign_source_lease_rejected(self):
        self.docs.acquire_lease(self.source_entry, session_id="other", ttl_seconds=60)
        self.assertFalse(self.call()["ok"])

    def test_expiry_during_final_observation(self):
        original = host.context
        def delayed(*args):
            result = original(*args)
            if reader.call_count == 3:
                self.docs._clock = lambda: float("inf")
            return result
        with mock.patch.object(host, "context", side_effect=delayed) as reader:
            result = self.call()
        self.assertFalse(result["ok"])
        self.assertNotIn("observation",result)

    def test_native_identity_can_change_without_stamp_change(self):
        original = host.context
        def replaced(*args):
            frame, sheet, view = original(*args)
            return frame, sheet, object() if reader.call_count == 2 else view
        with mock.patch.object(host,"context",side_effect=replaced) as reader:
            self.assertFalse(self.call()["ok"])

    def test_file_drift_after_target_read(self):
        original = host.target
        def changed(*args):
            points = original(*args)
            self.base.source.write_bytes(b"different saved source")
            return points
        with mock.patch.object(host,"target",side_effect=changed):
            self.assertFalse(self.call()["ok"])

    def test_preflight_text_never_implies_permission_to_create(self):
        result = self.call()
        self.assertTrue(result["ok"], result)
        for enabled, label in ((True, "on"), (False, "off")):
            result["observation"]["dimension_input_prompt_enabled"] = enabled
            output = io.StringIO()
            with redirect_stdout(output):
                cli._print_action_result(result, False)
            self.assertIn("Dimension input prompt: " + label, output.getvalue())
            self.assertIn("Projected edge endpoints (m)", output.getvalue())
            self.assertIn("does not create", output.getvalue())
            self.assertIn("association is unverified", output.getvalue())
            wire = io.StringIO()
            with redirect_stdout(wire):
                cli._print_action_result(result, True)
            self.assertEqual(json.loads(wire.getvalue()), result)

    def test_result_contract_rejects_forged_success_and_unsafe_claims(self):
        preflight, refused = self.call(), self.call(d9.CREATE)
        self.assertTrue(preflight["ok"],preflight)
        for op, result in ((d9.PREFLIGHT,preflight), (d9.CREATE,refused)):
            for change in (dict(ready=True), dict(native_verified=True), dict(association_verified=True),
                           dict(blockers=[]), dict(snapshot_id="dd-"+"0"*64),
                           dict(mutation=dict(attempted=True,may_have_changed=True,native_succeeded=True))):
                with self.subTest(change=change), self.assertRaises(OperationResultInvalid):
                    validate_operation_result(op,dict(result,**change))
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(d9.CREATE,dict(refused,ok=True))

    def test_parameters_reject_client_native_authority_and_invalid_values(self):
        cases = [dict(snapshot_id="dv-"+"0"*64),dict(native_verified=True),dict(calibration="synthetic_only"),
                 dict(association_verified=True),dict(entity_id="D1@Sketch1"),dict(view=" "),dict(sheet="a\0b"),
                 dict(source_document_id=self.ctx["document_id"]),dict(source_update_stamp=True),
                 dict(source_update_stamp=-1),dict(x_mm=float("nan")),dict(y_mm=float("inf")),
                 dict(x_mm=True),dict(x_mm=0),dict(x_mm=297),dict(y_mm=210)]
        for op in d9.OPERATIONS:
            for change in cases:
                with self.subTest(op=op,change=change), self.assertRaises(ValueError):
                    validate_operation_request(op,dict(self.p,**change),**self.ctx)
            for change in (dict(document_id="active"),dict(expected_update_stamp=True),dict(lease_id=None)):
                with self.assertRaises(ValueError):
                    validate_operation_request(op,self.p,**dict(self.ctx,**change))

    def test_cli_sdk_mcp_route_through_actual_product_dispatch(self):
        def transport(operation, parameters, **kwargs):
            result = execute_operation(self.f.app,operation,parameters,documents=self.docs,session_id="trial",**self.ctx)
            return self.reply(operation,result)
        for operation in d9.OPERATIONS:
            with mock.patch.object(cli,"call_daemon",side_effect=transport), redirect_stdout(io.StringIO()) as output:
                self.assertEqual(cli.main(self.argv(operation)), 0 if operation == d9.PREFLIGHT else 1)
            self.assertEqual(json.loads(output.getvalue())["action"],operation)
            with mock.patch("swcli.sdk.client.call_daemon",side_effect=transport):
                result = getattr(Client(session_id="trial").drawing.dimension,operation.rsplit(".",1)[1])(
                    **self.p,**self.ctx,request_id="d9")
            self.assertEqual(result.success, operation == d9.PREFLIGHT)
            with mock.patch.object(mcp,"call_daemon",side_effect=transport):
                response = mcp.DaemonBridge(session_id="trial").call("execute",self.request(operation))
            self.assertEqual(response["success"],operation == d9.PREFLIGHT,response)
            d9.validate_reply(operation,response,self.request(operation))

    def test_three_frontends_fail_closed_on_forged_and_cross_request_receipts(self):
        response = self.reply(d9.PREFLIGHT,self.call())
        corruptions = [dict(ready=True),dict(native_verified=True),dict(session_id="other"),
                      dict(observation=dict(response["result"]["observation"],view="wrong")),
                      dict(observation=dict(response["result"]["observation"],insertion_point_sheet_m=[137,91,0]))]
        for change in corruptions:
            bad = dict(response,result=dict(response["result"],**change))
            with mock.patch("swcli.sdk.client.call_daemon",return_value=bad), self.assertRaises(ProtocolError):
                Client(session_id="trial").drawing.dimension.preflight(**self.p,**self.ctx,request_id="d9")
            with mock.patch.object(mcp,"call_daemon",return_value=bad):
                reply = mcp.DaemonBridge(session_id="trial").call("execute",self.request(d9.PREFLIGHT))
                self.assertFalse(reply["success"])
                self.assertTrue(reply["outcome_unknown"])
            with mock.patch.object(cli,"call_daemon",return_value=bad), redirect_stdout(io.StringIO()) as output:
                self.assertEqual(cli.main(self.argv(d9.PREFLIGHT)),1)
            self.assertEqual(json.loads(output.getvalue())["error"]["type"],"ProtocolError")

    def test_operation_catalog_does_not_activate_and_advertises_boundary(self):
        for op in d9.OPERATIONS:
            spec = OPERATION_CATALOG[op]
            self.assertFalse(spec.temporary_activation)
            self.assertIn("candidate" if op == d9.PREFLIGHT else "exclusive hidden", spec.parameters["description"])
        self.assertFalse(OPERATION_CATALOG[d9.CREATE].selected_document)

    def prepare_write(self, value=.01):
        self.view.Position = [.1485, .130]
        self.view.ModelToViewTransform.ArrayData[9:12] = [.1485, .130, -.003]
        self.f.doc.GetCurrentSheet.GetProperties2[2:4] = [2., 1.]
        self.f.doc.IsOpenedReadOnly = False
        self.f.app.GetProcessID = 1234
        self.project = lambda p: [.1485 + 2*p[0], .124, .003]
        self.raw["edges"][0]["parameter_data"].update(start_point_mm=[-5., -3., 3.], end_point_mm=[5., -3., 3.])
        self.prompt = True
        self.f.app.GetUserPreferenceToggle = lambda key: self.prompt
        self.f.app.SetUserPreferenceToggle = lambda key, value: setattr(self, "prompt", value)
        self.inventory = mock.patch("swcli.host_processes.solidworks_process_ids", return_value=[1234]).start()
        self.selected = 0
        self.view.SelectEntity = lambda edge, append: setattr(self, "selected", 1) or True
        self.f.doc.ClearSelection2 = lambda flag: setattr(self, "selected", 0)
        sm = self.f.doc.SelectionManager
        sm.GetSelectedObjectCount2 = lambda mark: self.selected
        sm.GetSelectedObjectType3 = lambda i, mark: 1
        sm.GetSelectedObjectsDrawingView2 = lambda i, mark: self.view
        sm.GetSelectedObject6 = lambda i, mark: self.visible

        def create(x, y, z):
            self.assertFalse(self.prompt)
            self.f.doc.GetSaveFlag = True
            return Obj(GetDimension2=lambda i: Obj(SystemValue=value), GetOverride=False,
                       GetAnnotation=Obj(GetPosition=[x-.003, y, z], GetAttachedEntities3=[self.visible]))
        self.create = self.f.doc.AddHorizontalDimension2 = mock.Mock(side_effect=create)

    def write(self):
        with ops.dimension_host(self.f.app, isolated=True):
            return self.call(d9.CREATE)

    def test_live_create_and_restore(self):
        self.prepare_write()
        result = self.write()
        self.assertTrue(result["ok"], result)
        self.assertTrue(self.prompt)
        self.create.assert_called_once_with(.137, .091, 0.)
        d9.validate_reply(d9.CREATE, self.reply(d9.CREATE, result), self.request(d9.CREATE))
        self.assertFalse(self.write()["ok"])
        self.create.assert_called_once()

    def test_exclusive_and_fixture_guards(self):
        self.prepare_write()
        self.inventory.return_value = [1234, 2345]
        self.assertFalse(self.write()["ok"])
        self.inventory.return_value = [1234]
        self.p["y_mm"] = 124
        self.assertFalse(self.write()["ok"])
        self.create.assert_not_called()
        self.assertTrue(self.prompt)

    def test_failed_write_and_failed_restore_preserve_first_error(self):
        self.prepare_write()
        self.f.app.SetUserPreferenceToggle = lambda key, value: setattr(self, "prompt", False)
        self.create.side_effect = RuntimeError("native write uncertain")
        result = self.write()
        self.assertEqual(result["error"]["message"], "native write uncertain")
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.assertIn("restore-prompt", result["cleanup_errors"][0])
        self.assertEqual(self.selected, 0)

    def test_one_created_dimension_reply_across_all_transports(self):
        self.prepare_write(value=.017)
        self.view.Position = [.161, .115]
        self.view.ModelToViewTransform.ArrayData[9:13] = [.161, .115, 0., 1.5]
        self.view.ScaleRatio = [3., 2.]
        self.p.update(x_mm=160., y_mm=98.)
        self.raw["edges"][0]["parameter_data"].update(start_point_mm=[-8., -4., 3.], end_point_mm=[9., -4., 3.])
        self.project = lambda p: [.161 + 1.5*p[0], .109, .003]
        result = self.write()
        self.assertTrue(result["ok"], result)
        self.create.assert_called_once_with(.16, .098, 0.)
        self.assertEqual(result["annotation_origin_m"], [.157, .098, 0.])
        self.assertTrue(result["dimension_input_prompt_after"])
        response = self.reply(d9.CREATE, result)
        with mock.patch.object(cli, "call_daemon", return_value=deepcopy(response)), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.main(self.argv(d9.CREATE)), 0)
        self.assertTrue(json.loads(output.getvalue())["attached"])
        with mock.patch("swcli.sdk.client.call_daemon", return_value=deepcopy(response)):
            sdk = Client(session_id="trial").drawing.dimension.create(**self.p, **self.ctx, request_id="d9")
            self.assertEqual(sdk.result["value_m"], .017)
        with mock.patch.object(mcp, "call_daemon", return_value=deepcopy(response)):
            reply = mcp.DaemonBridge(session_id="trial").call("execute", self.request(d9.CREATE))
            self.assertTrue(reply["success"], reply)
        for change in (dict(attached=False), dict(value_m=10), dict(prompt_restored=False),
                       dict(dimension_input_prompt_after=False), dict(annotation_origin_m=[.33, .08, 0.]),
                       dict(override=True), dict(cleanup_errors=["selection"]),
                       dict(document=dict(result["document"], modified=False))):
            with self.subTest(change=change), self.assertRaises(OperationResultInvalid):
                validate_operation_result(d9.CREATE, dict(result, **change))
        self.create.assert_called_once()

    def test_lease_expires_during_owned_selection(self):
        self.prepare_write()
        select = self.view.SelectEntity

        def expire(*args):
            select(*args)
            self.docs.require_lease = mock.Mock(side_effect=RuntimeError("expired during selection"))
            return True

        self.view.SelectEntity = expire
        result = self.write()
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["message"], "expired during selection")
        self.assertEqual(self.selected, 0)
        self.assertTrue(self.prompt)
        self.create.assert_not_called()

    def test_view_moved_during_selection(self):
        self.prepare_write()
        select = self.view.SelectEntity

        def move(*args):
            self.view.Position = [.15, .13]
            return select(*args)

        self.view.SelectEntity = move
        result = self.write()
        self.assertIn("view changed", result["error"]["message"])
        self.assertFalse(any(result["mutation"].values()))
        self.create.assert_not_called()
        self.assertTrue(self.prompt)
        self.assertEqual(self.selected, 0)

    def test_target_occluded_during_selection(self):
        self.prepare_write()
        self.view.GetVisibleEntities2 = lambda c, k: [object()] if self.selected else [self.visible]
        result = self.write()
        self.assertIn("no unique visible", result["error"]["message"])
        self.assertFalse(result["mutation"]["attempted"])
        self.create.assert_not_called()
        self.assertTrue(self.prompt)

    def test_bad_scale_or_off_sheet_refused_before_selection(self):
        self.prepare_write()
        for origin, scale in ((.1485, 1.), (.29, 2.)):
            self.project = lambda p: [origin + scale*p[0], .124, .003]
            self.assertFalse(self.write()["ok"])
        self.create.assert_not_called()

    def test_wrong_native_value_after_write_is_not_retried(self):
        self.prepare_write(value=.02)
        result = self.write()
        self.assertFalse(result["ok"])
        self.assertTrue(all(result["mutation"].values()))
        self.assertNotIn("value_m", result)
        self.create.assert_called_once()
        self.assertTrue(self.prompt)
