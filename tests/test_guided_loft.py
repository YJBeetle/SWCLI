"""Portable request, native dispatch, selection and exact rollback controls."""
import json
from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import Mock, patch

from swcli.cli import _typed_operation, build_parser
from swcli.daemon.operations import execute_operation
from swcli.guided_loft import OP, validate_reply
from swcli.hosts import windows_guided_sections as sections
from swcli.mcp import DaemonBridge
from swcli.multibody_reference_contracts import SNAPSHOT
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.revolve_geometry import STANDARD_REVOLVE_FRAMES
from swcli.sdk import Client
from test_multibody_references import MultibodyFixture


class Profiles(TestCase):
    def observe(self, vertices):
        def point(x, y):
            return dict(x=x, y=y, z=0)
        lines = [dict(construction=False, geometry=dict(kind="line", start_mm=point(*a), end_mm=point(*b)))
                 for a, b in zip(vertices, vertices[1:]+vertices[:1])]
        return dict(ok=True, geometry_complete=True, editing=False, unit="millimeter",
                    coordinate_system="sketch-local", model_to_sketch_transform=list(STANDARD_REVOLVE_FRAMES["top"]),
                    segments=lines[::-1])

    def test_polygon(self):
        for vertices in ([(0, 0), (3, 0), (1, 2)], [(0, 0), (4, 0), (4, 2), (1, 2)]):
            _, outline = sections.section(self.observe(vertices))
            self.assertTrue(sections._on(outline, (1, 0)))
            self.assertFalse(sections._on(outline, (1, 1)))

    def test_invalid_polygon(self):
        for vertices in ([(0, 0), (3, 0), (1, 0)], [(0, 0), (3, 0), (0, 2), (3, 2)],
                         [(0, 0), (3, 0), (1, 1), (0, 3)], [(0, 0), (0, 0), (1, 2)]):
            with self.assertRaises(ValueError):
                sections.section(self.observe(vertices))

    def test_guides_preserve_cycle_across_angle_wrap_and_reversed_polygon(self):
        layout = [(0, (0, 0, 1)), (1, [(-1, 1), (1, 1), (1, -1), (-1, -1)])]
        tracks = [[(.001, 0, 0), (.001, .001, .001)],
                  [(0, 0, -.001), (.001, .001, -.001)],
                  [(0, 0, .001), (-.001, .001, .001)],
                  [(-.001, 0, 0), (-.001, .001, -.001)]]
        sections._check_guides(layout, tracks)
        sections._check_guides(layout, tracks[:3])
        tracks[2][1], tracks[3][1] = tracks[3][1], tracks[2][1]
        with self.assertRaisesRegex(ValueError, "order changes"):
            sections._check_guides(layout, tracks)
        tracks[3][1] = tracks[1][1]
        with self.assertRaisesRegex(ValueError, "coincident"):
            sections._check_guides(layout, tracks)
        tracks[3].pop()
        with self.assertRaisesRegex(ValueError, "incomplete"):
            sections._check_guides(layout, tracks)

    def test_missing_or_reordered_guide_intersection(self):
        layout = [(y, (0, 0, 1)) for y in (0, 5, 10)]
        curve = Obj(Evaluate2=lambda t, _: [.001, .01*t, 0])
        eq = dict(endpoints_m=[curve.Evaluate2(t, 0) for t in (0, 1)])
        for middle, valid in ((.5, True), (.6, False), (1, False)):
            points = [(curve.Evaluate2(t, 0), t) for t in (0, middle, 1)]
            with patch.object(sections, "_native_guide", return_value=(None, curve, 0, 1)), \
                    patch.object(sections, "_intersect", side_effect=points):
                if valid:
                    self.assertEqual(len(sections.intersections(None, None, eq, layout)), 3)
                else:
                    with self.assertRaises(ValueError):
                        sections.intersections(None, None, eq, layout)


class GuidedLoft(MultibodyFixture):
    def setUp(self):
        super().setUp()
        self.app.ActiveDoc = self.doc
        self.app.RevisionNumber = "33.5.0"
        self.doc.IsOpenedReadOnly = self.doc.IsOpenedViewOnly = False
        self.doc.GetUpdateStamp = lambda: self.stamp
        self.doc.GetSaveFlag = lambda: self.stamp > 12
        self.stamp = 12
        self.selected = []
        self.doc.SelectionManager = Obj(GetSelectedObjectCount2=lambda _: len(self.selected),
                                        GetSelectedObject6=lambda i, _: self.selected[i-1][1],
                                        GetSelectedObjectMark=lambda i: self.selected[i-1][0],
                                        CreateSelectData=Obj)
        self.doc.ClearSelection2 = lambda _: self.selected.clear()
        self.ctx = dict(document_id=self.entry.document_id, expected_update_stamp=12,
                        lease_id=self.registry.active_lease(self.entry)["lease_id"])
        self.plan = dict(configuration="Default", kind="cut", profiles=["A", "B", "C"], guides=["G", "H"],
                         target_reference=self.call(SNAPSHOT)["reference"], target_body_index=0)
        self.target, self.control = self.bodies
        self.bodies.reverse()

        def selectable(obj):
            obj._oleobj_ = object()
            obj.Select2 = lambda append, mark: self.selected.append((getattr(mark, "Mark", mark), obj)) or True
            return obj

        for body in self.bodies:
            selectable(body)
            body.volume = 1.
            body.GetMassProperties = lambda _, b=body: [0., 0., 0., b.volume, 2.] + [0.]*7
        self.target.GetBodyBox = [-1.]*3+[1.]*3
        self.control.GetBodyBox = [4.]*3+[6.]*3
        self.doc.GetBodies2 = lambda k, _: self.bodies if k in (0, -1) else None
        self.profiles = [selectable(Obj(Name=n)) for n in self.plan["profiles"]]
        self.selectable = selectable
        self.guides = [selectable(Obj(Name=n)) for n in self.plan["guides"]]
        self.data = Obj(IsThinFeature=False, FeatureScope=True, AutoSelect=False,
                        GetFeatureScopeBodiesCount=1, FeatureScopeBodies=[self.target],
                        GetProfileCount=3, Profiles=self.profiles, GetGuideCurvesCount=2, GuideCurves=self.guides,
                        AccessSelections=Mock(return_value=True), ReleaseSelectionAccess=Mock(spec=lambda: None, return_value=None))
        self.feature = Obj(Name="new", GetTypeName2="BlendCut", GetDefinition=self.data)
        self.feature.GetFaces = lambda: [Obj(_oleobj_=object(), GetBody=lambda: self.target)]
        self.doc.FeatureByName = lambda _: self.feature
        self.doc.FeatureManager = Obj(InsertCutBlend=Mock(side_effect=self.insert),
                                      InsertProtrusionBlend2=Mock(side_effect=self.insert))
        self.doc.ForceRebuild3 = Mock(return_value=True)
        self.start_patch("windows_guided_loft._native_windows", return_value=True)
        self.start_patch("windows_guided_loft._running_command", return_value=dict(ui_active=False))
        self.start_patch("windows_guided_loft.sources", return_value=(self.profiles, self.guides, [[0., 0., 0.]]))
        self.start_patch("windows_guided_loft._inspect", side_effect=lambda *_: dict(update_stamp=self.stamp))
        self.start_patch("windows_guided_loft._null_dispatch", return_value=None)

    def insert(self, *args):
        self.stamp += 1
        if self.bodies:
            self.assertEqual(self.selected[-1], (8, self.target))
            self.assertEqual(args[-2:], (True, False))
            self.target.volume -= .1
        else:
            self.bodies.append(self.target)
            self.feature.GetTypeName2 = "Blend"
        return self.feature

    def execute(self, **updates):
        result = execute_operation(self.app, OP, dict(self.plan, **updates), documents=self.registry,
                                   session_id="writer", **self.ctx)
        validate_operation_result(OP, result)
        return result

    def replacement(self, *, mark=0, kind=22, item=None):
        self.feature._oleobj_ = object()
        manager = self.doc.SelectionManager
        manager.GetSelectedObjectCount2 = lambda m: sum(1 for k, _ in self.selected if m in (-1, k))
        manager.GetSelectedObjectType3 = lambda i, m: kind
        self.doc.ClearSelection2 = Mock(side_effect=lambda _: self.selected.clear())

        def insert(*args):
            feature = self.insert(*args)
            self.selected[:] = [(mark, feature if item is None else item)]
            return feature

        self.doc.FeatureManager.InsertProtrusionBlend2.side_effect = insert
        self.doc.FeatureManager.InsertCutBlend.side_effect = insert

    def test_boss_replaces_inputs_with_returned_feature(self):
        self.replacement()
        result = self.execute_empty_boss()
        self.assertTrue(result["ok"], result)
        self.doc.ClearSelection2.assert_called_once_with(True)
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_cut_replaces_inputs_but_scope_still_checked(self):
        self.replacement()
        self.data.FeatureScopeBodies = [self.control]
        result = self.execute()
        self.assertIn("scope does not bind", result["error"]["message"])
        self.assertTrue(result["rebuilt"] and result["released"])
        self.doc.ClearSelection2.assert_called_once_with(True)

    def rejected_replacement(self, reason):
        result = self.execute()
        self.assertFalse(result["ok"])
        self.assertTrue(result["creation_returned"] and result["may_have_changed"])
        self.assertEqual(result["stage"], "post-selection")
        self.assertIn(reason, result["error"]["message"])
        self.doc.ClearSelection2.assert_not_called()
        self.doc.FeatureManager.InsertCutBlend.assert_called_once()
        self.doc.ForceRebuild3.assert_not_called()
        self.data.AccessSelections.assert_not_called()

    def test_same_name_different_feature_preserved(self):
        self.replacement(item=Obj(Name="new", GetTypeName2="BlendCut", _oleobj_=object()))
        self.rejected_replacement("IsSame=(0, 0)")

    def test_wrong_mark_preserved(self):
        self.replacement(mark=1)
        self.rejected_replacement("count=1, input_count=6, marks=[1], types=[22]")

    def test_wrong_type_preserved(self):
        self.replacement(kind=2)
        self.rejected_replacement("types=[2]")

    def test_asymmetric_new_feature_preserved(self):
        proxy = Obj(_oleobj_=object())
        self.replacement(item=proxy)
        self.app.IsSame = lambda a, b: int(a is b or (a is proxy and b is self.feature))
        self.rejected_replacement("IsSame=(1, 0)")

    def test_unsupported_feature_identity_preserved(self):
        proxy = Obj(_oleobj_=object())
        self.replacement(item=proxy)
        self.app.IsSame = lambda a, b: 2 if a is proxy or b is proxy else int(a is b)
        self.rejected_replacement("IsSame=(2, 2)")

    def test_changed_while_rechecking_preserved(self):
        self.replacement()
        calls = []
        other = Obj(_oleobj_=object())

        def fetch(index, mark):
            if not self.selected[0][0]:
                calls.append(mark)
                if len(calls) == 4:
                    self.selected[:] = [(0, other)]
            return self.selected[index-1][1]

        self.doc.SelectionManager.GetSelectedObject6 = fetch
        self.rejected_replacement("at mark=0, IsSame=(0, 0)")
        self.assertEqual(calls, [-1, 0, -1, 0])
        self.assertIs(self.selected[0][1], other)

    def test_stale_prefix_not_cleared_after_create(self):
        self.replacement()
        def insert(*args):
            created = self.insert(*args)
            del self.selected[2:]
            return created
        self.doc.FeatureManager.InsertCutBlend.side_effect = insert
        self.rejected_replacement("count=2, input_count=6")

    def test_clear_failure_not_retried(self):
        self.replacement()
        self.doc.ClearSelection2.side_effect = RuntimeError("native clear failed")
        result = self.execute()
        self.assertIn("native clear failed", result["error"]["message"])
        self.doc.ClearSelection2.assert_called_once()
        self.doc.ForceRebuild3.assert_not_called()

    def replace_target(self, *, resolve=True):
        old = self.target
        new = Obj(_oleobj_=object(), GetMassProperties=old.GetMassProperties)
        self.bodies[1] = self.target = new
        self.data.FeatureScopeBodies = [new]
        if resolve:
            self.objects[old.reference] = new
        return True

    def test_rebound_target_and_reordered_controls(self):
        def rebuild(_):
            self.replace_target()
            self.control.faces.reverse()
            self.control.edges.reverse()
            self.bodies.reverse()
            return True
        self.doc.ForceRebuild3.side_effect = rebuild
        result = self.execute()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["target_identity"], [
            dict(phase=phase, direct=[-1, 1], order=[0, 1], cut_faces=1, control_faces=[2], control_edges=[2])
            for phase in ("rebuilt", "released")])
        self.data.ReleaseSelectionAccess.assert_called_once()
        self.doc.FeatureManager.InsertCutBlend.assert_called_once()

    def test_unresolved_target_does_not_use_remaining_body(self):
        self.doc.ForceRebuild3.side_effect = lambda _: self.replace_target(resolve=False)
        result = self.execute()
        self.assertIn("incomplete solid binding", result["error"]["message"])
        self.assertTrue(result["rebuilt"])
        self.data.AccessSelections.assert_not_called()

    def test_stale_target_and_failed_native_resolution(self):
        def rebuild(_):
            self.replace_target()
            self.compare_resolution.side_effect = lambda extension, key: (self.objects[key], 2)
            return True
        self.doc.ForceRebuild3.side_effect = rebuild
        result = self.execute()
        self.assertIn("persistent binding failed", result["error"]["message"])
        self.data.AccessSelections.assert_not_called()

    def test_body_reference_contradiction(self):
        def rebuild(_):
            self.objects[self.control.reference] = self.target
            self.objects[self.target.reference] = self.control
            return True
        self.doc.ForceRebuild3.side_effect = rebuild
        result = self.execute()
        self.assertIn("contradictory solid binding", result["error"]["message"])
        self.assertTrue(result["may_have_changed"])

    def test_duplicate_body_reference(self):
        def rebuild(_):
            self.objects[self.control.reference] = self.target
            return True
        self.doc.ForceRebuild3.side_effect = rebuild
        result = self.execute()
        self.assertIn("duplicate solid order", result["error"]["message"])
        self.data.AccessSelections.assert_not_called()

    def test_control_topology_swap_with_same_counts_and_mass(self):
        def rebuild(_):
            self.control.edges[0] = self.native_object("other-edge", GetBody=lambda: self.control)
            return True
        self.doc.ForceRebuild3.side_effect = rebuild
        result = self.execute()
        self.assertIn("control[1]", result["error"]["message"])
        self.data.AccessSelections.assert_not_called()

    def test_control_topology_change_during_release(self):
        def release():
            self.control.faces[0] = self.native_object("other-face", GetBody=lambda: self.control)
        self.data.ReleaseSelectionAccess.side_effect = release
        result = self.execute()
        self.assertIn("released control[1]", result["error"]["message"])
        self.assertTrue(result["released"])
        self.assertEqual(len(result["target_identity"]), 1)

    def test_cut_face_outside_target(self):
        self.feature.GetFaces = lambda: [Obj(_oleobj_=object(), GetBody=lambda: self.control)]
        result = self.execute()
        self.assertIn("cut face[0]", result["error"]["message"])
        self.data.AccessSelections.assert_not_called()

    def test_unsupported_direct_identity_not_rebound(self):
        def rebuild(_):
            old = self.target
            self.replace_target()
            self.app.IsSame = lambda a, b: 2 if a is old or b is old else int(a is b)
            return True
        self.doc.ForceRebuild3.side_effect = rebuild
        result = self.execute()
        self.assertIn("IsSame=(2, 2)", result["error"]["message"])
        self.data.AccessSelections.assert_not_called()

    def test_malformed_identity_evidence(self):
        result = self.execute()
        rebuilt, released = result["target_identity"]
        for invalid in ([rebuilt], [released, rebuilt], [rebuilt, dict(released, direct=[1, 1])],
                        [rebuilt, dict(released, order=[0, 0])], [rebuilt, dict(released, control_faces=[])],
                        [rebuilt, dict(released, cut_faces=5)]):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(result, target_identity=invalid))
        forged = dict(result, target_identity=[dict(row, control_edges=[4]) for row in (rebuilt, released)])
        validate_operation_result(OP, forged)
        with self.assertRaisesRegex(ValueError, "wrong loft control topology"):
            validate_reply(OP, dict(api_version="swcli/v1", success=True, request_id="id", duration_ms=1,
                                    result=forged),
                           dict(request_id="id", session_id="writer", parameters=self.plan, **self.ctx))

    def extra_guides(self, *names):
        self.guides.extend(self.selectable(Obj(Name=name)) for name in names)
        self.plan["guides"].extend(names)
        self.data.GetGuideCurvesCount = len(self.guides)
        validate_operation_request(OP, self.plan, **self.ctx)

    def test_three_guide_boss(self):
        self.extra_guides("I")
        result = self.execute_empty_boss()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["guides"], ["G", "H", "I"])

    def test_four_guide_cut_transport(self):
        self.extra_guides("I", "J")
        self.check_cut_transport()

    def test_fourth_guide_native_reordering_fails_after_one_write(self):
        self.extra_guides("I", "J")
        self.data.GuideCurves = self.guides[:2] + self.guides[2:][::-1]
        result = self.execute()
        self.assertFalse(result["ok"])
        self.assertTrue(result["may_have_changed"] and result["released"])
        self.doc.FeatureManager.InsertCutBlend.assert_called_once()

    def test_exact_cut_transport(self):
        self.check_cut_transport()

    def check_cut_transport(self):
        result = self.execute()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["controls_verified"], 1)
        self.data.ReleaseSelectionAccess.assert_called_once()
        self.doc.FeatureManager.InsertCutBlend.assert_called_once()
        self.assertFalse(self.selected)
        argv = ["feature", "guided-loft", "--plan", json.dumps(self.plan), "--document", self.ctx["document_id"],
                "--if-update-stamp", "12", "--lease", self.ctx["lease_id"]]
        self.assertEqual(_typed_operation(build_parser().parse_args(argv)), (OP, self.plan, False, *self.ctx.values()))
        request = dict(request_id="id", session_id="writer", parameters=self.plan, **self.ctx)
        response = dict(api_version="swcli/v1", success=True, request_id="id", duration_ms=1, result=result)
        validate_reply(OP, response, request)
        with patch("swcli.mcp.call_daemon", return_value=response):
            got = DaemonBridge(session_id="writer").call(
                "execute", dict(operation=OP, parameters=self.plan, request_id="id", **self.ctx))
            self.assertTrue(got["success"], got)
        client = Client()
        with patch.object(client, "_execute") as execute:
            client.feature.guided_loft(**self.plan, **self.ctx)
        execute.assert_called_once_with(OP, self.plan, request_id=None, **self.ctx)
        for changes in (dict(profiles=["B", "A", "C"]), dict(target_body_index=1), dict(guides=list(reversed(self.plan["guides"])))):
            with self.assertRaises(ValueError):
                validate_reply(OP, dict(response, result=dict(result, **changes)), request)
        for changes in (dict(released=False), dict(stamp_after=12), dict(controls_verified=5)):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(result, **changes))

    def execute_empty_boss(self):
        self.bodies.clear()
        self.plan.pop("target_reference")
        self.plan.pop("target_body_index")
        return self.execute(kind="boss")

    def test_empty_boss(self):
        result = self.execute_empty_boss()
        self.assertTrue(result["ok"], result)
        self.doc.FeatureManager.InsertProtrusionBlend2.assert_called_once()

    def test_sole_target_never_falls_back_to_body_zero(self):
        self.plan.pop("target_reference")
        self.assertFalse(self.execute()["attempted"])
        self.bodies.remove(self.control)
        result = self.execute()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["controls_verified"], 0)
        self.assertNotIn("target_reference_sha256", result)

    def test_control_changed(self):
        def rebuild(_):
            self.control.volume += .01
            return True
        self.doc.ForceRebuild3.side_effect = rebuild
        result = self.execute()
        self.assertFalse(result["ok"])
        self.assertIn("non-target", result["error"]["message"])
        self.assertTrue(result["may_have_changed"])

    def test_wrong_scope_before(self):
        result = self.execute(target_body_index=1)
        self.assertFalse(result["attempted"])
        self.assertFalse(result["may_have_changed"])
        self.doc.FeatureManager.InsertCutBlend.assert_not_called()

    def test_stale_and_invalid(self):
        for changes in (dict(kind="boss"), dict(profiles=["A", "G"]), dict(guides=["H", "H"]),
                        dict(guides=list("GHIJK")), dict(profiles=["A"]), dict(target_body_index=2), dict(configuration="Other")):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, dict(self.plan, **changes), **self.ctx)
        with self.assertRaises(ValueError):
            validate_operation_request(OP, self.plan, **dict(self.ctx, expected_update_stamp=13))

    def test_foreign_selection(self):
        self.selected.append((1, self.target))
        self.assertFalse(self.execute()["attempted"])
        self.assertEqual(len(self.selected), 1)

    def test_wrong_scope_after(self):
        self.data.FeatureScopeBodies = [self.control]
        result = self.execute()
        self.assertFalse(result["ok"])
        self.assertTrue(result["may_have_changed"])
        self.assertTrue(result["released"])
        self.doc.FeatureManager.InsertCutBlend.assert_called_once()

    def test_bad_order_and_cleanup_failure(self):
        self.data.GuideCurves = self.guides[::-1]
        self.data.ReleaseSelectionAccess.side_effect = RuntimeError("release failed")
        result = self.execute()
        self.assertIn("definition differs", result["error"]["message"])
        self.assertIn("release failed", result["cleanup_errors"][0])
        self.assertTrue(result["creation_returned"])

    def test_select_failure_clears_only_verified_prefix(self):
        self.guides[0].Select2 = lambda *_: False
        result = self.execute()
        self.assertFalse(result["attempted"])
        self.assertEqual(result["cleanup_errors"], [])
        self.assertFalse(self.selected)

    def test_foreign_injected_selection_is_not_cleared(self):
        self.guides[0].Select2 = lambda *_: self.selected.append((2, self.target)) or True
        result = self.execute()
        self.assertFalse(result["attempted"])
        self.assertTrue(result["cleanup_errors"])
        self.assertIs(self.selected[-1][1], self.target)

    def test_scope_autoselect_refused(self):
        self.data.AutoSelect = True
        result = self.execute()
        self.assertFalse(result["ok"])
        self.assertIn("unexpected loft scope", result["error"]["message"])
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_null_no_retry(self):
        insert = self.doc.FeatureManager.InsertCutBlend
        insert.side_effect = None
        insert.return_value = None
        result = self.execute()
        self.assertTrue(result["attempted"] and result["may_have_changed"])
        self.assertFalse(result["creation_returned"])
        insert.assert_called_once()
