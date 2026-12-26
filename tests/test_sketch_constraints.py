import json
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from swcli import cli
from swcli.hosts import windows_sketch_constraints as host
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client
from swcli.sketch_constraints import OP, validate_reply, verify_geometry

from test_linked_diameter import A, B, C, CTX, check_dimension_worker

P = dict(sketch_id="s-abc123", relation="horizontal-distance", element_ids=[A, B], mode="add", distance_mm=4.)
FRAME = [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0]
TOP = [1, 0, 0, 0, 0, 1, 0, -1, 0, 0, 0, 0, 1, 0, 0, 0]


def receipt():
    return dict(**P, action=OP, ok=True, session_id="test", attempted=True, may_have_changed=True,
                native_type=1, constraint_status=2, cleanup_errors=[], driver_name="D1@草图1", actual_mm=4.,
                before_update_stamp=12, rebuilt=True, relations_before=0, relations_after=1, geometry_unchanged=True,
                document=dict(title="P", path="", type=1, modified=True, update_stamp=16,
                              document_id=CTX["document_id"], active=True, current=True))


def envelope(r):
    return dict(api_version="swcli/v1", request_id="link-1", duration_ms=5, success=True, result=r)


def pt(x, y):
    return dict(x=x, y=y, z=0.)


LINE = dict(kind="line", start_mm=pt(0, -5), end_mm=pt(0, 4))


class Constraints(unittest.TestCase):
    def test_clients(self):
        args = cli.build_parser().parse_args(["sketch", "constrain", P["sketch_id"], "--mode", "add",
            "--relation", P["relation"], "--element-ids", json.dumps([A, B]), "--distance-mm", "4",
            "--document", CTX["document_id"], "--if-update-stamp", "12", "--lease", CTX["lease_id"], "--json"])
        self.assertEqual(cli._typed_operation(args), (OP, P, True, *CTX.values()))
        with patch("swcli.sdk.client.call_daemon", return_value=envelope(receipt())) as sdk, \
             patch("swcli.mcp.call_daemon", return_value=envelope(receipt())) as mcp:
            Client(session_id="test").sketch.constrain(**P, **CTX, request_id="link-1").require_result()
            DaemonBridge(session_id="test").call("execute", dict(operation=OP, parameters=P,
                                                                 request_id="link-1", **CTX))
        for transport in (sdk, mcp):
            self.assertEqual(transport.call_args.args, (OP, P))

    def test_selection_and_force_receipt(self):
        data = dict(receipt(), selection_counts=[1, 1], selection_marks=[0], selection_types=[14],
                    deselect_status=[1], force_rebuild_attempted=True, force_rebuilt=True, ordinary_update_stamp=12)
        validate_operation_result(OP, data)
        for changes in (dict(selection_marks=[1]), dict(selection_counts=[1, 0]), dict(deselect_status=[0]),
                        dict(selection_types=[10]), dict(force_rebuilt=False), dict(ordinary_update_stamp=11)):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(data, **changes))
        for field in ("force_rebuilt", "selection_counts", "selection_marks"):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, {k: v for k, v in data.items() if k != field})

    def test_context(self):
        for field in CTX:
            with self.assertRaises(ValueError):
                validate_operation_request(OP, P, **dict(CTX, **{field: None}))
        for patch_in in (dict(mode="remove"), dict(mode="create"), dict(segment_references=1),
                         dict(guide_sketch_id="s-xyz123"), dict(relation="pierce"),
                         dict(distance_mm=True), dict(distance_mm=float("nan")), dict(element_ids=[A, A]),
                         dict(element_ids=[A, C, B]), dict(element_ids=[A, "foo"]), dict(sketch_id="bad")):
            with self.subTest(patch=patch_in), self.assertRaises(ValueError):
                validate_operation_request(OP, dict(P, **patch_in), **CTX)

    def test_guide(self):
        p = dict(mode="add", relation="pierce", sketch_id="s-abc123", element_ids=[A, B])
        for extra in ({}, dict(guide_sketch_id=p["sketch_id"])):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, dict(p, **extra), **CTX)
        validate_operation_request(OP, dict(p, guide_sketch_id="s-bca123"), **CTX)

    def test_result(self):
        validate_operation_result(OP, receipt())
        for changes in (dict(geometry_unchanged=False), dict(driver_name=""), dict(native_type=2),
                        dict(relations_after=0), dict(constraint_status=4), dict(attempted=False),
                        dict(actual_mm=4.1), dict(cleanup_errors=["restore"]), dict(mode="verify")):
            with self.subTest(changes=changes), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(receipt(), **changes))

    def test_correlation(self):
        req = dict(operation=OP, request_id="link-1", parameters=P, session_id="test", **CTX)
        validate_reply(OP, envelope(receipt()), req)
        for change in (dict(element_ids=[B, A]), dict(session_id="other"), dict(before_update_stamp=10),
                       dict(distance_mm=6, actual_mm=6), dict(segment_references=True)):
            with self.assertRaises(ValueError):
                validate_reply(OP, envelope(dict(receipt(), **change)), req)

    def test_owned_worker(self):
        check_dimension_worker(self, OP, P, receipt())

    def test_geometry(self):
        circle = dict(kind="arc", complete_circle=True, radius_mm=2., center_mm=pt(2, 1))
        for kind, good, bad in [
                ("symmetric", [(-2, 1), (2, 1), LINE], [(-2, 1), (2, 2), LINE]),
                ("tangent", [LINE, circle], [LINE, dict(circle, radius_mm=1)]),
                ("coincident", [(0, 0), LINE], [(0, 5), LINE]),
                ("horizontal-distance", [(0, 1), (-4, 2)], [(0, 1), (4.01, 2)]),
                ("vertical-distance", [(1, 3), (2, -1)], [(1, 3), (2, 0)]),
                ("pierce", [(0, 0), LINE], [(0, 1), LINE])]:
            p = dict(P, relation=kind)
            verify_geometry(p, good, FRAME, TOP)
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                verify_geometry(p, bad, FRAME, TOP)

    def test_pierce_rejects_projection_without_intersection(self):
        for guide, line in ((FRAME, LINE), (TOP, dict(LINE, start_mm=pt(0, 2)))):
            with self.assertRaises(ValueError):
                verify_geometry(dict(P, relation="pierce"), [(0, 0), line], FRAME, guide)

    def test_non_target_preservation(self):
        graph = {"other": ("D", 2)}
        host._verify_change(graph, dict(graph, target=None), "target", "add")
        host._verify_change(dict(graph, target=None), graph, "target", "remove")
        for bad in (graph, dict(target=None), dict(target=None, other=("D", 3))):
            with self.assertRaises(ValueError):
                host._verify_change(graph, bad, "target", "add")

    def test_duplicate_and_overconstraint(self):
        target = (1, ("a", "b"), 11)
        for graph, status in (({}, 3), ({target: None}, 2), ({(26, target[1], 0): None}, 2)):
            with self.assertRaises(ValueError):
                host._preflight(graph, target, status, "add")
        for mode in ("verify", "remove"):
            with self.assertRaises(ValueError):
                host._preflight({}, target, 2, mode)

    def test_unhealthy_census(self):
        for counts in ([0, 1, 0, 0], [0, 0, 1, 0], [1, 0, 0, 0], [0, False, 0, 0]):
            manager = NS(GetRelationsCount=lambda i: counts[i], GetRelations=lambda i: [])
            with self.assertRaises(ValueError):
                host._graph([NS(sketch=NS(RelationManager=manager))], None, None, False)

    def test_no_write_stale_guard(self):
        app = NS(Visible=False, GetDocumentCount=1, RevisionNumber="33.5.0", IsSame=lambda a, b: int(a is b))
        manager = NS(ActiveSketch=None)
        doc = NS(IsOpenedReadOnly=False, SketchManager=manager, SelectionManager=Mock(),
                 GetConfigurationCount=1, GetType=1, IsOpenedViewOnly=False, GetUpdateStamp=13)
        app.ActiveDoc = doc
        with patch.object(host, "_native_windows", return_value=True), \
             patch.object(host, "_configuration", return_value="x"), \
             patch.object(host, "_running_command", return_value={"ui_active": False}), \
             patch.object(host, "_edit") as edit:
            r = host.constrain(app, doc, NS(GetSpecificFeature2=object()), (12,), P, lambda: None)
        self.assertIn("stale", r["error"]["message"])
        self.assertFalse(r["attempted"] or r["may_have_changed"])
        edit.assert_not_called()


class SimulatedSketch(unittest.TestCase):
    """Exercise native dispatch, graph comparison and cleanup without a COM host."""
    def setUp(self):
        self.selection, self.graph = [], []
        self.rebuilds = 0
        self.app = NS(RevisionNumber="33.5.0", Visible=False, GetDocumentCount=1,
                      IsSame=lambda first, second: int(first is second))
        self.manager = NS(ActiveSketch=None, InsertSketch=self.exit)
        self.doc = self.app.ActiveDoc = NS(IsOpenedReadOnly=False, GetType=1, GetConfigurationCount=1,
            IsOpenedViewOnly=False, GetUpdateStamp=12, SketchManager=self.manager,
            SelectionManager=NS(GetSelectedObjectCount2=lambda mark: len(self.selection),
                GetSelectedObjectMark=lambda i: 0, GetSelectedObjectType3=lambda i, mark: 9,
                GetSelectedObject6=lambda i, mark: self.selection[i-1]), EditSketch=self.enter,
            ClearSelection2=Mock(side_effect=lambda all_: self.selection.clear()), EditRebuild3=self.rebuild)
        self.sketch = NS(Is3D=False, GetConstrainedStatus=2,
            RelationManager=NS(GetRelationsCount=lambda i: 0 if i else len(self.graph),
                               GetRelations=lambda i: self.graph, AddRelation=Mock(side_effect=self.add),
                               DeleteRelation=Mock(side_effect=self.remove)))
        self.feature = NS(_oleobj_=object(), GetSpecificFeature2=self.sketch, IsFrozen=False, IsSuppressed=False,
                          Select2=lambda append, mark: self.selection.append(self.feature) is None)
        self.line = NS(GetSketch=self.sketch, GetType=0, GetLength=.009, GetID=(1, 2), ConstructionGeometry=False,
                       GetStartPoint2=self.point(0, -5, 1), GetEndPoint2=self.point(0, 4, 2))
        self.circle = NS(GetSketch=self.sketch, GetType=1, GetID=(1, 3), ConstructionGeometry=False,
                         GetCenterPoint2=self.point(0, 1, 3), GetRadius=.001, IsCircle=1)
        self.other = NS(GetSketch=self.sketch, GetType=1, GetID=(1, 4), ConstructionGeometry=False,
                        GetCenterPoint2=self.point(5, 1, 4), GetRadius=.001, IsCircle=1)
        self.sketch.GetSketchSegments = (self.line, self.circle, self.other)
        for name, fake in (("_native_windows", lambda: True), ("_configuration", lambda doc: "Default"),
                           ("_running_command", lambda app: {"ui_active": False}),
                           ("_health", lambda *a, **kw: None), ("_dispatch", lambda o: o),
                           ("_variant", lambda t, members: members), ("inspect_sketch_windows", self.inspect)):
            mock = patch.object(host, name, fake)
            mock.start()
            self.addCleanup(mock.stop)

    def point(self, x, y, i):
        return NS(X=x/1000, Y=y/1000, Z=0., GetID=(0, i), GetSketch=self.sketch)

    def inspect(self, native_index, **kwargs):
        for i, obj in enumerate(self.sketch.GetSketchSegments):
            item = host._segment(obj, i)
            item["references"] = (dict(start="a", end="b", segment=B) if not i else
                                  dict(center=A if i == 1 else C, segment=str(i)))
            native_index[(obj.GetType, *obj.GetID)] = item
        return dict(ok=True, editing=False, sketch=dict(absorbed=False), model_to_sketch_transform=FRAME)

    def enter(self):
        self.manager.ActiveSketch = self.sketch
        self.selection.clear()

    def exit(self, update):
        self.manager.ActiveSketch = None

    def add(self, pair, kind):
        self.assertEqual(kind, 9)
        self.assertIs(pair[0], self.circle.GetCenterPoint2)
        self.assertIs(pair[1], self.line)
        rel = NS(GetRelationType=kind, GetEntitiesCount=2, Suppressed=False,
                 GetEntitiesType=[3, 2], GetDefinitionEntities2=list(reversed(pair)))
        self.graph.append(rel)
        return rel

    def remove(self, relation):
        self.graph.remove(relation)
        return True

    def rebuild(self):
        self.rebuilds += 1
        self.doc.GetUpdateStamp += 1
        return True

    def invoke(self, mode):
        return host.constrain(self.app, self.doc, self.feature, ("test", "d-abc123", "s-abc123", self.doc.GetUpdateStamp),
                              dict(sketch_id="s-abc123", mode=mode, relation="coincident", element_ids=[A, B]),
                              lambda: None)

    def test_add_verify_duplicate_remove(self):
        for mode in ("add", "verify", "add", "remove"):
            r = self.invoke(mode)
            if mode == "add" and not r["ok"]:
                self.assertIn("duplicate", r["error"]["message"])
                self.assertFalse(r["may_have_changed"])
            else:
                self.assertTrue(r["ok"], r)
        self.assertEqual(self.rebuilds, 2)
        self.assertFalse(self.graph)
        self.sketch.RelationManager.AddRelation.assert_called_once()
        self.sketch.RelationManager.DeleteRelation.assert_called_once()

    def test_non_target_change_after_rebuild(self):
        def drift():
            self.other.GetRadius = .002
            return self.rebuild()
        self.doc.EditRebuild3 = drift
        r = self.invoke("add")
        self.assertIn("geometry", r["error"]["message"])
        self.assertTrue(r["attempted"] and r["may_have_changed"])

    def test_first_error_and_foreign_selection_cleanup(self):
        def fail(*args):
            self.selection.append(object())
            raise RuntimeError("native refusal")
        self.sketch.RelationManager.AddRelation.side_effect = fail
        r = self.invoke("add")
        self.assertEqual(r["error"]["message"], "native refusal")
        self.assertTrue(r["cleanup_errors"] and r["attempted"] and r["may_have_changed"])
        self.assertEqual(len(self.selection), 1)
        self.doc.ClearSelection2.assert_not_called()
        self.assertEqual(self.rebuilds, 0)

    def distance(self, mismatch=None):
        driver = object()
        display = NS(GetDimension2=lambda i: driver, Type2=11)
        other = NS(GetDimension2=lambda i: object(), Type2=11)
        selection = self.doc.SelectionManager
        selection.GetSelectedObjectType3 = lambda i, mark: (
            9 if self.selection[i-1] is self.feature else
            14 if any(self.selection[i-1] is obj for obj in (other, display)) else 11)
        a, b = self.circle.GetCenterPoint2, self.other.GetCenterPoint2
        a.Select4 = lambda *args: self.selection.append(a) is None
        b.Select4 = lambda *args: self.selection.append(b) is None

        def add(*xyz):
            self.assertEqual(self.selection, [a, b])
            self.graph.append(NS(GetRelationType=1, Suppressed=False, GetEntitiesCount=2,
                GetEntitiesType=[2, 2], GetDefinitionEntities2=[b, a], GetDisplayDimension=display))
            self.selection[:] = [display]
            if mismatch == "other":
                self.selection[:] = [other]
            elif mismatch == "mark":
                selection.GetSelectedObjectMark = lambda i: 2
            elif mismatch == "asymmetric":
                selection.GetSelectedObject6 = lambda i, mark: display if mark else other
            elif mismatch == "points":
                self.selection[:] = [a, b]
            return display

        def length(app, doc, feature, selected, role, config, readonly):
            self.assertEqual(role, "center_x")
            return dict(value=5., native_name="D1"), selected.GetDimension2(0)

        def deselect(manager):
            if mismatch == "failed":
                return 0
            self.selection.pop(0)
            return 1

        self.app.GetUserPreferenceToggle = lambda i: False
        self.doc.AddHorizontalDimension2 = Mock(side_effect=add)
        with patch.object(host, "_length", side_effect=length), patch.object(host, "_annotation_location",
                return_value=(0., 0., 0.)), patch.object(host, "_deselect_segment", side_effect=deselect) as release:
            r = host.constrain(self.app, self.doc, self.feature, ("test", "d-abc123", "s-abc123", 12),
                               dict(P, element_ids=[A, C], distance_mm=5.), lambda: None)
        self.doc.AddHorizontalDimension2.assert_called_once()
        self.doc.ClearSelection2.assert_not_called()
        return r, release

    def test_owned_driver_selection(self):
        r, release = self.distance()
        self.assertTrue(r["ok"], r)
        self.assertEqual((r["selection_counts"], r["selection_types"], r["deselect_status"]), ([1, 1], [14], [1]))
        release.assert_called_once()
        self.assertFalse(self.selection)

    def test_owned_point_selections(self):
        r, release = self.distance("points")
        self.assertTrue(r["ok"], r)
        self.assertEqual(release.call_count, 2)
        self.assertFalse(self.selection)

    def test_wrong_driver_mark_or_view(self):
        for issue in ("other", "mark", "asymmetric", "failed"):
            with self.subTest(issue=issue):
                self.graph.clear()
                self.manager.ActiveSketch = None
                self.selection.clear()
                self.doc.SelectionManager.GetSelectedObjectMark = lambda i: 0
                self.doc.SelectionManager.GetSelectedObject6 = lambda i, mark: self.selection[i-1]
                r, release = self.distance(issue)
                self.assertFalse(r["ok"])
                self.assertTrue(r["cleanup_errors"] and r["attempted"] and self.selection)
                self.assertEqual(release.call_count, int(issue == "failed"))
                self.assertEqual(self.rebuilds, 0)

    def same_stamp(self, outcome):
        def ordinary():
            if outcome == "ordinary-drift":
                self.other.GetRadius = .003
            return True

        def force(app, doc, *, stamp, check, operation, result):
            self.assertEqual(stamp, 12)
            check()
            result.update(force_rebuild_attempted=True, force_rebuilt=True, ordinary_update_stamp=stamp)
            if outcome != "still-stale":
                self.rebuild()
            if outcome == "drift":
                self.other.GetRadius = .003

        self.doc.EditRebuild3 = ordinary
        with patch.object(host, "force_verified_edit", side_effect=force) as full:
            r = self.invoke("add")
        self.sketch.RelationManager.AddRelation.assert_called_once()
        self.assertEqual(full.call_count, int(outcome != "ordinary-drift"))
        return r

    def test_same_stamp_forces_once(self):
        r = self.same_stamp("ok")
        self.assertTrue(r["ok"] and r["force_rebuilt"], r)

    def test_drift_blocks_force(self):
        self.assertFalse(self.same_stamp("ordinary-drift")["ok"])

    def test_drift_after_force(self):
        self.assertFalse(self.same_stamp("drift")["ok"])

    def test_still_stale_after_force(self):
        self.assertFalse(self.same_stamp("still-stale")["ok"])

    def test_wrong_membership_fails_even_with_valid_return(self):
        def forged(*args):
            rel = self.add(*args)
            rel.GetDefinitionEntities2[-1] = self.other.GetCenterPoint2
            return rel
        self.sketch.RelationManager.AddRelation.side_effect = forged
        r = self.invoke("add")
        self.assertIn("wrong native relation", r["error"]["message"])
        self.assertEqual(self.rebuilds, 0)
        self.assertTrue(r["attempted"])
        self.assertIsNone(self.manager.ActiveSketch)


class StageTests(unittest.TestCase):
    def test_seed_unchanged_stamp_requires_bound_readback(self):
        from scripts.ci.verify_constraints_130 import check_seed, seed_state, sheet

        ctx = dict(document_id="d-abc123", expected_update_stamp=140)
        state = dict(document_id=ctx["document_id"], path="", type=1, active=True, modified=True, update_stamp=140)
        sid = "s-123abc"
        for plane, args in (("front", (-1, -4, 10, [(3, 0), (10, 3), (17, 6)])), ("top", (3, -5, 5, [])),
                            ("front", None)):
            circle = args is None
            action = "sketch.circle" if circle else "sketch.loops"
            created = dict(action=action, document=state, editing=False, plane=plane, sketch={"sketch_id": sid})
            if circle:
                rows = [dict(construction=False, geometry=dict(complete_circle=True, radius_mm=1.,
                                                               center_mm=pt(-4, 1)))]
            else:
                created["geometry_verification"] = dict(passed=True, native_closed=True)
                loop = sheet(*args)
                points = [loop["start_mm"]] + [item["end_mm"] for item in loop["segments"]]
                rows = [dict(construction=False, geometry=dict(kind="line", start_mm=a, end_mm=b))
                        for a, b in zip(points, points[1:])]
                rows.extend(dict(construction=False, geometry=dict(kind="arc", complete_circle=True, **hole))
                            for hole in loop.get("holes", []))
                with self.assertRaises(RuntimeError):
                    seed_state(dict(created, geometry_verification=dict(passed=False)), ctx, action, plane)
            self.assertEqual(seed_state(created, ctx, action, plane), (sid, 140))
            self.assertEqual(seed_state(dict(created, document=dict(state, update_stamp=143)), ctx,
                                        action, plane), (sid, 143))
            data = dict(document=state, segments=rows, segment_count=len(rows), geometry_complete=True,
                        editing=False, sketch={"sketch_id": sid})
            check_seed(data, ctx, sid, plane, circle)
            for diff in (dict(update_stamp=139), dict(document_id="d-123abc"), dict(active=False),
                         dict(modified=False), dict(path="wrong.SLDPRT")):
                with self.assertRaises(RuntimeError):
                    seed_state(dict(created, document=dict(state, **diff)), ctx, action, plane)
                with self.assertRaises(RuntimeError):
                    check_seed(dict(data, document=dict(state, **diff)), ctx, sid, plane, circle)
            for diff in (dict(geometry_complete=False), dict(sketch={"sketch_id": "s-aaa111"}),
                         dict(segment_count=0), dict(document=dict(state, update_stamp=141)), dict(editing=True)):
                with self.assertRaises(RuntimeError):
                    check_seed(dict(data, **diff), ctx, sid, plane, circle)
            rows[-1]["construction"] = True
            with self.assertRaises(RuntimeError):
                check_seed(data, ctx, sid, plane, circle)
            with self.assertRaises(RuntimeError):
                seed_state(dict(created, action="sketch.constrain"), ctx, "sketch.constrain", plane)

    def test_native_stage_geometry(self):
        from scripts.ci.verify_constraints_130 import geometry, sheet
        from swcli.sketch_loops import validate_sketch_loops
        for plane, args in (("front", (-1, -4, 10, [(3, 0), (10, 3), (17, 6)])), ("top", (3, -5, 5, []))):
            loop = sheet(*args)
            validate_operation_request("sketch.loops", dict(plane=plane, loops=[loop]), **CTX)
            points = [loop["start_mm"]] + [item["end_mm"] for item in loop["segments"]]
            rows = [dict(construction=False, geometry=dict(kind="line", start_mm=b, end_mm=a))
                    for a, b in zip(points, points[1:])]
            rows.extend(dict(construction=False, geometry=dict(kind="arc", complete_circle=True, **hole))
                        for hole in loop.get("holes", []))
            self.assertEqual(validate_sketch_loops([loop]).segment_count, len(rows))
            geometry(rows[::-1], False)
            rows[-1]["construction"] = True
            with self.assertRaises(RuntimeError):
                geometry(rows, False)

    def test_published_conditions(self):
        from jsonschema import Draft202012Validator
        from swcli.operation_schemas import OPERATION_SCHEMAS
        schema = Draft202012Validator(OPERATION_SCHEMAS[OP])
        self.assertTrue(schema.is_valid(P))
        for change in (dict(relation="pierce"), dict(mode="remove"), dict(guide_sketch_id="s-123abc"),
                       dict(element_ids=[A, B, C]), dict(relation="coincident")):
            self.assertFalse(schema.is_valid(dict(P, **change)))

    def test_failure_preserves_partial_write_and_checks_target(self):
        r = dict(receipt(), ok=False, cleanup_errors=["exit sketch"], error=dict(type="Error", message="first"))
        reply = dict(envelope(r), success=False, error=dict(code="Error", message="first"))
        request = dict(operation=OP, request_id="link-1", parameters=P, session_id="test", **CTX)
        validate_reply(OP, reply, request)
        r["document"]["document_id"] = "d-abc124"
        with self.assertRaises(ValueError):
            validate_reply(OP, reply, request)
