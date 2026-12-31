"""Windows combo orchestration and cap topology controls without CAD."""
import math
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swcli.hosts import windows_combo_pattern as combo
from swcli.radial_pattern import CREATE, FLAGS, VERIFY


class Caps(unittest.TestCase):
    def setUp(self):
        self.app = NS(IsSame=lambda first, second: int(first is second))
        self.origin = [0., 0., 0.]
        self.direction = [0., -1., 0.]
        self.radius = 5.
        self.stock()
        mocks = patch.multiple(combo, _geometry=self.geometry,
                               observe_edge_geometry=lambda edge: dict(center_mm=edge.center_mm),
                               _circle=lambda row: dict(row, radius_mm=self.radius, axis_direction=self.direction))
        mocks.start()
        self.addCleanup(mocks.stop)

    def stock(self, cut_walls=4):
        self.faces = [NS() for _ in range(7+cut_walls)]
        self.groups = [{3, 4, 5, 6}, set(range(7, 7+cut_walls))]
        for sign, cap in zip((-1, 1), self.faces[1:3]):
            cap.origin = [0., -sign*15., 0.]
            cap.normal = [0., -sign, 0.]
            loops = []
            for neighbors in ([0], *[sorted(group) for group in self.groups]):
                edges = [NS(GetTwoAdjacentFaces2=[self.faces[i], cap], center_mm=cap.origin,
                            GetCurve=NS(IsLine=i != 0)) for i in neighbors]
                loops.append(NS(IsOuter=len(edges) == 1, GetEdges=edges, GetEdgeCount=len(edges)))
            cap.GetLoops = loops[::-1]
            cap.GetLoopCount = len(loops)
        self.target = NS(faces=self.faces)

    def geometry(self, face):
        if face is self.faces[0]:
            return dict(area_mm2=math.tau*self.radius*30, surface_geometry={"cylinder": dict(
                axis_direction=self.direction, radius_mm=self.radius, axis_point_mm=self.origin)})
        return dict(surface_geometry={"plane": dict(point_mm=face.origin, outward_normal=face.normal)})

    def observe(self):
        return combo._cylinder(self.app, self.target, self.faces[0], self.groups, self.origin,
                              self.direction, self.radius)

    def test_complete_caps_with_two_independent_opening_loops(self):
        for walls in range(3, 7):
            with self.subTest(walls=walls):
                self.stock(walls)
                self.assertEqual(self.observe(), (-15, 15))

    def test_mixed_quad_slot_stays_valid_but_nonpolygons_cannot_use_variable_wall_count(self):
        for walls in range(3, 7):
            with self.subTest(walls=walls):
                self.stock(walls)
                for face in self.faces[1:3]:
                    for edge in face.GetLoops[0].GetEdges[:2]:
                        edge.GetCurve.IsLine = False
                if walls == 4:
                    self.assertEqual(self.observe(), (-15, 15))
                else:
                    with self.assertRaisesRegex(ValueError, "polygonal cap opening"):
                        self.observe()

    def test_interchanged_wall_applies_to_neither_group(self):
        first, second, _ = self.faces[1].GetLoops
        first.GetEdges[0], second.GetEdges[0] = second.GetEdges[0], first.GetEdges[0]
        with self.assertRaisesRegex(ValueError, "bind its walls"):
            self.observe()

    def test_missing_rim_reference_and_extra_target_face_fail_closed(self):
        outer = self.faces[1].GetLoops[-1].GetEdges[0]
        outer.GetTwoAdjacentFaces2[0] = self.faces[3]
        with self.assertRaisesRegex(ValueError, "perimeter does not join"):
            self.observe()
        self.faces.append(NS())
        with self.assertRaisesRegex(ValueError, "not one cylindrical stock"):
            self.observe()

    def test_opening_point_must_be_void_on_assigned_wall(self):
        config = dict(axis_origin_mm=self.origin, axis_direction=self.direction, axis_radius_mm=self.radius,
                      opening_points_mm=[[1., 0., 0.], [3., 0., 0.]], wall_tolerance_mm=.01)
        instance = dict(instance=0, walls=[dict(face_index=i) for i in range(3, 11)])
        rows = [dict(face_index=3+4*i, distance_mm=.2, normal_projection_mm=.2, input_mm=p)
                for i, p in enumerate(config["opening_points_mm"])]
        with patch.object(combo, "sample_faces", return_value=rows):
            self.assertEqual(len(combo._openings(self.target, instance, config, (-15, 15), 4)), 2)
            rows[0]["normal_projection_mm"] = -.2
            with self.assertRaisesRegex(ValueError, "obstructed"):
                combo._openings(self.target, instance, config, (-15, 15), 4)

    def test_opening_witness_can_bind_last_wall_of_a_six_wall_cut(self):
        self.stock(6)
        config = dict(axis_origin_mm=self.origin, axis_direction=self.direction, axis_radius_mm=self.radius,
                      opening_points_mm=[[1., 0., 0.], [3., 0., 0.]], wall_tolerance_mm=.01)
        instance = dict(instance=0, walls=[dict(face_index=i) for i in range(3, 13)])
        samples = [dict(face_index=index, distance_mm=.2, normal_projection_mm=.2, input_mm=p)
                   for index, p in zip((3, 12), config["opening_points_mm"])]
        with patch.object(combo, "sample_faces", return_value=samples):
            self.assertEqual(len(combo._openings(self.target, instance, config, (-15, 15), 4)), 2)


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.state = dict(update_stamp=10, modified=False)
        self.selection = NS(GetSelectedObjectCount2=lambda _: 0)
        self.body = object()
        self.axis = NS(GetBody=self.body)
        self.doc = NS(Extension=object())
        self.app = NS(IsSame=lambda a, b: int(a is b))
        self.target = NS(body=self.body, faces=())
        self.pattern = object()
        self.seeds = [object(), object()]
        self.ctx = NS(app=self.app, entry=NS(document=self.doc), operation=CREATE,
                      documents=NS(register_feature=Mock(return_value="f-000001")))
        self.values = dict(total_instances=4, combo=dict(
            axis_origin_mm=[0., 0., 0.], axis_direction=[0., -1., 0.], axis_radius_mm=5.,
            expected_after_volume_mm3=960.))
        self.result = dict(action=CREATE, mutation=dict.fromkeys(FLAGS, False), cleanup_errors=[])
        self.checked = []
        self.inspect = Mock(side_effect=self.observe)
        self.clearance = Mock(side_effect=self.clear)
        self.create = Mock(side_effect=self.write)
        self.definition = Mock(side_effect=self.read_pattern)
        self.loft_access = Mock(side_effect=self.scope)
        self.mass = Mock(side_effect=lambda row: dict(volume_mm3=row.volume))
        for mocks in (patch.multiple(combo, _sources=Mock(), _inspect=self.inspect, _mass=self.mass,
                                     _loft_scope=self.loft_access, prove_clearance=self.clearance,
                                     observe_census=Mock(return_value=[self.target]), confirm_census=Mock(),
                                     resolve_verified_reference=Mock(return_value=self.axis)),
                      patch.multiple(combo.radial, _create=self.create, _definition=self.definition,
                                     _healthy=Mock(return_value=dict(healthy=True)))):
            mocks.start()
            self.addCleanup(mocks.stop)

    def guard(self, strict):
        if strict:
            self.assertEqual(self.state["update_stamp"], 10)
        return self.state.copy()

    def observe(self, app, doc, seeds, feature, axis, values):
        self.checked.append("inspect")
        self.assertIs(axis, self.axis)
        measured = NS(body=self.body, faces=(), volume=990. if feature is None else 960.)
        return dict(instances=[dict(walls=[])], control_bodies=[]), measured, [], [measured], [[], []], 1000.

    def clear(self, *_, radius_mm):
        self.checked.append("clearance")
        self.assertEqual(radius_mm, 5.)
        return dict(method="native-trimmed-face-extrema", checked_pairs=28, minimum_gap_mm=.3)

    def scope(self, *args):
        self.checked.append("scope")
        self.assertEqual(args[-1], self.state)
        self.state["update_stamp"] += 2
        return self.state.copy()

    def write(self, *args):
        self.checked.append("write")
        args[-1](True)
        self.state.update(update_stamp=self.state["update_stamp"]+2, modified=True)
        self.result.update(rebuilt=True)
        self.result["mutation"].update(attempted=True, creation_returned=True)
        return self.pattern

    def read_pattern(self, *args):
        self.checked.append("verify-pattern")
        self.assertEqual(args[2], self.pattern)
        self.state["update_stamp"] += 2

    def run_combo(self, pattern=None):
        return combo.run(self.ctx, self.values, self.result, self.guard, self.selection,
                         self.seeds, pattern, self.axis, b"ref")

    def test_create_checks_all_pairs_before_selection_and_rechecks_loft_scope(self):
        final = self.run_combo()
        self.assertEqual(self.checked, ["inspect", "clearance", "scope", "inspect", "clearance", "write",
                                        "verify-pattern", "scope", "inspect"])
        self.assertEqual(self.result["before_volume_mm3"], 990.)
        self.assertEqual(self.result["after_volume_mm3"], 960.)
        self.assertEqual(self.result["verification"]["clearance"]["checked_pairs"], 28)
        self.assertEqual(self.result["verification"]["update_stamp"], final["update_stamp"])
        self.create.assert_called_once()
        self.ctx.documents.register_feature.assert_called_once_with(self.ctx.entry, self.pattern)

    def test_verify_reads_scope_without_creating_or_marking_the_document(self):
        self.ctx.operation = VERIFY
        self.run_combo(self.pattern)
        self.assertEqual(self.checked, ["inspect", "clearance", "verify-pattern", "scope", "inspect"])
        self.assertFalse(self.result["rebuilt"])
        self.assertFalse(self.state["modified"])
        self.create.assert_not_called()

    def test_bad_clearance_and_inconsistent_volume_never_select_or_create(self):
        self.clearance.side_effect = ValueError("overlapping bounding rectangles")
        with self.assertRaisesRegex(ValueError, "overlapping"):
            self.run_combo()
        self.values["combo"]["expected_after_volume_mm3"] = 959.
        with self.assertRaisesRegex(ValueError, "target volume differs"):
            self.run_combo()
        self.clearance.assert_called_once()
        self.loft_access.assert_not_called()
        self.create.assert_not_called()
        self.assertFalse(any(self.result["mutation"].values()))

    def test_clearance_is_reproved_after_loft_rollback_before_creation(self):
        self.clearance.side_effect = [dict(checked_pairs=28), ValueError("clearance after release changed")]
        with self.assertRaisesRegex(ValueError, "clearance after release"):
            self.run_combo()
        self.loft_access.assert_called_once()
        self.create.assert_not_called()

    def test_rebind_new_body_only_after_creation(self):
        def rebuilt(*args):
            self.body = self.target.body = self.axis.GetBody = object()
            return self.write(*args)
        self.create.side_effect = rebuilt
        self.run_combo()
        self.create.assert_called_once()

    def test_reject_axis_owner_switch_during_final_scope_access(self):
        def switch(*args):
            if self.state["modified"]:
                self.axis.GetBody = object()
            return self.scope(*args)
        self.loft_access.side_effect = switch
        with self.assertRaisesRegex(RuntimeError, "combo target body"):
            self.run_combo()
        self.create.assert_called_once()

    def test_all_original_control_references_required_after_rebuild(self):
        refs = [object()]
        with patch.object(combo, "capture_census", return_value=refs) as capture, \
             patch.object(combo, "compare_census", side_effect=RuntimeError("missing face")) as compare:
            with self.assertRaisesRegex(RuntimeError, "missing face"):
                self.run_combo()
        capture.assert_called_once()
        compare.assert_called_once_with(self.app, self.doc.Extension, refs, [], bidirectional=True)
        self.create.assert_called_once()
        self.assertNotIn("verification", self.result)

    def test_control_faces_count_against_capacity_before_any_access(self):
        self.values["total_instances"] = 6
        def inspect(*args):
            proof, target, _, census, _, stock = self.observe(*args)
            return proof, target, [NS(faces=(1, 2, 3))], census, [range(4), range(6)], stock
        self.inspect.side_effect = inspect
        with self.assertRaisesRegex(ValueError, "expected=66, limit=64"):
            self.run_combo()
        self.loft_access.assert_not_called()
        self.create.assert_not_called()
        self.assertFalse(any(self.result["mutation"].values()))
