"""Portable COM simulations for one read-only sketch-region observation."""

from copy import copy
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from swcli.sketch_loops import validate_sketch_loops
from test_sketch_loops import observations
from test_windows_sketch_loops import segment

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import verify_region_binding as gate


def edge(index):
    # Deliberately equal analytic geometry on all edges. It cannot establish identity.
    return NS(_oleobj_=True, edge=index,
              GetCurve=NS(IsLine=True, IsCircle=False, LineParams=(0, 0, 0, 1, 0, 0)),
              GetCurveParams3=NS(StartPoint=(0, 0, 0), EndPoint=(.01, 0, 0),
                                 UMinValue=0.0, UMaxValue=.01, Sense=True, CurveType=3001))


def region(sketch, *groups):
    current = None
    for outer, edges in reversed(groups):
        current = NS(_oleobj_=True, IsOuter=outer, GetEdgeCount=len(edges),
                     GetEdges=[edge(i) for i in edges], GetNext=current)
    return NS(_oleobj_=True, Sketch=sketch, GetFirstLoop=current)


def same(a, b):
    if hasattr(a, "edge") and hasattr(b, "edge"):
        return int(a.edge == b.edge)
    if hasattr(a, "GetFirstLoop") and hasattr(b, "GetFirstLoop"):
        return 2
    return int(a is b)


class Selection:
    def __init__(self):
        self.enabled = False
        self.changes = []
        self.selected = False
        self.kind = 95
        self.mark = 4

    @property
    def EnableContourSelection(self):
        return self.enabled

    @EnableContourSelection.setter
    def EnableContourSelection(self, value):
        self.changes.append(value)
        self.enabled = value

    def GetSelectedObjectCount2(self, mark):
        return int(self.selected and mark in (-1, 4))

    def GetSelectedObjectMark(self, index):
        return self.mark

    def GetSelectedObjectType3(self, index, mark):
        return self.kind

    def CreateSelectData(self):
        return NS()

    def GetSelectedObject6(self, index, mark):
        return self.by_mark[mark]


class RegionTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name).resolve() / "独立副本.SLDPRT"
        self.path.write_bytes(b"synthetic fixture")
        self.sha = hashlib.sha256(self.path.read_bytes()).hexdigest()
        self.reset_host()

    def reset_host(self):
        self.calls, self.events = [], []
        self.app = NS(GetDocumentCount=0, GetProcessID=103, ActiveDoc=None, IsSame=same, Visible=False)
        s = self.sketch = NS(Is3D=False, GetConstrainedStatus=2, ModelToSketchTransform=NS(ArrayData=gate.FRONT))
        rows, holes = observations(validate_sketch_loops(gate.loops()))
        items = [segment(s, row, i) for i, row in enumerate(rows + holes)]
        s.GetSketchSegments = items[::-1]
        s.GetSketchContours = [
            NS(_oleobj_=True, Sketch=s, IsClosed=True, GetSketchSegments=[copy(items[i]) for i in indices],
               GetEdges=[edge(i) for i in reversed(indices)], GetEdgesCount=len(indices))
            for indices in [(9,), (6, 5, 7, 4), (8,), (2, 1, 3, 0)]]
        self.d = region(s, (False, [8]), (True, [1, 0, 3, 2]), (False, [9]))
        self.d.Select2 = self.select
        self.quad = region(s, (True, [7, 5, 6, 4]))
        s.GetSketchRegions = [region(s, (True, [8])), self.quad, self.d, region(s, (True, [9]))]
        self.manager = Selection()
        self.manager.by_mark = {k: region(s, (False, [9]), (False, [8]), (True, [2, 0, 1, 3])) for k in (-1, 4)}
        self.doc = NS(GetType=1, GetPathName=str(self.path), GetSaveFlag=False, GetUpdateStamp=140,
                      IsOpenedReadOnly=True, IsOpenedViewOnly=False, GetBodies2=lambda *_: None,
                      ConfigurationManager=NS(ActiveConfiguration=NS(Name="默认")),
                      SketchManager=NS(ActiveSketch=None), SelectionManager=self.manager,
                      ClearSelection2=self.clear,
                      FirstFeature=NS(Name="草图一", GetID=24, GetTypeName2="ProfileFeature", GetOwnerFeature=None,
                                      GetNextFeature=None, GetFirstSubFeature=None, GetSpecificFeature2=s))

    def record(self, **event):
        self.events.append(json.loads(json.dumps(event, allow_nan=False)))

    def select(self, append, data):
        self.calls.append(("select", append, data.Mark))
        self.manager.selected = True
        return True

    def clear(self, all_selected):
        self.calls.append(("clear", all_selected))
        self.manager.selected = False

    def open(self, path, *, app, mode, read_only):
        self.calls.append(("open", mode, read_only))
        self.assertIs(app, self.app)
        self.assertEqual(Path(path), self.path)
        app.ActiveDoc, app.GetDocumentCount = self.doc, 1
        return dict(ok=True, path=path, api_errors=0, api_warnings=0,
                    open_mode=dict(requested=mode, actual=mode, matches_request=True, actual_read_only=read_only,
                                   view_only=False),
                    document=dict(type=1, modified=False, update_stamp=140, path=path)), self.doc

    def close(self, *, app, document, discard):
        self.calls.append(("close", discard))
        self.assertIs(app, self.app)
        self.assertIs(document, self.doc)
        app.ActiveDoc, app.GetDocumentCount = None, 0
        return dict(ok=True, closed=True, discard=discard)

    def probe(self):
        with patch.object(gate.files, "open_windows_document_with_handle", self.open), \
                patch.object(gate.files, "close_active_windows_document", self.close):
            return gate.run_stage(self.app, self.path, self.sha, self.record)

    def refused(self, stage):
        with self.assertRaises(ValueError) as error:
            self.probe()
        self.assertIn(stage, str(error.exception))
        result = self.events[-1]["region_binding"]
        self.assertIs(result["binding_verified"], False)
        self.assertIs(result["native_verified"], False)
        self.assertIn(stage, result["failures"][0]["stage"])
        return result

    def matrices(self):
        return {e["matrix"]["label"]: e["matrix"] for e in self.events if "matrix" in e}

    def test_two_holes_full_bridge_and_marked_selection_both_directions(self):
        result = self.probe()
        self.assertTrue(result["binding_verified"])
        self.assertFalse(result["native_verified"])
        self.assertEqual(self.calls, [("open", "resolved", True), ("select", True, 4),
                                      ("clear", True), ("close", False)])
        self.assertEqual(self.manager.changes, [True, False])
        self.assertEqual([e["matched_role"] for e in self.events if "matched_role" in e],
                         ["hole0", "quad", "d", "hole1", "d", "d"])
        matrices = self.matrices()
        self.assertEqual(len(matrices), 8)
        self.assertEqual(matrices["region[2]/contours"]["same"][0].count([1, 1]), 1)
        self.assertEqual(len(matrices["selected[4]/original"]["same"]), 6)
        self.assertEqual(len(matrices["selected[-1]/contours"]["columns"]), 10)
        self.assertTrue(any(e.get("region_identity") == [[2, 2]]*4 for e in self.events))
        self.assertTrue(any(e.get("geometry", {}).get("curve_kind") == "line" for e in self.events))
        self.assertEqual([e["count"] for e in self.events if "region_state" in e], [0, 0, 0, 1, 0])
        self.assertEqual(self.events[-2], {"final_sha256": self.sha})

    def test_optional_hole_disks_and_already_enabled_setting(self):
        self.manager.enabled = True
        self.sketch.GetSketchRegions = [self.d, self.quad]
        self.assertTrue(self.probe()["binding_verified"])
        self.assertEqual(self.manager.changes, [])

    def test_reject_wrong_file_path_or_digest_before_cad(self):
        for path in (Path("bad.SLDPRT"), self.path.with_suffix(".SLDASM"), self.path):
            self.reset_host()
            self.path, self.sha = path, "0"*64
            self.refused("input")
            self.assertFalse(self.calls)

    def test_reject_busy_or_visible_host_before_open(self):
        for key, value in (("Visible", True), ("GetDocumentCount", 1), ("ActiveDoc", self.doc)):
            self.reset_host()
            setattr(self.app, key, value)
            self.refused("host")
            self.assertFalse(self.calls)

    def test_no_clear_on_preselection_no_discard_on_dirty(self):
        self.manager.selected = True
        self.refused("open")
        self.assertEqual(self.calls, [("open", "resolved", True), ("close", False)])
        self.assertTrue(self.manager.selected)
        self.reset_host()
        self.doc.GetSaveFlag = True
        result = self.refused("open")
        self.assertEqual(self.calls, [("open", "resolved", True)])
        self.assertIn("close", [f["stage"] for f in result["failures"]])

    def test_reject_wrong_context_before_selection(self):
        for member, value in (("IsOpenedReadOnly", False), ("IsOpenedViewOnly", True),
                              ("GetUpdateStamp", 141), ("SketchManager", NS(ActiveSketch=object()))):
            self.reset_host()
            setattr(self.doc, member, value)
            self.refused("open")
            self.assertEqual(self.manager.changes, [])

    def test_reject_wrong_sketch_or_contours_before_selection(self):
        for change, stage in [
            (lambda: setattr(self.sketch.GetSketchSegments[0], "GetRadius", .022), "fixture"),
            (lambda: setattr(self.doc, "GetBodies2", lambda *_: [object()]), "fixture"),
            (lambda: setattr(self.doc.FirstFeature, "GetOwnerFeature", NS(Name="a", GetTypeName2="b")), "fixture"),
            (lambda: setattr(self.sketch.GetSketchContours[0], "Sketch", object()), "contours"),
            (lambda: setattr(self.sketch.GetSketchContours[0], "IsClosed", False), "contours"),
            (lambda: setattr(self.sketch.GetSketchContours[0].GetSketchSegments[0], "GetID", (88, 9)), "contours"),
        ]:
            self.reset_host()
            change()
            self.refused(stage)
            self.assertEqual(self.manager.changes, [])

    def test_empty_contour_edges_preserve_region_and_selection_observations(self):
        def unavailable():
            raise RuntimeError("edges unavailable")

        for value in (None, (), [], unavailable, [None], [edge(9)]*11):
            self.reset_host()
            self.sketch.GetSketchContours[0].GetEdges = value
            result = self.refused("contour[0]")
            self.assertTrue(result["selection_attempted"])
            self.assertEqual(len(self.matrices()), 8)
            self.assertEqual(len(self.matrices()["selected[4]/original"]["same"]), 6)
            if value is unavailable:
                self.assertTrue(any(e.get("detail", {}).get("error") == "RuntimeError"
                                    for e in self.events if e.get("detail")))
            self.assertEqual(self.manager.changes, [True, False])
            self.assertEqual(self.calls[-1], ("close", False))

    def test_foreign_region_and_traversal_cycle_stop_before_select(self):
        self.d.Sketch = object()
        self.refused("regions")
        self.assertFalse(self.manager.changes)
        self.reset_host()
        self.d.GetFirstLoop.GetNext = self.d.GetFirstLoop
        self.refused("regions")
        self.assertFalse(self.manager.changes)

    def test_unknown_asymmetric_or_noninteger_identity_cannot_bind(self):
        for value in (0, 2, True, None, "1", 1.0, RuntimeError("native unavailable")):
            self.reset_host()
            chosen = self.d.GetFirstLoop.GetEdges[0]

            def compare(a, b):
                if a is chosen and getattr(b, "edge", None) == 8:
                    if isinstance(value, Exception):
                        raise value
                    return value
                return same(a, b)

            self.app.IsSame = compare
            self.refused("region[2].binding")
            actual = self.matrices()["region[2]/contours"]["same"][0][5]
            self.assertEqual(actual[1], 1)
            if isinstance(value, Exception):
                self.assertEqual(actual[0]["error"], "RuntimeError")
            self.assertEqual(self.calls.count(("select", True, 4)), 1)

    def test_ambiguous_edges_reused_holes_and_wrong_orientation_fail(self):
        outer = lambda: self.d.GetFirstLoop.GetNext
        for change in (
            lambda: setattr(outer().GetEdges[0], "edge", 0),
            lambda: setattr(outer().GetEdges[0], "edge", 5),
            lambda: setattr(outer().GetNext.GetEdges[0], "edge", 8),
            lambda: setattr(outer(), "IsOuter", False),
            lambda: setattr(self.sketch.GetSketchContours[3].GetEdges[0], "edge", 2),
        ):
            self.reset_host()
            change()
            self.refused("binding")

    def test_duplicate_candidates_or_missing_quadrilateral_never_pass(self):
        self.sketch.GetSketchRegions = [self.d, self.d, self.quad]
        result = self.refused("region-census")
        self.assertFalse(result["selection_attempted"])
        self.reset_host()
        self.sketch.GetSketchRegions = [self.d, self.sketch.GetSketchRegions[0]]
        self.refused("region-census")

    def test_select_failure_after_change_clears_only_once_then_restores(self):
        def failed(append, data):
            self.select(append, data)
            raise RuntimeError("after selection")

        self.d.Select2 = failed
        self.refused("Select2")
        self.assertEqual(self.manager.changes, [True, False])
        self.assertEqual(self.calls[-2:], [("clear", True), ("close", False)])

    def test_readback_wrong_type_mark_or_mismatching_object(self):
        for change, stage in (
            (lambda: setattr(self.manager, "kind", 96), "selection-readback"),
            (lambda: setattr(self.manager, "mark", 0), "selection-readback"),
            (lambda: self.manager.by_mark.update({-1: self.quad}), "selected[-1]"),
            (lambda: self.manager.by_mark.update({4: self.quad}), "selected[4]"),
            (lambda: self.manager.by_mark.update({4: None}), "selected[4]"),
        ):
            self.reset_host()
            change()
            self.refused(stage)
            self.assertEqual(self.manager.changes, [True, False])
            self.assertEqual(self.calls[-1], ("close", False))

    def test_original_and_selected_edges_must_match_even_if_each_maps_to_contours(self):
        first = self.d.GetFirstLoop.GetEdges[0]
        second = self.manager.by_mark[4].GetFirstLoop.GetNext.GetEdges[0]
        self.app.IsSame = lambda a, b: 0 if a is first and b is second else same(a, b)
        self.refused("selected[4].original")

    def test_state_and_file_rechecked_and_cleanup_preserves_first_failure(self):
        def drift(append, data):
            self.doc.GetUpdateStamp += 1
            self.path.write_bytes(b"different")
            return self.select(append, data)

        self.d.Select2 = drift
        result = self.refused("selection-readback")
        self.assertEqual([v["stage"] for v in result["failures"]], ["selection-readback", "final-state", "file"])
        self.assertEqual(self.calls[-2:], [("clear", True), ("close", False)])

    def test_failed_clear_does_not_skip_setting_restore_or_close(self):
        self.doc.ClearSelection2 = lambda _: None
        result = self.refused("clear-selection")
        self.assertTrue(any(item["stage"] == "final-state" for item in result["failures"]))
        self.assertEqual(self.manager.changes, [True, False])
        self.assertEqual(self.calls[-1], ("close", False))

    def test_target_changed_never_clears_or_closes_unrelated_document(self):
        def switch(append, data):
            self.app.ActiveDoc = object()
            return self.select(append, data)

        self.d.Select2 = switch
        result = self.refused("selection-readback")
        self.assertTrue(any(item["stage"] == "close" for item in result["failures"]))
        self.assertEqual(self.calls[-1], ("select", True, 4))
        self.assertEqual(self.manager.changes, [True, False])

    def test_failed_event_sink_before_and_after_select_never_blocks_cleanup(self):
        for column, expected in (("intent", []), ("selection_returned", [("select", True, 4), ("clear", True)])):
            self.reset_host()

            def sink(**event):
                if column in event:
                    raise OSError("recorder is full")
                self.events.append(event)

            with patch.object(self, "record", sink), self.assertRaisesRegex(ValueError, "recorder is full"):
                self.probe()
            self.assertEqual(self.calls, [("open", "resolved", True)] + expected + [("close", False)])
            self.assertEqual(self.manager.changes, [True, False])

    def test_setting_rejected_after_side_effect_still_restores_and_closes(self):
        original = Selection.EnableContourSelection.fset

        def setting(manager, value):
            original(manager, value)
            if value:
                raise RuntimeError("failed after enabling")

        with patch.object(Selection, "EnableContourSelection", Selection.EnableContourSelection.setter(setting)):
            self.refused("enable-selection")
        self.assertEqual(self.manager.changes, [True, False])
        self.assertEqual(self.calls, [("open", "resolved", True), ("close", False)])

    def test_failure_to_restore_is_not_a_pass_and_cannot_mask_first_error(self):
        self.manager.mark = 99
        original = Selection.EnableContourSelection.fset

        def setting(manager, value):
            if not value:
                raise RuntimeError("cannot restore")
            original(manager, value)

        with patch.object(Selection, "EnableContourSelection", Selection.EnableContourSelection.setter(setting)):
            result = self.refused("selection-readback")
        self.assertEqual([f["stage"] for f in result["failures"]],
                         ["selection-readback", "restore-option", "final-state"])
        self.assertEqual(self.calls[-1], ("close", False))

    def test_region_loop_getedges_missing_or_count_mismatch_is_not_hidden_by_selection(self):
        for key, value in (("GetEdges", None), ("GetEdges", []), ("GetEdgeCount", True), ("GetEdgeCount", 2)):
            self.reset_host()
            setattr(self.d.GetFirstLoop, key, value)
            self.refused("region[2].loop[0]." + key)
            self.assertEqual(len(self.matrices()), 8)
            self.assertEqual(self.calls[-1], ("close", False))

    def test_explicit_region_identity_contradiction_is_not_overridden_by_edges(self):
        selected = self.manager.by_mark[-1]
        self.app.IsSame = lambda a, b: 0 if a is selected and b is self.d else same(a, b)
        self.refused("selected[-1].original")

    def test_host_still_holding_part_despite_close_success_is_rejected(self):
        self.close = lambda **_: dict(ok=True, closed=True, discard=False)
        self.refused("empty-host")
