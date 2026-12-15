"""B10 product tests: real dispatcher/registries and controlled native doubles.

These tests are synthetic. They do not establish native COM calibration.
"""
from contextlib import ExitStack, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from types import SimpleNamespace as Obj
import unittest
from unittest import mock

from swcli import boolean_subtract as b10, cli, mcp
from swcli.daemon.documents import DocumentRegistry
from swcli.daemon.operations import execute_operation
from swcli.hosts import windows_boolean_subtract as native
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import validate_operation_result, OperationResultInvalid
from swcli.sdk import Client
from swcli.sdk.runtime import ProtocolError
import test_edge_operations


class SubtractOutput(unittest.TestCase):
    def test_failed_write_warning_tracks_mutation_boundary(self):
        for changed in (True, False):
            output = StringIO()
            with redirect_stdout(output):
                cli._print_action_result(dict(action=b10.CREATE, ok=False,
                    error=dict(type="Failure", message="test"), mutation=dict(may_have_changed=changed)), False)
            self.assertEqual("may have modified" in output.getvalue(), changed)


class SubtractFixture(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.doc = test_edge_operations.EdgeOperationTests.document("B10")
        self.doc.GetPathName = r"C:\work\model.SLDPRT"
        self.doc.IsOpenedReadOnly = self.doc.IsOpenedViewOnly = False
        self.doc.GetConfigurationCount = 1
        self.doc.GetConfigurationNames = ("Default",)
        self.doc.SelectionManager = Obj(GetSelectedObjectCount2=lambda mark: 0)
        self.app = Obj(ActiveDoc=self.doc, GetDocuments=lambda: (self.doc,), IsSame=lambda a, b: int(a is b),
                       ActivateDoc3=mock.Mock())
        self.objects = {}
        self.bodies = [self.body("main", b10.box_faces(b10.MAIN_BOUNDS), b10.box_edges(b10.MAIN_BOUNDS),
                                 (20, 15, 5), 12000, 3800),
                       self.body("tool", b10.box_faces(b10.TOOL_BOUNDS), b10.box_edges(b10.TOOL_BOUNDS),
                                 (16, 11, 5), 672, 488)]
        self.original = tuple(self.bodies)
        self.result_body = self.body("result", b10.RESULT_FACES, b10.RESULT_EDGES, (121/6, 91/6, 5), 11520, 3984)
        self.doc.GetBodies2 = mock.Mock(side_effect=lambda kind, visible: self.bodies if kind == 0 else ())
        self.doc.Extension = Obj(GetPersistReference3=lambda obj: obj.ref)
        self.features = [Obj(GetID=i+1, GetTypeName2="Boss", Name=label, GetFaces=body.GetFaces)
                         for i, (label, body) in enumerate(zip(("Main", "Tool"), self.bodies))]
        self.combine = Obj(GetID=3, GetTypeName2="CombineBodies", Name="Combine1")
        self.definition = Obj(OperationType=1, MainBody=self.bodies[0], BodiesToCombine=(self.bodies[1],),
                              AccessSelections=mock.Mock(return_value=True), ReleaseSelectionAccess=mock.Mock(spec=lambda: None))
        self.combine.GetDefinition = self.definition
        self.insert = mock.Mock(side_effect=self.do_insert)
        self.doc.FeatureManager = Obj(InsertCombineFeature=self.insert)
        self.doc.EditRebuild3 = mock.Mock(spec=lambda: None, return_value=True)
        self.install_template()
        self.patch(native, "_running_command", return_value=dict(ui_active=False))
        self.patch(native, "_read_exact_extrusion", side_effect=self.extrusion)
        self.controls = {k: False for k in ("has_design_table", "equation_count", "read_only", "view_only", "suppressed", "frozen", "rolled_back")}
        self.patch(native, "_controls", side_effect=lambda *args: dict(self.controls))
        self.patch(native, "_geometry", side_effect=lambda face: face.geometry)
        self.patch(native, "_edge_points", side_effect=lambda edge: edge.points)
        self.patch(native, "_diagnose_features", return_value=dict(healthy=True, truncated=False, issue_count=0))
        self.array = self.patch(native, "_tool_array", side_effect=lambda tool: Obj(varianttype=0x2009, value=(tool,)))
        self.dispatch = self.patch(native, "_dispatch", side_effect=lambda obj, iid: obj)
        for i, item in enumerate([*self.features, self.combine]):
            item.ref = f"feature-{i}".encode()
            item.IsRolledBack = False
            self.objects[item.ref] = item
        self.definition.AccessSelections.side_effect = self.access
        self.definition.ReleaseSelectionAccess.side_effect = self.release
        from swcli.hosts import windows_entity_references as refs, windows_fillets
        self.resolve = self.patch(refs, "_resolve_native", side_effect=lambda extension, ref: (self.objects[ref], 0))
        self.patch(windows_fillets, "_null_dispatch", return_value=None)
        self.docs = DocumentRegistry(self.app)
        self.entry = self.docs.register(self.doc)
        self.docs.set_current(self.entry, session_id="b10")
        self.ids = [self.docs.register_feature(self.entry, f) for f in self.features]
        lease = self.docs.acquire_lease(self.entry, session_id="b10", ttl_seconds=60)
        self.context = dict(session_id="b10", document_id=self.entry.document_id,
                            expected_update_stamp=12, lease_id=lease["lease_id"])
        self.roles = dict(main_feature_id=self.ids[0], tool_feature_id=self.ids[1])

    def install_template(self):
        self.doc.Extension.HasDesignTable = False
        self.doc.GetEquationMgr = Obj(GetCount=0)

        def node(i, kind):
            return Obj(GetID=i, GetTypeName2=kind, GetFirstSubFeature=None,
                       GetNextSubFeature=None, GetNextFeature=None)

        self.template = [node(100+i, kind) for i, kind in enumerate(native._TEMPLATE)]
        self.roots = [self.template[i] for i in (*range(6), 9, 10, *range(16, 26))]
        for parent, children in ((5, (6, 7, 8)), (10, (11, 12, 13, 14, 15)), (25, (26,))):
            self.template[parent].GetFirstSubFeature = self.template[children[0]]
            for left, right in zip(children, children[1:]):
                self.template[left].GetNextSubFeature = self.template[right]
        self.profiles = [node(10+i, "ProfileFeature") for i in range(2)]
        self.geometry = []
        for i, (boss, sketch, dims) in enumerate(zip(
                self.features, self.profiles, ((40,30,20,15), (8,6,16,11)))):
            w, h, x, y = dims
            boss.GetTypeName2 = ("Extrusion", "Boss")[i]
            boss.GetFirstSubFeature = sketch
            sketch.GetOwnerFeature = boss
            self.roots.extend((sketch, boss))
            self.geometry.append(dict(native_profile_id=sketch.GetID, segment_count=4,
                geometry=dict(kind="rectangle", width_mm=w, height_mm=h,
                              center_mm=dict(x=x,y=y,z=0), construction_segment_count=0),
                model_to_sketch_transform=[1,0,0,0,1,0,0,0,1,0,0,0,1,0,0,0]))
        for left, right in zip(self.roots, self.roots[1:]):
            left.GetNextFeature = right
        self.roots[-1].GetNextFeature = None
        self.doc.FirstFeature = self.roots[0]
        self.patch(native, "_profile", side_effect=lambda app, doc, boss:
                   self.geometry[0 if boss is self.features[0] else 1])

    def patch(self, obj, name, **kwargs):
        return self.stack.enter_context(mock.patch.object(obj, name, **kwargs))

    def extrusion(self, app, document, feature):
        main = feature is self.features[0]
        return dict(feature=dict(kind="boss-extrude"), definition=dict(merge=main, both_directions=not main,
                    reverse_direction=False, thin=False, from_type=0, end_condition=0,
                    forward_draft=False, reverse_draft=False, depth_mm=10 if main else 12)), Obj(
                        GetDepth=lambda _: .002, GetEndCondition=lambda _: 0)

    def access(self, doc, component):
        self.doc.GetUpdateStamp += 1
        self.bodies[:] = self.original
        return mock.DEFAULT

    def release(self):
        self.doc.GetUpdateStamp += 1
        self.bodies[:] = [self.result_body]

    def body(self, label, faces, edges, center, volume, area):
        body = Obj(Visible=True, ref=label.encode(), GetMassProperties=lambda density:
                   tuple(x/1000 for x in center) + (volume/1e9, area/1e6) + (0,)*7)
        self.objects[body.ref] = body
        body.GetFaces = []
        for axis, sign, position, face_area in faces:
            normal, point = [0., 0., 0.], [0., 0., 0.]
            normal[axis], point[axis] = sign, position
            geometry = dict(surface_kind="plane", area_mm2=face_area,
                            surface_geometry=dict(plane=dict(outward_normal=normal, point_mm=point)))
            body.GetFaces.append(Obj(GetBody=body, geometry=geometry,
                                 GetLoopCount=2 if label == "result" and axis == 2 else 1))
        body.GetEdges = [Obj(GetBody=body, points=edge) for edge in edges]
        body.GetFaceCount = lambda: len(body.GetFaces)
        body.GetEdgeCount = lambda: len(body.GetEdges)
        return body

    def do_insert(self, kind, main, tools):
        self.assertEqual(kind, 15902)
        self.assertIs(main, self.original[0])
        tools = tools.value
        self.assertEqual(len(tools), 1)
        self.assertIs(tools[0], self.original[1])
        self.bodies[:] = [self.result_body]
        self.features[-1].GetNextFeature = self.combine
        self.combine.GetNextFeature = self.combine.GetFirstSubFeature = None
        self.features.append(self.combine)
        self.doc.GetUpdateStamp = self.context["expected_update_stamp"] + 5
        self.doc.GetSaveFlag = True
        return self.combine

    def call(self, token=None, roles=None, **context):
        result = execute_operation(self.app, b10.CREATE if token else b10.PREPARE,
            dict(roles or self.roles, **({"ticket_id": token} if token else {})), documents=self.docs,
            **dict(self.context, **context))
        validate_operation_result(b10.CREATE if token else b10.PREPARE, result)
        return result

    def prepare(self):
        result = self.call()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["native_write_enabled"], self.entry.subtract_ticket.source is not None)
        return result["ticket_id"]

    def allow_synthetic_only(self):
        self.patch(native, "require_native_calibration", return_value=None)


class TemplateTests(SubtractFixture):
    def reject(self):
        result = self.call()
        self.assertFalse(result["ok"])
        self.assertNotIn("ticket_id", result)
        self.assertIsNone(self.entry.subtract_ticket)
        self.insert.assert_not_called()

    def test_exact_template_and_two_absorbed_pairs(self):
        self.prepare()
        self.features[1].GetTypeName2 = "Extrusion"
        self.prepare()

    def test_tool_ice_requires_native_boss(self):
        self.features[1].GetTypeName2 = "ICE"
        self.features[1].GetTypeName = "Boss"
        self.prepare()
        for wrong in ("Cut", "ICE", "BaseBody", "CombineBodies", None):
            self.features[1].GetTypeName = wrong
            self.reject()

    def test_ice_in_template_cannot_alias_metadata(self):
        self.template[1].GetTypeName2 = "ICE"
        self.template[1].GetTypeName = "HistoryFolder"
        self.reject()

    def test_reordered_metadata(self):
        self.template[6].GetTypeName2, self.template[7].GetTypeName2 = (
            self.template[7].GetTypeName2, self.template[6].GetTypeName2)
        self.reject()

    def test_template_unexpected_child(self):
        self.template[26].GetFirstSubFeature = Obj(GetID=300,GetTypeName2="Boss",
                                                   GetNextSubFeature=None,GetFirstSubFeature=None)
        self.reject()

    def test_design_table(self):
        self.doc.Extension.HasDesignTable = True
        self.reject()

    def test_equation(self):
        for count in (True, False, 1, -1):
            self.doc.GetEquationMgr.GetCount = count
            self.reject()

    def test_wrong_table_identity(self):
        table = self.template[-1]
        self.app.IsSame = lambda a,b: int(a is b and a is not table)
        self.reject()

    def test_root_view_omits_absorbed_profile(self):
        self.features[0].GetNextFeature = self.features[1]
        self.reject()

    def test_swapped_owners(self):
        self.profiles[0].GetOwnerFeature = self.features[1]
        self.reject()

    def test_wrong_profile(self):
        self.geometry[1]["native_profile_id"] = self.profiles[0].GetID
        self.reject()

    def test_other_frame(self):
        self.geometry[1]["model_to_sketch_transform"][9] = 0.02
        self.reject()

    def test_shifted_center(self):
        self.geometry[1]["geometry"]["center_mm"]["y"] = 7
        self.reject()

    def test_extra_construction(self):
        self.geometry[0]["geometry"]["construction_segment_count"] = 1
        self.reject()

    def test_previously_issued_ticket_invalidated_on_bad_template(self):
        self.prepare()
        self.template[0].GetTypeName2 = "Cut"
        self.reject()


class SubtractTests(SubtractFixture):
    def test_production_gate_is_closed_and_never_calls_insert(self):
        token = self.prepare()
        result = self.call(token)
        self.assertEqual(result["error"]["type"], "SubtractNativeCalibrationRequired")
        self.assertEqual(result["mutation"], b10.mutation())
        self.assertEqual(self.doc.GetUpdateStamp(), 12)
        self.assertTrue(self.entry.subtract_ticket.consumed)
        self.insert.assert_not_called()
        self.doc.EditRebuild3.assert_not_called()
        self.app.ActivateDoc3.assert_not_called()

    def test_synthetic_one_shot_real_native_candidate_and_result_schema(self):
        self.allow_synthetic_only()
        token = self.prepare()
        retired = self.patch(self.entry.entities, "retire_scope")
        result = self.call(token)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["volume_accounting"]["main_removed_mm3"], 480)
        self.assertEqual(result["volume_accounting"]["all_solids_drop_mm3"], 1152)
        self.assertFalse(result["native_verified"] or result["full_acceptance_eligible"])
        retired.assert_called_once()
        self.assertFalse(self.call(token, expected_update_stamp=13)["mutation"]["attempted"])
        self.insert.assert_called_once()
        self.definition.ReleaseSelectionAccess.assert_called_once()

    def test_enumeration_reorder_is_not_role_swap(self):
        token = self.prepare()
        self.bodies.reverse()
        for body in self.bodies:
            body.GetFaces.reverse()
            body.GetEdges.reverse()
        native.revalidate(self.app, self.doc, self.entry.subtract_ticket.operands)
        self.allow_synthetic_only()
        self.assertTrue(self.call(token)["ok"])

    def test_reversed_roles_and_same_role_are_rejected(self):
        self.assertFalse(self.call(roles=dict(main_feature_id=self.ids[1], tool_feature_id=self.ids[0]))["ok"])
        with self.assertRaises(ValueError):
            self.call(roles=dict(main_feature_id=self.ids[0], tool_feature_id=self.ids[0]))
        token = self.prepare()
        self.assertFalse(self.call(token, roles=dict(main_feature_id=self.ids[1], tool_feature_id=self.ids[0]))["mutation"]["attempted"])
        self.insert.assert_not_called()

    def test_extra_sheet_hidden_incomplete_and_duplicate_body_fail(self):
        for bodies in ([*self.original, self.result_body], [self.original[0], self.original[0]]):
            self.bodies[:] = bodies
            self.assertFalse(self.call()["ok"])
        self.bodies[:] = self.original
        self.original[1].Visible = False
        self.assertFalse(self.call()["ok"])
        self.original[1].Visible = True
        self.doc.GetBodies2.side_effect = lambda kind, visible: self.bodies if kind == 0 else (object(),)
        self.assertFalse(self.call()["ok"])
        self.insert.assert_not_called()

    def test_native_status_unknown_and_identity_bool_fail(self):
        for status in (None, True, 0., 1, 2, 2147483647):
            self.resolve.side_effect = lambda ext, ref: (self.objects[ref], status)
            self.assertFalse(self.call()["ok"])
        self.app.IsSame = lambda a, b: a is b
        self.assertFalse(self.call()["ok"])
        self.insert.assert_not_called()

    def test_cross_body_source_membership_rejected(self):
        self.features[0].GetFaces = [*self.original[0].GetFaces[:5], self.original[1].GetFaces[0]]
        self.assertFalse(self.call()["ok"])
        self.insert.assert_not_called()

    def test_geometry_shape_not_volume_alone(self):
        face = self.original[1].GetFaces[0]
        face.geometry["surface_geometry"]["plane"]["point_mm"][0] += 1
        self.assertFalse(self.call()["ok"])
        self.insert.assert_not_called()

    def test_face_tolerance_does_not_inherit_shell_looser_coordinates(self):
        face = self.original[1].GetFaces[0]
        face.geometry["surface_geometry"]["plane"]["point_mm"][0] += 5e-6
        self.assertFalse(self.call()["ok"])
        self.insert.assert_not_called()

    def test_protected_controls_no_mutation(self):
        for field in self.controls:
            self.controls[field] = True
            self.assertFalse(self.call()["ok"], field)
            self.controls[field] = False
        self.insert.assert_not_called()

    def test_old_stamp_session_lease_config_and_expiry(self):
        for changes in (dict(expected_update_stamp=11), dict(session_id="other"), dict(lease_id="l-000000000000")):
            token = self.prepare()
            self.assertFalse(self.call(token, **changes)["mutation"]["attempted"])
        token = self.prepare()
        self.entry.subtract_ticket.expires = 0
        self.assertFalse(self.call(token)["mutation"]["attempted"])
        token = self.prepare()
        self.doc.ConfigurationManager.ActiveConfiguration.Name = "Changed"
        self.allow_synthetic_only()
        self.assertFalse(self.call(token)["mutation"]["attempted"])
        self.insert.assert_not_called()

    def test_superseded_ticket_does_not_consume_current(self):
        old = self.prepare()
        current = self.prepare()
        self.assertFalse(self.call(old)["mutation"]["attempted"])
        self.assertFalse(self.entry.subtract_ticket.consumed)
        self.allow_synthetic_only()
        self.assertTrue(self.call(current)["ok"])

    def test_preexisting_selection_and_background_not_touched(self):
        self.doc.SelectionManager.GetSelectedObjectCount2 = lambda mark: 1
        self.assertFalse(self.call()["ok"])
        self.app.ActiveDoc = object()
        self.assertFalse(self.call()["ok"])
        self.app.ActivateDoc3.assert_not_called()
        self.insert.assert_not_called()

    def test_late_lease_loss_before_commit(self):
        self.allow_synthetic_only()
        token = self.prepare()
        original = native.revalidate
        def lose(*args):
            value = original(*args)
            self.docs.release_lease(self.context["lease_id"], session_id="b10")
            return value
        self.patch(native, "revalidate", side_effect=lose)
        result = self.call(token)
        self.assertFalse(result["mutation"]["attempted"])
        self.insert.assert_not_called()

    def test_null_return_or_exception_never_retries_and_retires(self):
        self.allow_synthetic_only()
        for failure in (None, RuntimeError("first insert error")):
            token = self.prepare()
            if failure is None:
                self.insert.side_effect = None
                self.insert.return_value = None
            else:
                self.insert.side_effect = failure
            result = self.call(token)
            self.assertFalse(result["ok"])
            self.assertEqual(result["mutation"], dict(attempted=True, may_have_changed=True, creation_returned=False))
            self.assertTrue(self.entry.subtract_ticket.consumed)
            self.assertFalse(self.call(token)["mutation"]["attempted"])
        self.assertEqual(self.insert.call_count, 2)

    def test_wrong_definition_enum_keeps_first_and_release_error(self):
        self.allow_synthetic_only()
        token = self.prepare()
        self.definition.OperationType = 15902
        self.definition.ReleaseSelectionAccess.side_effect = RuntimeError("release error")
        result = self.call(token)
        self.assertFalse(result["ok"])
        self.assertIn("wrong definition enum", result["error"]["message"])
        self.assertEqual(result["cleanup_errors"][0]["message"], "release error")
        self.assertTrue(all(result["mutation"].values()))
        self.assertNotIn("volume_accounting", result)
        self.insert.assert_called_once()

    def test_access_failure_still_releases(self):
        self.allow_synthetic_only()
        token = self.prepare()
        self.definition.AccessSelections.return_value = False
        self.assertFalse(self.call(token)["ok"])
        self.definition.ReleaseSelectionAccess.assert_called_once()
        self.doc.EditRebuild3.assert_not_called()

    def test_wrong_role_readback_or_bad_rebuild_fail_after_attempt(self):
        self.allow_synthetic_only()
        self.definition.MainBody = self.original[1]
        result = self.call(self.prepare())
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.assertNotIn("volume_accounting", result)

    def test_rebuild_failure_no_success_fields(self):
        self.allow_synthetic_only()
        token = self.prepare()
        self.doc.EditRebuild3.return_value = False
        result = self.call(token)
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.assertNotIn("volume_accounting", result)

    def test_result_schema_rejects_total_delta_as_main_removal(self):
        self.allow_synthetic_only()
        result = self.call(self.prepare())
        self.assertTrue(result["ok"], result)
        result["volume_accounting"]["main_removed_mm3"] = 1152
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(b10.CREATE, result)

    def test_late_result_registration_failure_preserves_attempt(self):
        self.allow_synthetic_only()
        token = self.prepare()
        self.patch(self.docs, "register_feature", side_effect=RuntimeError("late registration"))
        result = self.call(token)
        self.assertTrue(all(result["mutation"].values()))
        self.assertFalse(result["ok"])
        self.assertNotIn("volume_accounting", result)
        self.assertFalse(self.call(token, expected_update_stamp=13)["mutation"]["attempted"])

    def test_stamp_drift_observed_before_binding_permanently_retires(self):
        token = self.prepare()
        self.doc.GetUpdateStamp = 13
        self.assertFalse(self.call(token)["mutation"]["attempted"])
        self.doc.GetUpdateStamp = 12
        self.allow_synthetic_only()
        self.assertFalse(self.call(token)["mutation"]["attempted"])
        self.insert.assert_not_called()

    def test_intervening_read_retires_ticket_even_without_stamp_change(self):
        from swcli.daemon.operations import _HANDLERS
        token = self.prepare()
        with mock.patch.dict(_HANDLERS, document_inspect=lambda context, values: dict(ok=True)):
            execute_operation(self.app, "document.inspect", {}, documents=self.docs,
                              session_id="b10", document_id=self.entry.document_id)
        self.assertTrue(self.entry.subtract_ticket.consumed)
        self.allow_synthetic_only()
        self.assertFalse(self.call(token)["mutation"]["attempted"])

    def test_source_replaced_with_same_native_id_is_not_authorized(self):
        token = self.prepare()
        self.entry.features[self.ids[0]] = Obj(GetID=1, GetTypeName2="Boss", Name="Main")
        self.assertFalse(self.call(token)["mutation"]["attempted"])
        self.insert.assert_not_called()

    def test_result_wrong_mass_or_tool_not_consumed_fails_after_write(self):
        self.allow_synthetic_only()
        token = self.prepare()
        original = self.insert.side_effect
        def wrong(*args):
            feature = original(*args)
            self.bodies.append(self.original[1])
            return feature
        self.insert.side_effect = wrong
        result = self.call(token)
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.assertIs(self.entry.subtract_ticket.returned_feature, self.combine)
        self.assertNotIn("volume_accounting", result)

    def test_missing_hole_loop_fails_postflight(self):
        self.allow_synthetic_only()
        token = self.prepare()
        self.result_body.GetFaces[4].GetLoopCount = 1
        result = self.call(token)
        self.assertFalse(result["ok"])
        self.assertIn("loop count", result["error"]["message"])
        self.assertTrue(result["mutation"]["may_have_changed"])

    def test_worker_postflight_preserves_boundary_and_original_error(self):
        receipt = dict(ok=False, action=b10.CREATE, mutation=dict(attempted=True, may_have_changed=True, creation_returned=False),
                       cleanup_errors=[], error=dict(type="NativeFirst", message="first"))
        response = {}
        b10.preserve_worker_receipt(response, b10.CREATE, receipt, RuntimeError("postflight"))
        validate_operation_result(b10.CREATE, response["result"])
        self.assertEqual(response["result"]["error"]["message"], "first")
        self.assertTrue(response["result"]["mutation"]["attempted"])


class ContractTests(SubtractFixture):
    def test_catalog_and_cli_context(self):
        for operation in b10.OPERATIONS:
            spec = OPERATION_CATALOG[operation]
            self.assertTrue(spec.selected_document and spec.lease_guarded)
            self.assertFalse(spec.temporary_activation)
            args = ["feature", operation.split(".")[1], "--main-feature-id", self.ids[0],
                    "--tool-feature-id", self.ids[1], "--document", self.entry.document_id,
                    "--if-update-stamp", "12", "--lease", self.context["lease_id"], "--json"]
            if operation == b10.CREATE:
                args += ["--ticket-id", "bs-" + "a"*64]
            result = cli._typed_operation(cli.build_parser().parse_args(args))
            self.assertEqual(result[0], operation)
            self.assertEqual(result[3:], (self.entry.document_id, 12, self.context["lease_id"]))

    def test_invalid_requests_fail_without_transport(self):
        values = dict(self.roles, ticket_id="bs-" + "a"*64)
        ctx = {k: v for k, v in self.context.items() if k != "session_id"}
        for context in (dict(ctx, document_id=None), dict(ctx, document_id="active"), dict(ctx, lease_id=None),
                        dict(ctx, expected_update_stamp=True), dict(ctx, expected_update_stamp=-1)):
            with self.assertRaises(ValueError):
                validate_operation_request(b10.CREATE, values, **context)
        for changes in (dict(ticket_id="swref2:read-only"), dict(ticket_id="bs-" + "a"*64 + "\n"),
                        dict(main_feature_id=self.ids[1]), dict(keep_tools=True), dict(tool_feature_id=[self.ids[1]])):
            with self.assertRaises(ValueError):
                validate_operation_request(b10.CREATE, dict(values, **changes), **ctx)

    def test_sdk_and_mcp_success_and_closed_gate_receipts(self):
        prepared = self.call()
        failed = self.call(prepared["ticket_id"])
        for operation, result in ((b10.PREPARE, prepared), (b10.CREATE, failed)):
            parameters = dict(self.roles, **({"ticket_id": prepared["ticket_id"]} if operation == b10.CREATE else {}))
            response = dict(api_version="swcli/v1", duration_ms=1, request_id="b10-test", success=result["ok"], result=result)
            if not result["ok"]:
                response["error"] = dict(code=result["error"]["type"], message=result["error"]["message"])
            ctx = {k: v for k, v in self.context.items() if k != "session_id"}
            method = getattr(Client(session_id="b10").feature, operation.split(".")[1].replace("-", "_"))
            with mock.patch("swcli.sdk.client.call_daemon", return_value=deepcopy(response)) as wire:
                self.assertEqual(method(**parameters, **ctx, request_id="b10-test").result, result)
                wire.assert_called_once()
            with mock.patch("swcli.mcp.call_daemon", return_value=deepcopy(response)):
                actual = mcp.DaemonBridge(session_id="b10").call("execute", dict(operation=operation, parameters=parameters,
                                     request_id="b10-test", **ctx))
                self.assertEqual(actual, response)

    def test_cli_preserves_typed_guard_and_refuses_wrong_reply(self):
        token = self.prepare()
        result = self.call(token)
        reply = dict(api_version="swcli/v1", request_id="b10-cli", duration_ms=1, success=False,
                     result=result, error=dict(code=result["error"]["type"], message=result["error"]["message"]))
        args = ["--session", "b10", "--request-id", "b10-cli", "feature", "subtract", "--main-feature-id", self.ids[0],
                "--tool-feature-id", self.ids[1], "--document", self.entry.document_id, "--if-update-stamp", "12",
                "--lease", self.context["lease_id"], "--ticket-id", token, "--json"]
        with mock.patch.object(cli, "call_daemon", return_value=deepcopy(reply)) as wire, redirect_stdout(StringIO()) as out:
            self.assertEqual(cli.main(args), 1)
        wire.assert_called_once()
        self.assertEqual(json.loads(out.getvalue()), dict(result, request_id="b10-cli"))
        reply["result"]["main_feature_id"], reply["result"]["tool_feature_id"] = self.ids[1], self.ids[0]
        with mock.patch.object(cli, "call_daemon", return_value=reply), redirect_stdout(StringIO()) as out:
            self.assertEqual(cli.main(args), 1)
        self.assertTrue(json.loads(out.getvalue())["outcome_unknown"])

    def test_windows_guard_script_rejects_mutated_false_success(self):
        import importlib.util
        from pathlib import Path
        path = Path(__file__).resolve().parents[1] / "scripts/ci/verify-boolean-subtract.py"
        spec = importlib.util.spec_from_file_location("b10_guard", path)
        guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(guard)
        result = self.call(self.prepare())
        guard.check_refusal(result)
        for changes in (dict(mutation=dict(attempted=True, may_have_changed=True, creation_returned=False)),
                        dict(ok=True), dict(error=dict(type="Other", message="different"))):
            with self.assertRaises((RuntimeError, OperationResultInvalid)):
                guard.check_refusal(dict(result, **changes))
        for operation in ("document.lease.acquire", "document.lease.release"):
            self.assertIn(operation, OPERATION_CATALOG)

    def test_windows_script_routes_three_surfaces_and_lease_contracts(self):
        import importlib.util
        from pathlib import Path
        import tempfile
        path = Path(__file__).resolve().parents[1] / "scripts/ci/verify-boolean-subtract.py"
        spec = importlib.util.spec_from_file_location("b10_live_guard", path)
        guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(guard)
        prepared = self.call()
        refused = self.call(prepared["ticket_id"])
        with tempfile.TemporaryDirectory() as temp:
            fixture = Path(temp) / "fixture.SLDPRT"
            fixture.write_bytes(b"synthetic fixture, never native")
            before = dict(prepared["document"], path=str(fixture))
            fake_client = Obj(document=Obj(inspect=mock.Mock(return_value=Obj(require_result=lambda: dict(document=before)))),
                feature=Obj(subtract_prepare=mock.Mock(return_value=Obj(require_result=lambda: prepared)),
                            subtract=mock.Mock(return_value=Obj(result=refused))))
            seen = []
            def wire(operation, parameters, **kwargs):
                validate_operation_request(operation, parameters, **{k: kwargs[k] for k in
                    ("document_id", "expected_update_stamp", "lease_id") if k in kwargs})
                seen.append(operation)
                if operation == "daemon.health":
                    return dict(success=True, result=dict(host=dict(owned_by_daemon=True, shared_interactive=False, visible=False)))
                return dict(success=True, result=dict(lease=dict(lease_id=self.context["lease_id"])))
            with mock.patch.object(guard.sys, "platform", "win32"), \
                 mock.patch.object(guard, "Client", return_value=fake_client), \
                 mock.patch.object(guard, "call_daemon", side_effect=wire), \
                 mock.patch.object(guard, "DaemonBridge", return_value=Obj(call=lambda *args: dict(success=False, result=refused))), \
                 mock.patch.object(guard.subprocess, "run", return_value=Obj(returncode=1, stderr="", stdout=json.dumps(refused))):
                record = dict(cleanup_errors=[])
                guard.run(Obj(endpoint="tcp://127.0.0.1:9876", fixture=str(fixture), document_id=self.entry.document_id,
                              main_feature_id=self.ids[0], tool_feature_id=self.ids[1]), record)
            self.assertTrue(record["guard_verified"])
            self.assertEqual(set(record["surfaces"]), {"cli", "sdk", "mcp"})
            self.assertEqual(seen, ["daemon.health", "document.lease.acquire", "document.lease.release"])

    def test_frontends_reject_swapped_context(self):
        prepared = self.call()
        response = dict(api_version="swcli/v1", duration_ms=1, request_id="b10-test", success=True, result=prepared)
        response["result"]["main_feature_id"] = self.ids[1]
        ctx = {k: v for k, v in self.context.items() if k != "session_id"}
        with mock.patch("swcli.sdk.client.call_daemon", return_value=response):
            with self.assertRaises(ProtocolError):
                Client(session_id="b10").feature.subtract_prepare(**self.roles, **ctx, request_id="b10-test")
        with mock.patch("swcli.mcp.call_daemon", return_value=response):
            result = mcp.DaemonBridge(session_id="b10").call("execute", dict(operation=b10.PREPARE,
                        parameters=self.roles, request_id="b10-test", **ctx))
            self.assertFalse(result["success"])
            self.assertTrue(result["outcome_unknown"])


class AdapterTests(SubtractFixture):
    def setUp(self):
        super().setUp()
        self.allow_synthetic_only()

    def reject_before(self, ticket):
        result = self.call(ticket)
        self.assertFalse(result["ok"])
        self.assertEqual(result["mutation"], b10.mutation())
        self.insert.assert_not_called()
        self.definition.AccessSelections.assert_not_called()
        self.assertTrue(self.entry.subtract_ticket.consumed)

    def reject_after(self):
        result = self.call(self.prepare())
        self.assertFalse(result["ok"])
        self.assertTrue(all(result["mutation"].values()))
        self.assertNotIn("volume_accounting", result)
        self.insert.assert_called_once()
        self.assertTrue(self.entry.subtract_ticket.consumed)
        return result

    def test_verified_interfaces_order_and_final_stamp(self):
        result = self.call(self.prepare())
        self.assertTrue(result["ok"], result)
        self.assertEqual([item.args[1] for item in self.dispatch.call_args_list],
                         ["{6B39655E-381B-4BD0-89F5-640D48593F15}", "{526D5A18-6855-411A-9003-7345DD56E5E3}"])
        self.assertEqual(result["update_stamp"], 19)
        self.definition.AccessSelections.assert_called_once_with(self.doc, None)
        self.definition.ReleaseSelectionAccess.assert_called_once()
        self.doc.EditRebuild3.assert_called_once()

    def test_tool_reverse_extent(self):
        original = self.extrusion
        def wrong(app, doc, feature):
            d, data = original(app, doc, feature)
            data.GetDepth = lambda _: .003
            return d, data
        native._read_exact_extrusion.side_effect = wrong
        self.assertFalse(self.call()["ok"])
        self.insert.assert_not_called()

    def test_manager_qi_failure(self):
        self.dispatch.side_effect = RuntimeError("missing interface")
        self.reject_before(self.prepare())

    def test_expiry_during_native_recheck(self):
        token = self.prepare()
        original = native.revalidate
        def expire(*args):
            current = original(*args)
            self.entry.subtract_ticket.expires = 0.
            return current
        self.patch(native, "revalidate", side_effect=expire)
        self.reject_before(token)

    def test_invalid_variant(self):
        for code, tools in ((0x200C, self.original[1:]), (0x2009, self.original), (0x2009, self.original[:1])):
            self.array.side_effect = lambda tool: Obj(varianttype=code, value=tools)
            self.reject_before(self.prepare())

    def test_definition_qi_failure(self):
        self.dispatch.side_effect = [self.doc.FeatureManager, RuntimeError("no definition")]
        self.reject_after()
        self.definition.AccessSelections.assert_not_called()
        self.doc.EditRebuild3.assert_not_called()

    def test_rollback_alias(self):
        self.definition.BodiesToCombine = (self.original[0],)
        self.reject_after()
        self.definition.ReleaseSelectionAccess.assert_called_once()

    def test_rollback_null_array(self):
        self.definition.BodiesToCombine = None
        self.reject_after()
        self.definition.ReleaseSelectionAccess.assert_called_once()

    def during_access(self, change):
        def altered(*args):
            self.access(*args)
            change()
            return True
        self.definition.AccessSelections.side_effect = altered
        self.reject_after()
        self.definition.ReleaseSelectionAccess.assert_called_once()
        self.doc.EditRebuild3.assert_not_called()

    def test_spectator(self):
        self.during_access(lambda: self.bodies.append(self.result_body))

    def test_role_ref_replaced(self):
        self.during_access(lambda: self.objects.update({b"tool": self.original[0]}))

    def test_repeated_source_face(self):
        self.during_access(lambda: setattr(self.features[1], "GetFaces", [self.original[1].GetFaces[0]] * 6))

    def test_role_geometry_drift(self):
        self.during_access(lambda: setattr(self.original[1].GetFaces[0], "GetLoopCount", 2))

    def test_rollback_state_drift(self):
        self.during_access(lambda: setattr(self.doc, "GetUpdateStamp", 22))

    def test_asymmetric_role_identity(self):
        def change():
            wrapper = Obj()
            self.definition.MainBody = wrapper
            body = self.original[0]
            self.app.IsSame = lambda a, b: int(a is b or (a is wrapper and b is body))
        self.during_access(change)

    def test_release_nonvoid(self):
        def bad():
            self.release()
            return False
        self.definition.ReleaseSelectionAccess.side_effect = bad
        result = self.reject_after()
        self.assertIn("unexpected release", result["cleanup_errors"][0]["message"])
        self.doc.EditRebuild3.assert_not_called()

    def test_release_stamp_drift(self):
        def drift():
            self.release()
            self.doc.GetUpdateStamp += 1
        self.definition.ReleaseSelectionAccess.side_effect = drift
        self.assertTrue(self.reject_after()["cleanup_errors"])
        self.doc.EditRebuild3.assert_not_called()

    def test_rollback_flag_remains(self):
        self.combine.IsRolledBack = True
        self.assertTrue(self.reject_after()["cleanup_errors"])

    def test_feature_reference_changed_after_rebuild(self):
        def substitute():
            self.objects[self.combine.ref] = Obj()
            return True
        self.doc.EditRebuild3.side_effect = substitute
        self.reject_after()

    def test_rebuild_stamp_drift(self):
        def drift():
            self.doc.GetUpdateStamp += 1
            return True
        self.doc.EditRebuild3.side_effect = drift
        self.reject_after()


if __name__ == "__main__":
    unittest.main()
