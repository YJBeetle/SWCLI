"""Portable contract and host transaction checks, with no SOLIDWORKS dependency."""
import math
from contextlib import ExitStack
from copy import deepcopy
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swcli import cli
from swcli.hosts import windows_segment_edit as native
from swcli.hosts.windows_sketch_inspection import inspect_sketch_windows
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client
from swcli.segment_edit import OP, LEDGER, validate_reply
from test_material_profiles_api import fixture
from test_windows_sketch_loops import segment

CTX = dict(document_id="d-abc123", expected_update_stamp=12, lease_id="l-abc123abc123")
SID = "s-abc123"
SCOPE = ("test", CTX["document_id"], SID, 12)
LINE = dict(sketch_id=SID, mode="add-line", start_mm=[-7., 0.], end_mm=[2., 5.], construction=True)
ARC = dict(sketch_id=SID, mode="add-arc", start_mm=[15., 3.], center_mm=[12., 3.],
           end_mm=[12., 6.], rotation=1)
CIRCLE = dict(sketch_id=SID, mode="add-circle", center_mm=[2., 6.], radius_mm=1.5)
TOKEN = "se-" + "a"*32


def complete(row):
    row.update(session_id="test", document=dict(title="Part", path="", type=1, modified=True,
               update_stamp=row.get("final_update_stamp", 12), document_id=CTX["document_id"],
               active=True, current=True))
    return row


def success():
    return complete(dict(dict.fromkeys(LEDGER, True), action=OP, input=LINE, ok=True,
                         before_update_stamp=12, final_update_stamp=15, constraint_status=2,
                         before_count=2, after_count=3, verified_others=2, new_segment_id=TOKEN,
                         construction=True, cleanup_errors=[]))


class SegmentContract(unittest.TestCase):
    def test_cli_sdk_mcp(self):
        args = cli.build_parser().parse_args(["sketch", "edit-segment", SID, "--mode", "add-line",
            "--start-mm", "-7", "0", "--end-mm", "2", "5", "--construction",
            "--document", CTX["document_id"], "--if-update-stamp", "12", "--lease", CTX["lease_id"], "--json"])
        self.assertEqual(cli._typed_operation(args), (OP, LINE, True, *CTX.values()))
        response = dict(api_version="swcli/v1", request_id="edit-1", duration_ms=5, success=True, result=success())
        with patch("swcli.sdk.client.call_daemon", return_value=response) as sdk, \
             patch("swcli.mcp.call_daemon", return_value=response) as mcp:
            Client(session_id="test").sketch.edit_segment(**LINE, **CTX, request_id="edit-1")
            DaemonBridge(session_id="test").call("execute", dict(operation=OP, parameters=LINE,
                                                               request_id="edit-1", **CTX))
        for transport in (sdk, mcp):
            self.assertEqual(transport.call_args.args, (OP, LINE))

    def test_context_and_field_exclusivity(self):
        for key in CTX:
            with self.assertRaises(ValueError):
                validate_operation_request(OP, LINE, **dict(CTX, **{key: None}))
        for invalid in (dict(LINE, segment_id=TOKEN), dict(LINE, start_mm=[2,5]),
                        dict(LINE, start_mm=[0, math.nan]), dict(CIRCLE, radius_mm=True),
                        dict(ARC, rotation=True), dict(ARC, rotation=0), dict(ARC, end_mm=[12,10]),
                        dict(mode="delete", sketch_id=SID, segment_id=TOKEN, construction=True),
                        dict(mode="set-construction", sketch_id=SID, segment_id=TOKEN)):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate_operation_request(OP, invalid, **CTX)
        for incompatible in ("references", "material_profiles", "circle_relations"):
            with self.assertRaises(ValueError):
                validate_operation_request("sketch.inspect", dict(sketch_id=SID, segment_references=True,
                                                                  **{incompatible: True}))

    def test_response_bound_to_exact_changes(self):
        response = dict(api_version="swcli/v1", request_id="edit-1", duration_ms=5, success=True, result=success())
        request = dict(parameters=LINE, session_id="test", request_id="edit-1", **CTX)
        validate_reply(OP, response, request)
        for change in (dict(parameters=ARC), dict(expected_update_stamp=15), dict(request_id="other"),
                       dict(session_id="other"), dict(document_id="d-abcdef")):
            with self.assertRaises(ValueError):
                validate_reply(OP, response, dict(request, **change))
        for change in (dict(verified_others=1), dict(before_count=5), dict(construction=False),
                       dict(write_returned=False), dict(after_count=1), dict(cleanup_errors=["error"])):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(success(), **change))

    def test_open_and_construction_snapshot(self):
        host = fixture()
        sketch = host.sketch_feature.GetSpecificFeature2
        sketch.GetSketchSegments[0].ConstructionGeometry = True
        sketch.GetSketchContours = []
        result = inspect_sketch_windows(**vars(host), reference_scope=SCOPE, segment_references=True)
        self.assertTrue(result["ok"], result)
        result["sketch"]["sketch_id"] = SID
        validate_operation_result("sketch.inspect", complete(result))
        ids = [r["references"]["segment"] for r in result["segments"]]
        self.assertNotIn("contour", result["segments"][0]["references"])
        self.assertFalse(inspect_sketch_windows(**vars(host), reference_scope=SCOPE)["ok"])
        sketch.GetSketchSegments.reverse()
        stable = inspect_sketch_windows(**vars(host), reference_scope=SCOPE, segment_references=True,
                                        element_id=ids[0])
        self.assertEqual(ids[::-1], [r["references"]["segment"] for r in stable["segments"]])
        self.assertEqual(stable["matched_element_id"], ids[0])
        sketch.GetSketchSegments[-1].ConstructionGeometry = False
        stale = inspect_sketch_windows(**vars(host), reference_scope=SCOPE, segment_references=True,
                                       element_id=ids[0])
        self.assertEqual(stale["error"]["type"], "SketchElementStale")
        for attr in ("rotation", "length_mm", "references"):
            bad = deepcopy(result)
            arc = next(r for r in bad["segments"] if "rotation" in r)
            del arc[attr]
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result("sketch.inspect", bad)


class SegmentHost(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        host = fixture()
        self.app, self.doc, self.feature = host.app, host.document, host.sketch_feature
        self.sketch = self.feature.GetSpecificFeature2
        self.sketch.RelationManager = NS(GetRelationsCount=lambda _: 0, GetRelations=lambda _: None)
        self.feature.IsSuppressed = self.feature.IsFrozen = False
        self.feature.GetFirstDisplayDimension = self.feature.GetChildren = None
        self.app.ActiveDoc, self.app.RevisionNumber = self.doc, "33.5.0"
        self.doc.GetConfigurationCount = 1
        self.doc.ConfigurationManager = NS(ActiveConfiguration=NS(Name="Default"))
        self.doc.IsOpenedReadOnly = self.doc.IsOpenedViewOnly = False
        self.doc.GetSaveFlag = True
        self.doc.GetPathName = ""
        self.app.GetDocumentCount = 1
        self.doc.ListAuxiliaryExternalFileReferencesCount = 0
        self.doc.GetEquationMgr = NS(LinkToFile=False)
        self.doc.ForceRebuild3 = Mock(return_value=True)
        self.stack.enter_context(patch("swcli.hosts.windows_sketch_rebuild._running_command",
                                       return_value={"ui_active": False}))
        self.manager = self.doc.SketchManager
        self.manager.AddToDB = False
        self.sel = None
        self.doc.SelectionManager = NS(
            GetSelectedObjectCount2=lambda m: int(self.sel is not None),
            GetSelectedObjectMark=lambda _: 0,
            GetSelectedObjectType3=lambda i,m: 9 if self.sel is self.feature else 10,
            GetSelectedObject6=lambda i,m: self.sel)
        self.feature._oleobj_ = True
        self.feature.Select2 = lambda *a: self.select(self.feature)
        self.doc.EditSketch = self.enter
        self.manager.InsertSketch = lambda _: self.exit()
        self.manager.CreateLine = lambda *a: self.add(LINE)
        self.manager.CreateCircleByRadius = lambda *a: self.add(CIRCLE)
        self.manager.CreateArc = lambda *a: self.add(ARC)
        self.doc.Extension = NS(GetPersistReference3=lambda obj: bytes([obj.GetID[0]+1]),
                                DeleteSelection2=self.delete, HasDesignTable=False,
                                ListExternalFileReferencesCount=0)
        self.doc.EditRebuild3 = Mock(spec=lambda: None, return_value=True)
        self.objects = self.sketch.GetSketchSegments
        for obj in self.objects:
            obj.Select4 = lambda *a, obj=obj: self.select(obj)
        self.scope = SCOPE
        self.guard = Mock()
        for name, value in (("_native_windows", lambda: True), ("_running_command", lambda a: {"ui_active":False}),
                            ("_health", lambda *a, **kw: None), ("_variant", lambda *a: None),
                            ("resolve_verified_reference", self.resolve)):
            self.stack.enter_context(patch.object(native, name, value))

    def resolve(self, ext, ref):
        obj, = [o for o in self.objects if ext.GetPersistReference3(o) == ref]
        return obj

    def enter(self):
        self.manager.ActiveSketch = self.sketch
        self.sel = None

    def exit(self):
        self.manager.ActiveSketch = None
        self.doc.GetUpdateStamp += 1

    def select(self, obj):
        self.sel = obj
        return True

    def add(self, params):
        self.assertTrue(self.manager.AddToDB)
        raw = dict(params)
        if params is LINE:
            raw.update(kind=0, length_mm=math.dist(params["start_mm"], params["end_mm"]))
        elif params is ARC:
            raw.update(kind=1, length_mm=math.pi*1.5, radius_mm=3.)
        obj = segment(self.sketch, raw, 42)
        obj.Select4 = lambda *a: self.select(obj)
        self.objects.append(obj)
        return obj

    def delete(self, flags):
        self.assertEqual(flags, 0)
        self.objects[:] = [obj for obj in self.objects if obj is not self.sel]
        self.sel = None
        return True

    def perform(self, params):
        result = native.edit_segment(self.app, self.doc, self.feature, self.scope, params, self.guard)
        validate_operation_result(OP, complete(result))
        self.scope = (*self.scope[:-1], self.doc.GetUpdateStamp)
        return result

    def test_add_three_primitives(self):
        for params in (LINE, ARC, CIRCLE):
            result = self.perform(params)
            self.assertTrue(result["ok"], result)
            self.doc.ForceRebuild3.assert_not_called()
            self.assertFalse(self.manager.AddToDB)
            self.assertIsNone(self.manager.ActiveSketch)
            self.objects.pop()

    def test_conversion_stale_and_delete(self):
        result = self.perform(LINE)
        self.assertTrue(result["ok"], result)
        params = dict(sketch_id=SID, mode="set-construction", segment_id=result["new_segment_id"], construction=False)
        converted = self.perform(params)
        self.assertTrue(converted["ok"], converted)
        self.assertFalse(self.perform(params)["attempted"])
        deleted = self.perform(dict(mode="delete", sketch_id=SID, segment_id=converted["new_segment_id"]))
        self.assertTrue(deleted["ok"], deleted)
        self.assertEqual(deleted["verified_others"], 9)

    def test_legacy_segment_not_endpoint(self):
        old = inspect_sketch_windows(app=self.app, document=self.doc, sketch_feature=self.feature,
                                      reference_scope=self.scope)["segments"][0]["references"]
        for role in ("start", "contour"):
            rejected = self.perform(dict(sketch_id=SID, mode="delete", segment_id=old[role]))
            self.assertFalse(rejected["attempted"])
        changed = self.perform(dict(sketch_id=SID, mode="delete", segment_id=old["segment"]))
        self.assertTrue(changed["ok"], changed)

    def test_wrong_stamp_selection_lease_and_constraints(self):
        self.doc.GetUpdateStamp += 1
        self.assertFalse(self.perform(LINE)["attempted"])
        self.sel = self.feature
        self.assertFalse(self.perform(LINE)["attempted"])
        self.sel = None
        self.guard.side_effect = ValueError("expired")
        self.assertFalse(self.perform(LINE)["attempted"])
        self.guard.side_effect = None
        self.sketch.GetConstrainedStatus = 4
        self.assertFalse(self.perform(LINE)["attempted"])
        self.sketch.GetConstrainedStatus = 2
        self.sketch.RelationManager.GetRelationsCount = lambda _: 1
        self.assertFalse(self.perform(LINE)["attempted"])
        self.doc.EditRebuild3.assert_not_called()

    def test_foreign_selection_before_delete(self):
        target = native._snapshot(self.app, self.doc, self.feature, self.scope)[1]["segments"][0]
        self.objects[0].Select4 = lambda *a: self.select(self.objects[1])
        rejected = self.perform(dict(sketch_id=SID, mode="delete", segment_id=target["references"]["segment"]))
        self.assertTrue(rejected["attempted"])
        self.assertFalse(rejected["write_attempted"])
        self.assertTrue(rejected["cleanup_errors"])
        self.assertEqual(len(self.objects), 9)

    def test_nontarget_drift_is_partial_write(self):
        def drift():
            self.objects[0].GetStartPoint2.X += .001
            return True
        self.doc.EditRebuild3.side_effect = drift
        result = self.perform(ARC)
        self.assertFalse(result["ok"])
        self.assertTrue(result["write_returned"] and result["may_have_changed"])
        self.assertNotIn("new_segment_id", result)
        self.assertEqual(self.doc.EditRebuild3.call_count, 1)

    def test_creation_error_and_failed_exit_keep_first_error(self):
        self.manager.CreateLine = Mock(side_effect=ValueError("first"))
        self.manager.InsertSketch = Mock(side_effect=RuntimeError("second"))
        result = self.perform(LINE)
        self.assertEqual(result["error"]["message"], "first")
        self.assertIn("second", result["cleanup_errors"][0])
        self.assertTrue(result["write_attempted"] and result["may_have_changed"])
        self.assertFalse(result["write_returned"] or self.manager.AddToDB)

    def auto_select(self, replacement=None):
        def create(*args):
            obj = self.add(LINE)
            self.sel = replacement or obj
            return obj
        self.manager.CreateLine = create

        def deselect(manager):
            self.assertIs(manager, self.doc.SelectionManager)
            self.assertIs(self.sel, self.objects[-1])
            self.sel = None
            return 1
        self.deselect = self.stack.enter_context(patch.object(native, "_deselect_segment", side_effect=deselect))

    def test_release_created_or_converted_segment(self):
        self.auto_select()
        def set_property(obj, name, value):
            setattr(obj, name, value)
            self.sel = obj
        with patch.object(native, "setattr", set_property, create=True):
            result = self.perform(LINE)
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.deselect.call_count, 2)
        self.assertIsNone(self.sel)

    def test_reject_foreign_auto_selection_without_converting(self):
        self.auto_select(self.objects[1])
        result = self.perform(LINE)
        self.assertFalse(result["ok"])
        self.assertIn("after-create selection", result["error"]["message"])
        self.assertTrue(result["write_returned"] and result["may_have_changed"])
        self.assertFalse(self.objects[-1].ConstructionGeometry)
        self.deselect.assert_not_called()

    def test_reject_auto_selection_wrong_mark(self):
        self.auto_select()
        manager = self.doc.SelectionManager
        manager.GetSelectedObjectMark = lambda _: 7 if self.sel is self.objects[-1] else 0
        result = self.perform(LINE)
        self.assertIn("'mark': 7", result["error"]["message"])
        self.deselect.assert_not_called()

    def test_reject_auto_selection_wrong_type(self):
        self.auto_select()
        manager = self.doc.SelectionManager
        previous = manager.GetSelectedObjectType3
        manager.GetSelectedObjectType3 = lambda i, m: 11 if self.sel is self.objects[-1] else previous(i, m)
        result = self.perform(LINE)
        self.assertIn("'type': 11", result["error"]["message"])
        self.deselect.assert_not_called()

    def test_reject_auto_selection_extra_items(self):
        self.auto_select()
        manager = self.doc.SelectionManager
        previous = manager.GetSelectedObjectCount2
        manager.GetSelectedObjectCount2 = lambda m: 2 if self.sel is self.objects[-1] else previous(m)
        result = self.perform(LINE)
        self.assertIn("'count[-1]': 2", result["error"]["message"])
        self.deselect.assert_not_called()

    def test_reject_auto_selection_replacement_before_deselect(self):
        self.auto_select()
        manager = self.doc.SelectionManager
        original = manager.GetSelectedObject6
        count = 0
        def selected(i, m):
            nonlocal count
            if self.sel is self.objects[-1]:
                count += 1
                if count == 3:
                    return self.objects[1]
            return original(i, m)
        manager.GetSelectedObject6 = selected
        result = self.perform(LINE)
        self.assertFalse(result["ok"])
        self.assertIn("after-create selection", result["error"]["message"])
        self.deselect.assert_not_called()

    def test_deselect_must_return_status_and_leave_no_selection(self):
        self.auto_select()
        self.deselect.side_effect = lambda _: 1
        result = self.perform(LINE)
        self.assertIn("'deselected': 1", result["error"]["message"])
        self.assertFalse(self.objects[-1].ConstructionGeometry)
        self.deselect.assert_called_once()

    def test_conversion_does_not_clear_foreign_selection(self):
        self.auto_select()
        def set_property(obj, name, value):
            setattr(obj, name, value)
            self.sel = self.objects[1]
        with patch.object(native, "setattr", set_property, create=True):
            result = self.perform(LINE)
        self.assertFalse(result["ok"])
        self.assertIn("after-conversion selection", result["error"]["message"])
        self.assertTrue(self.objects[-1].ConstructionGeometry)
        self.deselect.assert_called_once()

    def test_same_stamp_force_once_and_reobserve_without_repeating_write(self):
        self.manager.InsertSketch = lambda _: setattr(self.manager, "ActiveSketch", None)
        self.manager.CreateArc = Mock(wraps=self.manager.CreateArc)

        def force(top):
            self.doc.GetUpdateStamp += 2
            return True

        self.doc.ForceRebuild3.side_effect = force
        result = self.perform(ARC)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["force_rebuild_attempted"] and result["force_rebuilt"])
        self.assertEqual((result["ordinary_update_stamp"], result["final_update_stamp"]), (12, 14))
        self.doc.ForceRebuild3.assert_called_once_with(False)
        self.manager.CreateArc.assert_called_once()
        self.doc.EditRebuild3.assert_called_once()
        current = native._snapshot(self.app, self.doc, self.feature, self.scope)[1]
        self.assertEqual(result["new_segment_id"], current["segments"][-1]["references"]["segment"])
        for change in (dict(force_rebuilt=False), dict(ordinary_update_stamp=13)):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(result, **change))

    def test_same_stamp_denied_if_other_document_is_open(self):
        self.manager.InsertSketch = lambda _: setattr(self.manager, "ActiveSketch", None)
        self.app.GetDocumentCount = 2
        result = self.perform(ARC)
        self.assertFalse(result["ok"])
        self.assertIn("single idle active part", result["error"]["message"])
        self.assertNotIn("force_rebuild_attempted", result)
        self.doc.ForceRebuild3.assert_not_called()

    def test_same_stamp_denied_if_external_references_exist(self):
        self.manager.InsertSketch = lambda _: setattr(self.manager, "ActiveSketch", None)
        self.doc.Extension.ListExternalFileReferencesCount = 1
        result = self.perform(ARC)
        self.assertFalse(result["ok"])
        self.assertIn("external controls", result["error"]["message"])
        self.doc.ForceRebuild3.assert_not_called()

    def test_force_failure_retains_attempt_and_never_retries(self):
        self.manager.InsertSketch = lambda _: setattr(self.manager, "ActiveSketch", None)
        self.doc.ForceRebuild3.return_value = False
        result = self.perform(ARC)
        self.assertFalse(result["ok"] or result["force_rebuilt"])
        self.assertTrue(result["force_rebuild_attempted"] and result["may_have_changed"])
        self.assertNotIn("new_segment_id", result)
        self.assertNotIn("final_update_stamp", result)
        self.doc.ForceRebuild3.assert_called_once_with(False)

    def test_force_rebuild_loses_active_document(self):
        self.manager.InsertSketch = lambda _: setattr(self.manager, "ActiveSketch", None)

        def switch(top):
            self.app.ActiveDoc = object()
            return True

        self.doc.ForceRebuild3.side_effect = switch
        result = self.perform(ARC)
        self.assertFalse(result["ok"])
        self.assertTrue(result["force_rebuilt"])
        self.assertNotIn("new_segment_id", result)
        self.assertNotIn("verified_others", result)
        self.doc.ForceRebuild3.assert_called_once_with(False)

    def test_force_rebuild_rejects_non_target_drift(self):
        self.manager.InsertSketch = lambda _: setattr(self.manager, "ActiveSketch", None)

        def drift(top):
            self.doc.GetUpdateStamp += 1
            self.objects[0].GetStartPoint2.Y -= .002
            return True

        self.doc.ForceRebuild3.side_effect = drift
        result = self.perform(ARC)
        self.assertFalse(result["ok"])
        self.assertIn("unrelated sketch segment changed", result["error"]["message"])
        self.assertTrue(result["force_rebuilt"])
        self.assertNotIn("verified_others", result)
        self.assertNotIn("new_segment_id", result)

    def test_unchanged_stamp_retains_observations_without_issuing_ids(self):
        self.doc.GetUpdateStamp = 146
        self.scope = (*self.scope[:-1], 146)
        self.manager.InsertSketch = lambda _: setattr(self.manager, "ActiveSketch", None)
        initial = native._snapshot(self.app, self.doc, self.feature, self.scope)[1]
        old = initial["segments"][0]["references"]["segment"]
        result = self.perform(ARC)
        self.assertFalse(result["ok"])
        self.assertTrue(result["rebuilt"] and result["write_returned"] and result["may_have_changed"])
        self.assertIn("GetUpdateStamp=146->146, GetSaveFlag=True", result["error"]["message"])
        self.assertIn("reference rotation verified", result["error"]["message"])
        self.assertIn("after ForceRebuild3", result["error"]["message"])
        self.doc.ForceRebuild3.assert_called_once_with(False)
        self.assertEqual(result["before_update_stamp"], result["final_update_stamp"])
        self.assertEqual(result["before_count"] + 1, result["after_count"])
        self.assertEqual(result["before_count"], result["verified_others"])
        self.assertNotIn("new_segment_id", result)
        self.assertFalse(self.perform(dict(sketch_id=SID, mode="delete", segment_id=old))["attempted"])
        self.doc.EditRebuild3.assert_called_once()

    def test_same_stamp_drift_retains_first_error_without_claiming_identity(self):
        self.manager.InsertSketch = lambda _: setattr(self.manager, "ActiveSketch", None)

        def drift():
            self.objects[0].GetStartPoint2.X += .001
            return True

        self.doc.EditRebuild3.side_effect = drift
        result = self.perform(CIRCLE)
        self.assertFalse(result["ok"])
        self.doc.ForceRebuild3.assert_not_called()
        self.assertIn("GetUpdateStamp=12->12", result["error"]["message"])
        self.assertIn("unrelated sketch segment changed", result["error"]["message"])
        self.assertNotIn("verified_others", result)
        self.assertNotIn("new_segment_id", result)

    def test_dirty_false_is_not_a_success_even_when_stamp_advances(self):
        self.doc.GetSaveFlag = False
        result = self.perform(ARC)
        self.assertFalse(result["ok"])
        self.assertIn("GetUpdateStamp=12->13, GetSaveFlag=False", result["error"]["message"])
        self.assertNotIn("new_segment_id", result)

    def test_existing_dependency_and_rollover(self):
        self.feature.GetChildren = [object()]
        self.assertFalse(self.perform(CIRCLE)["attempted"])
        self.feature.GetChildren = None
        self.feature.GetFirstDisplayDimension = object()
        self.assertFalse(self.perform(CIRCLE)["attempted"])
        self.feature.GetFirstDisplayDimension = None
        old_resolve = self.resolve

        def drift(ext, ref):
            if self.manager.ActiveSketch is self.sketch:
                self.doc.GetUpdateStamp += 1
            return old_resolve(ext, ref)

        with patch.object(native, "resolve_verified_reference", drift):
            result = self.perform(ARC)
        self.assertTrue(result["attempted"])
        self.assertFalse(result["write_attempted"])
        self.assertIn("concurrent", result["error"]["message"])

    def test_wrong_persistent_segment_and_duplicate(self):
        with patch.object(native, "resolve_verified_reference", lambda *args: self.objects[1]):
            self.assertFalse(self.perform(CIRCLE)["attempted"])
        self.assertTrue(self.perform(ARC)["ok"])
        self.assertFalse(self.perform(ARC)["attempted"])
        self.assertFalse(self.perform(dict(ARC, rotation=-1, start_mm=ARC["end_mm"],
                                          end_mm=ARC["start_mm"]))["attempted"])


class VerificationScript(unittest.TestCase):
    def test_reopened_geometry_includes_trim_and_non_target(self):
        from scripts.ci.verify_sketchedit_130 import inspect_geometry
        def p(x, y):
            return dict(x=x, y=y, z=0)
        line = dict(type_code=0, construction=True, length_mm=math.sqrt(89),
                    geometry=dict(start_mm=p(-3, 2), end_mm=p(5, 7)))
        arc = dict(type_code=1, construction=False, rotation=-1, length_mm=1.5*math.pi,
                   geometry=dict(center_mm=p(12, 3), radius_mm=3, start_mm=p(12, 6), end_mm=p(15, 3)))
        circle = dict(type_code=1, construction=False, geometry=dict(
            complete_circle=True, center_mm=p(-10, -5), radius_mm=2.5))
        snapshot = dict(segment_references=True, geometry_complete=True, editing=False,
                        profile_segment_count=2, segment_count=3, segments=[arc, circle, line])
        inspect_geometry(snapshot)
        for target, key, value in ((line, "construction", False), (arc, "rotation", 1),
                                   (circle["geometry"], "radius_mm", 2.6)):
            with patch.dict(target, {key: value}), self.assertRaises(RuntimeError):
                inspect_geometry(snapshot)
