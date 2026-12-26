"""Offline COM boundary checks for one fresh, multi-contour sketch."""

from copy import copy, deepcopy
import json
import math
from types import SimpleNamespace as NS
import unittest
from unittest import mock

from swcli.hosts import windows_sketch_loops as host
from swcli.hosts.windows_sketch_inspection import inspect_sketch_windows
from swcli.sketch_loops import validate_sketch_loops
from test_sketch_loops import box, disk, half, observations
from test_windows_sketches import Document, Manager, Sketch


def sample():
    return [dict(half(0, 0, 6), holes=[disk(2, 2), disk(-2, 2)]),
            dict(box(20, 0, 8, 8), holes=[disk(24, 4, 2)])]


def point(p):
    return NS(X=p[0] / 1000, Y=p[1] / 1000, Z=0.0)


def segment(sketch, row, index):
    is_circle = "kind" not in row
    obj = NS(_oleobj_=True, GetType=row.get("kind", 1), ConstructionGeometry=False,
             GetSketch=sketch, GetID=(index, index + 1))
    if not is_circle:
        obj.GetStartPoint2 = point(row["start_mm"])
        obj.GetEndPoint2 = point(row["end_mm"])
        obj.GetLength = row["length_mm"] / 1000
    if obj.GetType:
        obj.IsCircle = int(is_circle)
        obj.GetCenterPoint2 = point(row["center_mm"])
        obj.GetRadius = row["radius_mm"] / 1000
        if not is_circle:
            obj.GetRotationDir = row["rotation"]
    return obj


def contour(*members):
    # A member can be another COM proxy with the same native local key.
    return NS(_oleobj_=True, IsClosed=True, GetSketchSegments=[copy(m) for m in members])


def populate(sketch):
    rows, holes = observations(validate_sketch_loops(sample()))
    for row in rows[:2]:
        row["start_mm"], row["end_mm"] = row["end_mm"], row["start_mm"]
    rows[1]["rotation"] *= -1
    a, b, c, d, e, f, p, q, r = [segment(sketch, row, i) for i, row in enumerate(rows + holes)]
    sketch.Is3D = False
    sketch.GetSketchSegments = [f, r, b, d, q, e, a, c, p]
    sketch.GetSketchContours = [contour(q), contour(f, d, c, e), contour(b, a), contour(r), contour(p)]
    return sketch


class SketchLoopObservationTests(unittest.TestCase):
    def setUp(self):
        self.app = NS(IsSame=lambda a, b: int(a is b))
        self.expected = validate_sketch_loops(sample())

    def observe(self, sketch):
        return host.observe_sketch_loops(self.app, sketch, self.expected)

    def test_one_enumeration_and_exact_native_order_with_distinct_member_proxies(self):
        sketch = populate(Sketch())
        sketch.GetSketchSegments = mock.Mock(spec=[], return_value=sketch.GetSketchSegments)
        sketch.GetSketchContours = mock.Mock(spec=[], return_value=sketch.GetSketchContours)
        proof = self.observe(sketch)
        sketch.GetSketchSegments.assert_called_once_with()
        sketch.GetSketchContours.assert_called_once_with()
        self.assertEqual(proof["loops"], [dict(segment_indices=[4, 1], hole_indices=[2, 1]),
                                          dict(segment_indices=[5, 2, 3, 0], hole_indices=[0])])
        self.assertEqual(proof["segments"][0]["start_mm"], [20, 8])
        self.assertEqual(proof["segments"][1]["rotation"], -1)
        self.assertEqual([h["center_mm"] for h in proof["holes"]], [[24, 4], [-2, 2], [2, 2]])
        self.assertEqual(proof["absolute_tolerance_mm"], 1e-6)
        self.assertIs(proof["passed"], True)
        self.assertIs(proof["native_closed"], True)
        json.dumps(proof, allow_nan=False)

    def test_polygons_without_circles_report_empty_arrays(self):
        shape = validate_sketch_loops([box(0, 0), box(20, 1)])
        rows, _ = observations(shape)
        sketch = NS(Is3D=False, GetConstrainedStatus=3)
        items = [segment(sketch, row, i) for i, row in enumerate(rows)]
        sketch.GetSketchSegments = tuple(items)
        sketch.GetSketchContours = (contour(*items[4:]), contour(*items[:4]))
        proof = host.observe_sketch_loops(self.app, sketch, shape)
        self.assertEqual(proof["holes"], [])
        self.assertEqual(proof["loops"], [dict(segment_indices=[0, 1, 2, 3], hole_indices=[]),
                                          dict(segment_indices=[4, 5, 6, 7], hole_indices=[])])

    def test_reject_redistributed_edges_or_circles_even_with_complete_geometry_and_counts(self):
        for group, i, other, j in ((1, 0, 2, 1), (0, 0, 2, 0)):
            sketch = populate(Sketch())
            a = sketch.GetSketchContours[group].GetSketchSegments
            b = sketch.GetSketchContours[other].GetSketchSegments
            a[i], b[j] = b[j], a[i]
            with self.subTest(group=group), self.assertRaisesRegex(ValueError, "requested boundary"):
                self.observe(sketch)

    def test_reject_missing_open_extra_and_repeated_native_contours(self):
        for change in (
            lambda c: c.pop(), lambda c: c.append(c[0]), lambda c: c.__setitem__(4, c[0]),
            lambda c: c.__setitem__(0, None), lambda c: c[0].GetSketchSegments.__setitem__(0, None),
            lambda c: setattr(c[1], "IsClosed", False), lambda c: setattr(c[2], "IsClosed", 1),
            lambda c: setattr(c[0], "GetSketchSegments", None),
            lambda c: setattr(c[0], "GetSketchSegments", []),
            lambda c: c[1].GetSketchSegments.pop(),
            lambda c: c[0].GetSketchSegments.extend(c[1].GetSketchSegments * 1000),
            lambda c: c[1].GetSketchSegments.__setitem__(0, c[1].GetSketchSegments[1]),
        ):
            sketch = populate(Sketch())
            change(sketch.GetSketchContours)
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.observe(sketch)

    def test_segment_and_member_ownership_and_keys_are_independently_checked(self):
        for source in ("segment", "member"):
            for change in (dict(GetSketch=Sketch()), dict(GetType=True), dict(GetID=(1,)),
                           dict(GetID=(True, 1)), dict(GetID=(1, 2**31)), dict(GetID=(82, 83))):
                sketch = populate(Sketch())
                obj = (sketch.GetSketchSegments[2] if source == "segment"
                       else sketch.GetSketchContours[2].GetSketchSegments[0])
                vars(obj).update(change)
                with self.subTest(source=source, change=change), self.assertRaises(ValueError):
                    self.observe(sketch)
        sketch = populate(Sketch())
        # Partial arc and circle have the same native type code. Their full
        # local keys must be distinct across the two split observation arrays.
        sketch.GetSketchSegments[2].GetID = sketch.GetSketchSegments[1].GetID
        with self.assertRaisesRegex(ValueError, "duplicate sketch-local"):
            self.observe(sketch)

    def test_same_owner_must_be_typed_and_bidirectional(self):
        for status in (0, 2, True, None):
            sketch = populate(Sketch())
            owner = Sketch()
            sketch.GetSketchContours[0].GetSketchSegments[0].GetSketch = owner

            def compare(a, b):
                if a is owner and b is sketch:
                    return 1
                if a is sketch and b is owner:
                    return status
                return int(a is b)

            self.app.IsSame = compare
            with self.subTest(status=status), self.assertRaisesRegex(ValueError, "ownership"):
                self.observe(sketch)

    def test_solver_and_raw_arrays_fail_closed_before_membership(self):
        for bad in (None, 0, 1, True, 2.0, "2", 4, 5):
            sketch = populate(Sketch())
            sketch.GetConstrainedStatus = bad
            with self.subTest(status=bad), self.assertRaisesRegex(ValueError, "solvable"):
                self.observe(sketch)
        for change in (lambda s: setattr(s, "Is3D", True), lambda s: s.GetSketchSegments.pop(),
                       lambda s: s.GetSketchSegments.__setitem__(0, None),
                       lambda s: setattr(s, "GetSketchSegments", [None] * 257),
                       lambda s: setattr(s.GetSketchSegments[0], "ConstructionGeometry", True),
                       lambda s: setattr(s.GetSketchSegments[0].GetStartPoint2, "Z", .001),
                       lambda s: setattr(s.GetSketchSegments[0], "GetLength", math.nan),
                       lambda s: setattr(s.GetSketchSegments[2], "GetRotationDir", 1),
                       lambda s: setattr(s.GetSketchSegments[1], "GetRadius", .003)):
            sketch = populate(Sketch())
            change(sketch)
            sketch.GetSketchContours = mock.Mock(spec=[], side_effect=AssertionError("premature membership read"))
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.observe(sketch)
            sketch.GetSketchContours.assert_not_called()


class SketchLoopCreationTests(unittest.TestCase):
    def setUp(self):
        self.doc = Document()
        self.doc.IsOpenedReadOnly = self.doc.IsOpenedViewOnly = False
        self.doc.GetUpdateStamp = 42
        self.app = NS(ActiveDoc=self.doc, IsSame=lambda a, b: int(a is b))
        self.check = mock.Mock(return_value=None)
        self.manager = manager = self.doc.SketchManager

        def create(*args):
            self.assertTrue(manager.AddToDB)
            self.assertIsNotNone(manager.ActiveSketch)
            return object()

        manager.CreateLine = mock.Mock(side_effect=create)
        manager.CreateArc = mock.Mock(side_effect=create)
        manager.CreateCircleByRadius = mock.Mock(side_effect=create)
        manager.on_close = lambda: populate(manager.ActiveSketch)

    def create(self, **kwargs):
        params = dict(app=self.app, document=self.doc, plane="front", loops=sample(),
                      expected_stamp=42, check_target=self.check)
        return host.create_loops_sketch_windows_with_handle(**dict(params, **kwargs))

    def test_single_edit_three_planes_scoped_mode_and_exact_handle(self):
        for index, plane in enumerate(("front", "top", "right")):
            self.setUp()
            original = self.manager.AddToDB = (index == 1)
            loops = sample()
            before = deepcopy(loops)
            result, feature = self.create(plane=plane, loops=loops)
            self.assertIs(result["ok"], True, result)
            self.assertEqual(self.check.call_count, 2)
            self.assertIs(feature, self.doc.features[-1])
            self.doc.features[index].Select2.assert_called_once_with(False, 0)
            self.assertEqual(self.manager.InsertSketch.call_count, 2)
            self.assertIsNone(self.manager.ActiveSketch)
            self.assertIs(self.manager.AddToDB, original)
            self.assertEqual(self.manager.CreateLine.call_count, 5)
            self.manager.CreateArc.assert_called_once_with(0, 0, 0, .006, 0, 0, -.006, 0, 0, 1)
            self.assertEqual(self.manager.CreateCircleByRadius.call_args_list, [
                mock.call(.002, .002, 0, .001), mock.call(-.002, .002, 0, .001),
                mock.call(.024, .004, 0, .002)])
            self.assertEqual(result["action"], "sketch.loops")
            self.assertEqual(result["plane"], plane)
            self.assertFalse(result["editing"])
            self.assertEqual(result["sketch"]["constraint_status"], 2)
            self.assertNotIn("sketch_id", result["sketch"])
            self.assertTrue(result["geometry_verification"]["native_closed"])
            self.assertEqual(result["dimensions"]["unit"], "millimeter")
            self.assertAlmostEqual(result["dimensions"]["area_mm2"], 64 + 12 * math.pi)
            self.assertAlmostEqual(result["dimensions"]["perimeter_mm"], 44 + 14 * math.pi)
            self.assertEqual(before, loops)
            loops[0]["holes"].clear()
            self.assertEqual(result["dimensions"]["loops"], before)
            json.dumps(result, allow_nan=False)

    def test_global_limit_counts_holes_and_rejects_before_document_access(self):
        profiles = [dict(box(i * 15, 0, 12, 9), holes=[
            disk(i * 15 + x, y, .5) for x in (1.5, 4.5, 7.5, 10.5) for y in (1.5, 4.5, 7.5)])
            for i in range(16)]
        expected = validate_sketch_loops(profiles)
        self.assertEqual(expected.segment_count, 256)
        rows, holes = observations(expected)
        sketch = NS(Is3D=False, GetConstrainedStatus=2)
        items = [segment(sketch, row, i) for i, row in enumerate(rows + holes)]
        sketch.GetSketchSegments = items[::-1]
        sketch.GetSketchContours = ([contour(*items[i:i+4]) for i in range(0, len(rows), 4)]
                                    + [contour(h) for h in items[len(rows):]])
        proof = host.observe_sketch_loops(self.app, sketch, expected)
        self.assertEqual(len(proof["segments"]), 64)
        self.assertEqual(len(proof["holes"]), 192)
        self.assertEqual(proof["loops"][-1]["hole_indices"], list(reversed(range(12))))
        profiles[0]["holes"].append(disk(3, 3, .5))
        with self.assertRaisesRegex(ValueError, "256"):
            validate_sketch_loops(profiles)
        for invalid in (dict(plane="offset"), dict(plane=[]), dict(check_target=None),
                        dict(loops=profiles), dict(loops=[box(0, 0), box(4, 2)])):
            with self.subTest(invalid=invalid):
                result, feature = self.create(app=None, document=None, **invalid)
                self.assertEqual(result["error"]["type"], "InvalidArgument")
                self.assertIsNone(feature)
        self.check.assert_not_called()
        self.manager.InsertSketch.assert_not_called()

    def test_later_inspection_issues_references_for_verified_native_groups(self):
        created, feature = self.create()
        self.assertTrue(created["ok"], created)
        proof = created["geometry_verification"]
        self.assertNotIn("references", json.dumps(proof))
        for i, item in enumerate(self.doc.features):
            item.GetID = i + 1
            item.GetFirstSubFeature = item.GetOwnerFeature = None
        scope = ("test", "d-abc123", "s-ab12cd", 42)

        def inspect(token=None):
            return inspect_sketch_windows(app=self.app, document=self.doc, sketch_feature=feature,
                                           reference_scope=scope, element_id=token)

        snapshot = inspect()
        self.assertTrue(snapshot["ok"], snapshot)
        edges, circles = [], []
        for row in snapshot["segments"]:
            group = circles if row["geometry"].get("complete_circle") else edges
            group.append(row["references"]["contour"])
        contours = []
        for loop in proof["loops"]:
            keys = {edges[i] for i in loop["segment_indices"]}
            self.assertEqual(len(keys), 1)
            contours.extend(keys)
            contours.extend(circles[i] for i in loop["hole_indices"])
        self.assertEqual(len(set(contours)), 5)
        feature.specific.GetSketchSegments.reverse()
        feature.specific.GetSketchContours.reverse()
        self.assertEqual(inspect(contours[0])["matched_element_id"], contours[0])
        self.doc.GetUpdateStamp += 1
        self.assertEqual(inspect(contours[0])["error"]["type"], "SketchElementStale")

    def test_refuse_read_only_inactive_wrong_kind_or_stale_target(self):
        for updates in (dict(IsOpenedReadOnly=True), dict(IsOpenedViewOnly=True), dict(GetType=True),
                        dict(GetType=2), dict(GetUpdateStamp=41), dict(GetUpdateStamp=True)):
            with self.subTest(updates=updates):
                self.setUp()
                vars(self.doc).update(updates)
                result, feature = self.create()
                self.assertFalse(result["ok"])
                self.assertIsNone(feature)
                self.doc.ClearSelection2.assert_not_called()
                self.manager.InsertSketch.assert_not_called()
        self.setUp()
        self.app.ActiveDoc = object()
        result, _ = self.create()
        self.assertEqual(result["error"]["type"], "ContourDocumentUnavailable")
        self.check.assert_not_called()

    def test_guard_rechecks_lease_stamp_active_doc_and_edit_after_selection(self):
        self.manager.ActiveSketch = Sketch()
        self.assertEqual(self.create()[0]["error"]["type"], "SketchEditInProgress")
        self.manager.InsertSketch.assert_not_called()
        for effect in (lambda: setattr(self.app, "ActiveDoc", object()),
                       lambda: setattr(self.doc, "GetUpdateStamp", 43),
                       lambda: setattr(self.doc, "IsOpenedReadOnly", True),
                       lambda: setattr(self.manager, "ActiveSketch", Sketch())):
            self.setUp()
            self.doc.features[0].Select2.side_effect = lambda *args: (effect(), True)[1]
            result, feature = self.create()
            self.assertFalse(result["ok"])
            self.assertIsNone(feature)
            # Never clear a selection in a foreign document or active sketch.
            foreign = self.app.ActiveDoc is not self.doc or self.manager.ActiveSketch is not None
            self.assertEqual(self.doc.ClearSelection2.call_count, 1 if foreign else 2)
            if foreign:
                self.assertEqual(result["warnings"][-1]["code"], "sketch-cleanup-failed")
            self.manager.InsertSketch.assert_not_called()
        for selected in (False, True):
            self.setUp()
            self.check.side_effect = ([None] if selected else []) + [RuntimeError("lease lost")]
            result, feature = self.create()
            self.assertEqual(result["error"]["message"], "lease lost")
            self.assertIsNone(feature)
            self.manager.InsertSketch.assert_not_called()
            self.assertEqual(self.doc.ClearSelection2.call_count, 2 if selected else 0)

    def test_partial_creation_stops_at_first_error_and_closes_only_owned_edit(self):
        self.manager.CreateLine.side_effect = [object(), RuntimeError("line failed")]
        result, feature = self.create()
        self.assertEqual(result["error"], dict(type="RuntimeError", message="line failed"))
        self.assertIs(feature, self.doc.features[-1])
        self.assertEqual(self.manager.CreateLine.call_count, 2)
        self.assertEqual(self.manager.CreateCircleByRadius.call_count, 2)
        self.assertEqual(self.manager.InsertSketch.call_count, 2)
        self.assertIsNone(self.manager.ActiveSketch)
        self.assertFalse(self.manager.AddToDB)
        self.assertFalse(result["editing"])

    def test_solver_failure_keeps_feature_after_sketch_close(self):
        def unsolvable():
            populate(self.manager.ActiveSketch).GetConstrainedStatus = 4

        self.manager.on_close = unsolvable
        result, feature = self.create()
        self.assertFalse(result["ok"])
        self.assertIn("solvable", result["error"]["message"])
        self.assertEqual(result["sketch"]["constraint_status"], 4)
        self.assertIs(feature, self.doc.features[-1])
        self.assertFalse(result["editing"])
        self.assertIsNone(self.manager.ActiveSketch)
        self.assertNotIn("geometry_verification", result)

    def test_post_solve_stamp_may_advance_but_must_be_stable_during_readback(self):
        for drift in (False, True):
            self.setUp()

            def close():
                self.doc.GetUpdateStamp = 47
                sketch = populate(self.manager.ActiveSketch)
                contours = sketch.GetSketchContours

                def enumerate_contours():
                    if drift:
                        self.doc.GetUpdateStamp = 48
                    return contours

                sketch.GetSketchContours = enumerate_contours

            self.manager.on_close = close
            result, feature = self.create()
            self.assertIs(feature, self.doc.features[-1])
            self.assertEqual(result["ok"], not drift)
            if drift:
                self.assertIn("changed during verification", result["error"]["message"])
                self.assertNotIn("geometry_verification", result)

    def test_failed_mode_restoration_keeps_verification_or_first_native_error(self):
        for fail_creation in (False, True):
            self.setUp()
            if fail_creation:
                self.manager.CreateArc.side_effect = RuntimeError("arc failed")
            enabled = False

            def mode(*args):
                nonlocal enabled
                if args:
                    if not args[0]:
                        raise RuntimeError("restore failed")
                    enabled = True
                return enabled

            with mock.patch.object(Manager, "AddToDB", new_callable=mock.PropertyMock, create=True,
                                   side_effect=mode):
                result, feature = self.create()
            self.assertIs(feature, self.doc.features[-1])
            self.assertFalse(result["ok"])
            self.assertEqual(result["warnings"][0]["code"], "sketch-creation-mode-restore-failed")
            if fail_creation:
                self.assertEqual(result["error"]["message"], "arc failed")
            else:
                self.assertEqual(result["error"]["type"], "SketchStateRestoreFailed")
                self.assertTrue(result["geometry_verification"]["passed"])
