"""Release only proven same-sketch inputs after AddRelation."""
from copy import copy
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swcli.hosts import windows_segment_edit as segments
from swcli.hosts import windows_constraint_selection as bindings
from swcli.hosts import windows_sketch_constraints as host
from swcli.hosts.windows_constraint_selection import bind_inputs


class Selection(unittest.TestCase):
    def setUp(self):
        self.app = NS(IsSame=lambda a, b: int(a is b))
        sketch = NS()
        self.profile = object.__new__(host.Profile)
        self.profile.app, self.profile.sketch, self.profile.segment_refs = self.app, sketch, True

        def pt(x, y, key):
            return NS(_oleobj_=True, X=x, Y=y, Z=0., GetID=(0, key), GetSketch=sketch)

        self.line = NS(_oleobj_=True, GetSketch=sketch, GetType=0, GetLength=.009, GetID=(1, 2),
                       ConstructionGeometry=True, GetStartPoint2=pt(0, -.005, 1), GetEndPoint2=pt(0, .004, 2))
        self.circle = NS(_oleobj_=True, GetSketch=sketch, GetType=1, GetID=(1, 3), ConstructionGeometry=False,
                         GetCenterPoint2=pt(.001, .001, 3), GetRadius=.001, IsCircle=1)
        self.center = self.circle.GetCenterPoint2
        sketch.GetSketchSegments = (self.line, self.circle)
        self.profile.live = {(obj.GetType, *obj.GetID): obj for obj in sketch.GetSketchSegments}
        self.profile.rows = {k: host._segment(obj, i, free=True)
                             for i, (k, obj) in enumerate(self.profile.live.items())}
        self.profile.points = {(0, 1): (0., -5.), (0, 2): (0., 4.), (0, 3): (1., 1.)}
        self.profile.membership = {((0, 1, 2), "start"): (0, 1), ((0, 1, 2), "end"): (0, 2),
                                   ((1, 1, 3), "center"): (0, 3)}
        self.original = {(0, 3, (0, 1, 2)): self.line, (0, 4, (1, 1, 3)): self.circle,
                         (0, 2, (0, 3)): self.center}
        self.chosen = [copy(self.line), copy(self.circle)]
        selection = NS(GetSelectedObjectCount2=lambda mark: len(self.chosen),
                       GetSelectedObjectMark=lambda i: 0,
                       GetSelectedObjectType3=lambda i, mark: 11 if self.chosen[i-1] is self.center else 10,
                       GetSelectedObject6=lambda i, mark: self.chosen[i-1])
        self.doc = NS(SelectionManager=selection, GetUpdateStamp=17, ClearSelection2=Mock(),
                      Extension=NS(GetPersistReference3=lambda obj: bytes([obj.GetID[1]]) if hasattr(obj, "GetType")
                                   else bytes([100 + obj.GetID[1]])))
        self.native = {b"\x02": self.line, b"\x03": self.circle}
        self.native.update({bytes([101]): self.line.GetStartPoint2, bytes([102]): self.line.GetEndPoint2,
                            bytes([103]): self.center})
        for module in (segments, bindings):
            stub = patch.object(module, "resolve_verified_reference", lambda ext, ref: self.native[ref])
            stub.start()
            self.addCleanup(stub.stop)
        self.refs = bind_inputs(self.app, self.doc, self.profile, self.original)
        remove = patch.object(host, "_deselect_segment", side_effect=lambda manager: int(bool(self.chosen.pop(0))))
        self.remove = remove.start()
        self.addCleanup(remove.stop)

    def release(self):
        receipt = {}
        host._release_owned(self.app, self.doc, [self.profile], self.original, None, "Default",
                            lambda **kw: None, receipt, refs=self.refs)
        self.doc.ClearSelection2.assert_not_called()
        return receipt

    def test_selected_segment_wrappers_resolve_to_exact_inputs(self):
        self.assertEqual(self.release()["deselect_status"], [1, 1])
        self.assertEqual(self.remove.call_count, 2)

    def test_original_point_and_segment_wrapper(self):
        self.chosen = [self.center, copy(self.line)]
        self.assertEqual(self.release()["selection_types"], [11, 10])
        self.assertFalse(self.chosen)

    def test_symmetric_pair_and_axis_release_by_role(self):
        other = copy(self.center)
        other.X, other.GetID = -.001, (0, 4)
        self.profile.points[other.GetID] = (-1., 1.)
        self.original[0, 2, other.GetID] = other
        self.doc.SelectionManager.GetSelectedObjectType3 = lambda i, mark: (
            11 if self.chosen[i-1] is other or self.chosen[i-1] is self.center else 10)
        self.chosen = [self.center, other, copy(self.line)]
        receipt = self.release()
        self.assertEqual(receipt["selection_types"], [11, 11, 10])
        self.assertEqual(receipt["deselect_status"], [1, 1, 1])

    def choose_points(self, *points):
        self.chosen = [copy(point) for point in points] + [copy(self.line)]
        self.doc.SelectionManager.GetSelectedObjectType3 = lambda i, mark: (
            10 if hasattr(self.chosen[i-1], "GetType") else 11)

    def test_coincident_two_wrappers(self):
        self.choose_points(self.center)
        result = self.release()
        self.assertEqual(result["selection_types"], [11, 10])
        self.assertEqual(result["deselect_status"], [1, 1])

    def rebound_center(self):
        self.choose_points(self.center)
        self.circle.GetCenterPoint2 = copy(self.center)
        getter = self.doc.Extension.GetPersistReference3
        sources = {id(self.center): b"input", id(self.circle.GetCenterPoint2): b"live",
                   id(self.chosen[0]): b"selected"}
        self.native.update({ref: self.center for ref in sources.values()})
        captured = []

        def capture(obj):
            ref = sources.get(id(obj), getter(obj))
            captured.append(ref)
            return ref

        self.doc.Extension.GetPersistReference3 = capture
        return captured

    def reenter(self):
        # The input and getter of the original segment agree directly. A new
        # wrapper from the resolved owner has a separate, independently read ID.
        anchor = copy(self.center)
        self.native[bytes([103])] = anchor
        getter = self.doc.Extension.GetPersistReference3
        self.native[b"anchor"] = anchor
        self.doc.Extension.GetPersistReference3 = lambda p: b"anchor" if p is anchor else getter(p)
        self.refs = bind_inputs(self.app, self.doc, self.profile, self.original)
        return anchor

    def test_proxy_input_on_reentry(self):
        anchor = self.reenter()
        self.assertIs(self.refs.points[self.center.GetID].anchor, anchor)
        self.assertTrue(self.refs.points[self.center.GetID].proxy)
        self.choose_points(self.center)
        self.assertEqual(self.release()["deselect_status"], [1, 1])

    def test_proxy_requires_roundtrip_before_add(self):
        anchor = copy(self.center)
        self.native[bytes([103])] = anchor
        getter = self.doc.Extension.GetPersistReference3
        self.native[b"anchor"] = copy(anchor)
        self.doc.Extension.GetPersistReference3 = lambda p: b"anchor" if p is anchor else getter(p)
        with self.assertRaisesRegex(ValueError, "canonical preflight failed"):
            bind_inputs(self.app, self.doc, self.profile, self.original)
        self.remove.assert_not_called()

    def test_proxy_rejects_ambiguous_resolved_identity_before_add(self):
        anchor = copy(self.center)
        self.native[bytes([103])] = anchor
        self.app.IsSame = lambda a, b: int(a is b or {id(a), id(b)} ==
                                          {id(anchor), id(self.line.GetStartPoint2)})
        with self.assertRaisesRegex(ValueError, "aliases"):
            bind_inputs(self.app, self.doc, self.profile, self.original)
        self.remove.assert_not_called()

    def test_proxy_rejects_reassigned_anchor_even_on_direct_match(self):
        anchor = self.reenter()
        self.chosen = [self.center, copy(self.line)]
        self.native[bytes([103])] = copy(anchor)
        self.reject("resolved point differs")

    def test_proxy_rejects_nonunique_or_changed_parent_before_add(self):
        self.native[bytes([103])] = copy(self.center)
        self.app.IsSame = lambda a, b: int(a is b or {id(a), id(b)} == {id(self.line), id(self.circle)})
        with self.assertRaisesRegex(ValueError, "point parent did not resolve uniquely"):
            bind_inputs(self.app, self.doc, self.profile, self.original)
        self.remove.assert_not_called()

    def test_original_selected_and_current_wrappers_are_distinct(self):
        captured = self.rebound_center()
        self.assertEqual(self.release()["deselect_status"], [1, 1])
        for ref in (b"input", b"live", b"selected", bytes([101]), bytes([102])):
            self.assertIn(ref, captured)

    def test_changed_or_reassigned_target_reference(self):
        self.rebound_center()
        for ref in (b"input", b"live", b"selected", bytes([103])):
            with self.subTest(ref=ref), patch.dict(self.native, {ref: copy(self.center)}):
                self.reject("resolved point differs")
            with self.subTest(other=ref), patch.dict(self.native, {ref: self.line.GetEndPoint2}):
                self.reject("resolved point key changed")

    def test_consistent_references_may_not_replace_original(self):
        self.rebound_center()
        impostor = copy(self.center)
        for ref in (b"input", b"live", b"selected", bytes([103])):
            self.native[ref] = impostor
        self.reject("resolved point differs from original")

    def test_aliased_foreign_endpoint_and_unsupported_same(self):
        self.rebound_center()
        with patch.dict(self.native, {bytes([102]): self.center}):
            self.reject("resolved point key changed")
        live = self.circle.GetCenterPoint2
        for status in (2, True):
            self.app.IsSame = lambda a, b: status if a is live and b is self.center else int(a is b)
            self.reject("asymmetric IsSame")

    def test_endpoint_binding(self):
        point = self.line.GetStartPoint2
        self.original[0, 2, point.GetID] = point
        self.refs = bind_inputs(self.app, self.doc, self.profile, self.original)
        self.line.GetStartPoint2 = copy(point)
        self.choose_points(point)
        self.assertEqual(self.release()["deselect_status"], [1, 1])

    def test_two_symmetric_center_wrappers(self):
        other, circle = copy(self.center), copy(self.circle)
        other.X, other.GetID = -.001, (0, 4)
        circle.GetCenterPoint2, circle.GetID = other, (1, 4)
        self.profile.sketch.GetSketchSegments += (circle,)
        self.profile.live[1, 1, 4] = circle
        self.profile.rows[1, 1, 4] = host._segment(circle, 2, free=True)
        self.profile.points[other.GetID] = (-1., 1.)
        self.profile.membership[(1, 1, 4), "center"] = other.GetID
        self.native[bytes([4])], self.native[bytes([104])] = circle, copy(other)
        self.native[bytes([103])] = copy(self.center)
        self.original[0, 2, other.GetID] = other
        self.refs = bind_inputs(self.app, self.doc, self.profile, self.original)
        self.choose_points(other, self.center)
        circle.GetCenterPoint2 = copy(other)
        self.circle.GetCenterPoint2 = copy(self.center)
        result = self.release()
        self.assertEqual(result["selection_types"], [11, 11, 10])
        self.assertEqual(result["deselect_status"], [1, 1, 1])

    def test_no_reference_no_release(self):
        self.choose_points(self.center)
        self.refs = None
        self.reject("without a verified")

    def test_foreign_point_reference_or_missing_point_binding(self):
        self.choose_points(self.center)
        self.native[bytes([103])] = copy(self.center)
        self.reject("resolved point differs")
        self.refs.points.clear()
        self.reject("missing pre-edit point")

    def test_absent_or_unverified_selection_reference(self):
        self.choose_points(self.center)
        saved = self.doc.Extension.GetPersistReference3
        clone = self.chosen[0]
        for raw in (None, b"", bytes([101])):
            self.doc.Extension.GetPersistReference3 = lambda obj: raw if obj is clone else saved(obj)
            self.reject("reference proof failed")

    def test_foreign_owner_or_changed_membership(self):
        self.choose_points(self.center)
        self.profile.membership[(1, 1, 3), "center"] = (0, 2)
        self.reject("role changed")
        self.profile.membership[(1, 1, 3), "center"] = (0, 3)
        self.native[bytes([3])] = self.line
        self.reject("reference proof failed")

    def test_ambiguous_owner(self):
        self.choose_points(self.center)
        self.app.IsSame = lambda a, b: int(a is b or {id(a), id(b)} == {id(self.line), id(self.circle)})
        self.reject("point parent did not resolve uniquely")

    def test_wrong_initial_point_reference_stops_before_add(self):
        self.native[bytes([103])] = self.line.GetStartPoint2
        with self.assertRaisesRegex(ValueError, "original point"):
            bind_inputs(self.app, self.doc, self.profile, self.original)

    def test_ambiguous_point(self):
        self.choose_points(self.center)
        self.app.IsSame = lambda a, b: int(a is b or {id(a), id(b)} ==
                                          {id(self.center), id(self.line.GetStartPoint2)})
        self.reject("point identity mismatch")

    def test_unknown_or_asymmetric_point(self):
        self.choose_points(self.center)
        for status in (1, 2, True):
            self.app.IsSame = lambda a, b: status if a is self.chosen[0] and b is self.center else int(a is b)
            self.reject("asymmetric IsSame")

    def test_wrong_second_view_keeps_entire_selection(self):
        self.choose_points(self.center)
        bad = copy(self.center)
        self.doc.SelectionManager.GetSelectedObject6 = lambda i, mark: (
            bad if i == 1 and mark == 0 else self.chosen[i-1])
        saved = self.doc.Extension.GetPersistReference3
        self.doc.Extension.GetPersistReference3 = lambda obj: bytes([101]) if obj is bad else saved(obj)
        self.reject("reference proof failed")

    def reject(self, text):
        with self.assertRaisesRegex(ValueError, text):
            self.release()
        self.remove.assert_not_called()
        self.doc.ClearSelection2.assert_not_called()

    def test_refusal_without_successfully_verified_input_binding(self):
        self.refs = None
        self.reject("without a verified")

    def test_reject_different_endpoint_same_geometry(self):
        self.chosen[0].GetStartPoint2 = copy(self.line.GetStartPoint2)
        self.reject("point identity")

    def test_reject_census_change(self):
        self.profile.sketch.GetSketchSegments = (self.line, self.line)
        self.reject("duplicate live segment")

    def test_reject_rebound_persistent_reference(self):
        self.native[b"\x02"] = self.circle
        self.reject("resolved segment")

    def test_reject_non_unique_resolved_identity(self):
        self.app.IsSame = lambda a, b: int(a is b or {id(a), id(b)} == {id(self.line), id(self.circle)})
        self.reject("did not resolve uniquely")

    def test_reject_asymmetric_or_unknown_direct_identity(self):
        for status in (1, 2, True):
            self.app.IsSame = lambda a, b: status if a is self.chosen[0] and b is self.line else int(a is b)
            self.reject("asymmetric IsSame")
