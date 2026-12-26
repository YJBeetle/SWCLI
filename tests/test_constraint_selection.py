"""Release only proven same-sketch inputs after AddRelation."""
from copy import copy
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swcli.hosts import windows_segment_edit as segments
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
        self.profile.points = {(0, 3): (1., 1.)}
        self.original = {(0, 3, (0, 1, 2)): self.line, (0, 4, (1, 1, 3)): self.circle,
                         (0, 2, (0, 3)): self.center}
        self.chosen = [copy(self.line), copy(self.circle)]
        selection = NS(GetSelectedObjectCount2=lambda mark: len(self.chosen),
                       GetSelectedObjectMark=lambda i: 0,
                       GetSelectedObjectType3=lambda i, mark: 11 if self.chosen[i-1] is self.center else 10,
                       GetSelectedObject6=lambda i, mark: self.chosen[i-1])
        self.doc = NS(SelectionManager=selection, GetUpdateStamp=17, ClearSelection2=Mock(),
                      Extension=NS(GetPersistReference3=lambda obj: bytes([obj.GetID[1]])))
        self.native = {b"\x02": self.line, b"\x03": self.circle}
        bindings = patch.object(segments, "resolve_verified_reference", lambda ext, ref: self.native[ref])
        bindings.start()
        self.addCleanup(bindings.stop)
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

    def test_point_requires_direct_identity(self):
        candidate = copy(self.center)
        self.chosen = [candidate, copy(self.line)]
        self.doc.SelectionManager.GetSelectedObjectType3 = lambda i, mark: 11 if i == 1 else 10
        self.reject("without a verified local segment")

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
