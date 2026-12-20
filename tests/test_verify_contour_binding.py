"""Portable observations of explicitly appending three native sketch contours."""

from copy import copy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from swcli.hosts import windows_documents as files
import test_verify_region_binding as region

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import verify_contour_binding as gate


def same(a, b):
    if hasattr(a, "identity") and hasattr(b, "identity"):
        return int(a.identity == b.identity)
    return region.same(a, b)


def proxy(contour):
    clone = copy(contour)
    clone.GetSketchSegments = [copy(s) for s in reversed(contour.GetSketchSegments)]
    return clone


class ContourTests(unittest.TestCase):
    def setUp(self):
        self.host = region.RegionTests()
        self.host.setUp()
        self.addCleanup(self.host.doCleanups)
        self.reset_host()

    def reset_host(self):
        host = self.host
        host.reset_host()
        host.app.IsSame = same
        del host.sketch.GetSketchRegions
        self.contours = host.sketch.GetSketchContours
        for i, contour in enumerate(self.contours):
            # Native order is hole1, quad, hole0, d. None of the inherited
            # region-edge calls is needed or available for this experiment.
            del contour.GetEdges, contour.GetEdgesCount
            contour.identity = ("contour", i)
            contour.GetSketchSegmentsCount = len(contour.GetSketchSegments)
            contour.Select2 = lambda append, data, pos=i: self.select(pos, append, data)
        for s in host.sketch.GetSketchSegments + [s for c in self.contours for s in c.GetSketchSegments]:
            s.identity = ("member", s.GetType, *s.GetID)
        self.manager = mgr = host.manager
        self.chosen = []
        mgr.kind = 96
        mgr.GetSelectedObjectCount2 = lambda key: len(self.chosen) if key in (-1, 4) else 0
        mgr.GetSelectedObject6 = self.selected
        host.doc.ClearSelection2 = self.clear

    def select(self, pos, append, data):
        self.host.calls.append(("select", pos, append, data.Mark))
        self.chosen.append(self.contours[pos])
        return True

    def selected(self, index, key):
        # Independently reorder the marked list and all member arrays.
        return proxy(self.chosen[-index if key == 4 else index-1])

    def clear(self, all_selected):
        self.host.calls.append(("clear", all_selected))
        self.chosen.clear()

    def probe(self):
        h = self.host
        with patch.object(files, "open_windows_document_with_handle", h.open), \
                patch.object(files, "close_active_windows_document", h.close):
            return gate.run_stage(h.app, h.path, h.sha, h.record)

    def rejected(self, stage):
        with self.assertRaises(ValueError) as raised:
            self.probe()
        result = self.host.events[-1]["contour_binding"]
        self.assertIn(stage, str(raised.exception))
        self.assertIn(stage, result["failures"][0]["stage"])
        self.assertFalse(result["membership_verified"])
        self.assertFalse(result["binding_verified"])
        return result

    def test_stepwise_membership_and_all_comparisons(self):
        result = self.probe()
        self.assertTrue(result["binding_verified"])
        self.assertTrue(result["membership_verified"])
        self.assertTrue(result["member_identity_verified"])
        self.assertTrue(result["contour_identity_verified"])
        self.assertFalse(result["native_verified"])
        self.assertEqual(self.host.calls, [("open", "resolved", True), ("select", 3, True, 4),
                                           ("select", 2, True, 4), ("select", 0, True, 4),
                                           ("clear", True), ("close", False)])
        self.assertEqual(self.manager.changes, [True, False])
        events = self.host.events
        self.assertEqual([e["selected_counts"] for e in events if "selected_counts" in e],
                         [[1, 1], [2, 2], [3, 3]])
        self.assertEqual([e["marked_roles"] for e in events if "marked_roles" in e],
                         [["d"], ["hole0", "d"], ["hole1", "hole0", "d"]])
        self.assertEqual([e["all_roles"] for e in events if "all_roles" in e][-1], list(gate.TARGET))
        direct = [e["contour_identity"] for e in events if "contour_identity" in e]
        matrix = [row for e in events for row in e.get("member_identity", [])]
        self.assertEqual(len(direct), 16)
        self.assertEqual(len(matrix), 40)
        self.assertTrue(all(len(row) == 4 and row.count([1, 1]) == 1 for row in direct))
        self.assertTrue(all(len(row) == 10 and row.count([1, 1]) == 1 for row in matrix))

    def test_unsupported_contours_or_zero_member_comparisons_leave_only_local_proof(self):
        for kind, code in (("contour", 2), ("member", 0), ("member", None), ("member", True)):
            self.reset_host()

            def compare(a, b):
                if hasattr(a, "identity") and a.identity[0] == kind:
                    return code
                return same(a, b)

            self.host.app.IsSame = compare
            result = self.probe()
            self.assertEqual(result["steps"], [1, 2, 3])
            self.assertTrue(result["membership_verified"])
            self.assertFalse(result["binding_verified"])
            self.assertEqual(result["member_identity_verified"], kind != "member")
            self.assertEqual(result["contour_identity_verified"], kind != "contour")
            self.assertEqual(result["failures"], [])
            self.assertTrue(any([code, code] in row for e in self.host.events for row in
                                (e.get("member_identity", []) + [e.get("contour_identity", [])])))

    def test_contradictory_positive_is_not_overridden_by_matching_keys(self):
        def selected(index, key):
            obj = self.selected(index, key)
            if key == 4:
                obj.identity = self.contours[1].identity
            return obj
        self.manager.GetSelectedObject6 = selected
        self.rejected("step[1].readback[4][1]")
        self.assertEqual(len([e for e in self.host.calls if e[0] == "select"]), 1)

    def test_actual_contour_membership_each_step_and_each_filter(self):
        for replacement in (0, 1, 3):
            for mark in (-1, 4):
                self.reset_host()

                def selected(index, key):
                    obj = self.selected(index, key)
                    if len(self.chosen) == 2 and key == mark and obj.identity == self.contours[2].identity:
                        return proxy(self.contours[replacement])
                    return obj

                self.manager.GetSelectedObject6 = selected
                self.rejected("step[2].readback")
                self.assertEqual(self.host.calls[-2:], [("clear", True), ("close", False)])
                self.assertEqual(len([e for e in self.host.calls if e[0] == "select"]), 2)

    def test_recheck_owner_closure_count_and_keys_of_every_selected_contour(self):
        for change in (
            lambda c: setattr(c, "Sketch", object()),
            lambda c: setattr(c, "IsClosed", False),
            lambda c: setattr(c, "GetSketchSegmentsCount", True),
            lambda c: setattr(c, "GetSketchSegments", None),
            lambda c: setattr(c.GetSketchSegments[0], "GetSketch", object()),
            lambda c: setattr(c.GetSketchSegments[0], "GetID", (998, 999)),
            lambda c: setattr(c.GetSketchSegments[0], "GetType", True),
            lambda c: c.GetSketchSegments.__setitem__(0, c.GetSketchSegments[1]),
            lambda c: setattr(c.GetSketchSegments[0], "identity", self.contours[0].GetSketchSegments[0].identity),
        ):
            self.reset_host()

            def selected(index, key):
                obj = self.selected(index, key)
                if len(self.chosen) == 3 and index == 1 and key == -1:
                    change(obj)
                return obj
            self.manager.GetSelectedObject6 = selected
            result = self.rejected("step[3].readback[-1][1]")
            self.assertEqual(result["steps"], [1, 2])
            self.assertEqual(self.manager.changes, [True, False])

    def test_reject_incomplete_or_wrong_original_membership_before_selection(self):
        for change in (
            lambda: setattr(self.contours[1], "IsClosed", False),
            lambda: self.contours.__setitem__(3, self.contours[1]),
            lambda: self.contours.pop(),
            lambda: setattr(self.contours[2].GetSketchSegments[0], "GetSketch", object()),
            lambda: setattr(self.contours[3].GetSketchSegments[0], "GetID", (71, 72)),
        ):
            self.reset_host()
            change()
            self.rejected("original-contours")
            self.assertEqual(self.host.calls, [("open", "resolved", True), ("close", False)])

    def test_wrong_mark_type_or_count_stops_without_retry(self):
        for field, value in (("kind", 95), ("mark", 0), ("kind", "96"), ("mark", True)):
            self.reset_host()
            setattr(self.manager, field, value)
            self.rejected("step[1].readback")
            self.assertEqual(self.host.calls[-2:], [("clear", True), ("close", False)])
        self.reset_host()
        self.manager.GetSelectedObjectCount2 = lambda key: 0 if key == 4 else len(self.chosen)
        self.rejected("step[1].readback")

    def test_partial_select_preserves_raw_error_and_restores(self):
        def broken(append, data):
            self.select(2, append, data)
            raise RuntimeError("after append")

        self.contours[2].Select2 = broken
        self.rejected("step[2].Select2")
        self.assertEqual(self.host.calls[-2:], [("clear", True), ("close", False)])
        self.assertTrue(any(e.get("selection_returned") == dict(error="RuntimeError", message="after append")
                            for e in self.host.events))
        self.assertEqual(self.manager.changes, [True, False])

    def test_never_clear_incoming_selection_and_never_discard_changed_part(self):
        self.chosen.append(self.contours[1])
        self.rejected("open")
        self.assertEqual(self.host.calls, [("open", "resolved", True), ("close", False)])
        self.reset_host()

        def dirty(append, data):
            self.host.doc.GetSaveFlag = True
            return self.select(3, append, data)
        self.contours[3].Select2 = dirty
        result = self.rejected("step[1].readback")
        self.assertIn("close", [f["stage"] for f in result["failures"]])
        self.assertEqual(self.host.calls[-1], ("clear", True))
        self.assertEqual(self.manager.changes, [True, False])

    def test_wrong_file_or_busy_host_cannot_open(self):
        original = self.host.sha
        self.host.sha = "0"*64
        self.rejected("input")
        self.assertFalse(self.host.calls)
        self.host.sha = original
        self.reset_host()
        self.host.app.GetDocumentCount = 1
        self.rejected("host")
        self.assertFalse(self.host.calls)

    def test_asymmetric_foreign_positive_stops_even_with_matching_members(self):
        unexpected = self.host.sketch.GetSketchSegments[0]  # second hole
        wanted = self.contours[3].GetSketchSegments[0].identity

        def compare(left, right):
            if self.chosen and left is unexpected and getattr(right, "identity", None) == wanted:
                return 1
            return same(left, right)

        self.host.app.IsSame = compare
        self.rejected("step[1].readback[-1][1]")
        self.assertTrue(any([0, 1] in row for e in self.host.events for row in e.get("member_identity", [])))

    def test_inconsistent_stamp_prevents_next_append(self):
        def changed(append, data):
            self.host.doc.GetUpdateStamp += 1
            return self.select(2, append, data)
        self.contours[2].Select2 = changed
        self.rejected("step[2].readback")
        self.assertEqual(sum(event[0] == "select" for event in self.host.calls), 2)
        self.assertEqual(self.host.calls[-2:], [("clear", True), ("close", False)])
        self.assertFalse(self.manager.enabled)

    def test_preserve_existing_contour_mode_and_never_select_the_whole_sketch(self):
        self.manager.enabled = True
        self.assertTrue(self.probe()["binding_verified"])
        self.assertEqual(self.manager.changes, [])
        self.assertEqual([e["role"] for e in self.host.events if "intent" in e], list(gate.TARGET))
