"""Portable validation of isolated slot geometry, controls, and native receipts."""

from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests.test_detailing_slot_runner import load


worker = load("verify-detailing-slot-autoinsert.py")


class SlotAutoInsertTests(unittest.TestCase):
    def test_slot_arc_selection_and_expected_view_matrices(self):
        for values, result in (
            ([-.006, 0, 0, 0, 0, 1, .003], "left-base"),
            ([.006, 0, .01, 0, 0, -1, .003], "right-top"),
            ([.006, 0, -.01, 0, 0, 1, .003], "right-bottom"),
            ([.006, 0, 0, 0, 1, 0, .003], None),
            ([.006, 0, 0, 0, 0, 1, .004], None),
        ):
            self.assertEqual(worker.arc_identity(values), result)
        for key, matrix in worker.ORIENTATIONS.items():
            self.assertEqual(worker.orientation(matrix), key)

    def row(self, enabled, marks):
        inventory = dict(sheet=dict(projection="first-angle"), drafting_standard=7,
                         views={"front": dict(view=dict(configuration="Default", transform=worker.FRONT), marks=marks),
                                "top": dict(view=dict(configuration="Default", transform=worker.TOP), marks=[])})
        expected = worker.desired_options(enabled)
        return dict(enabled=enabled, defaults_after=expected, defaults_after_view=deepcopy(expected),
                    reopened_options=deepcopy(expected), immediate=deepcopy(inventory),
                    after_rebuild=deepcopy(inventory), after_save=deepcopy(inventory), reopened=deepcopy(inventory))

    def test_comparison_requires_actual_attached_marks_and_no_off_or_side_marks(self):
        mark = dict(name="marker", annotation_type=13, dangling=False, position_m=[0.1, 0.1, 0],
                    attachments=[dict(entity_type=1, slot_rim_ids=["right-base"], method="view-correspondence")])
        off = self.row(False, [])
        on = self.row(True, [mark])
        self.assertEqual(worker.compare_cases([off, on])["verdict"], "confirmed")
        self.assertEqual(worker.compare_cases([off, self.row(True, [])])["verdict"], "not-triggered")
        for changes in ({"dangling": True}, {"attachments": []}, {"annotation_type": 1},
                        {"attachments": [dict(entity_type=1, slot_rim_ids=[])]}):
            self.assertEqual(worker.compare_cases([off, self.row(True, [{**mark, **changes}])])["verdict"],
                             "unexpected-or-unproven")
        self.assertEqual(worker.compare_cases([self.row(False, [mark]), on])["verdict"], "unexpected-or-unproven")
        on["immediate"]["views"]["top"]["marks"] = [mark]
        self.assertEqual(worker.compare_cases([off, on])["verdict"], "unexpected-or-unproven")

    def test_other_sources_wrong_native_types_or_lost_attachments_fail(self):
        for value in (True, 0):
            entry = self.row(False, [])
            entry["reopened_options"]["auto_center_marks.part_holes"] = value
            with self.assertRaisesRegex(RuntimeError, "isolate"):
                worker.compare_cases([entry, self.row(True, [])])
        mark = dict(name="marker", annotation_type=13, dangling=False, position_m=[.1, .1, 0],
                    attachments=[dict(entity_type=1, slot_rim_ids=["right-base"])])
        on = self.row(True, [mark])
        on["reopened"]["views"]["front"]["marks"][0]["attachments"][0]["slot_rim_ids"] = ["left-base"]
        self.assertEqual(worker.compare_cases([self.row(False, []), on])["verdict"], "unexpected-or-unproven")

    def test_unmarked_immediate_with_later_marks_reports_creation_timing(self):
        later = dict(name="marker", annotation_type=13, dangling=False, position_m=[.1, .1, 0],
                     attachments=[dict(entity_type=1, slot_rim_ids=["right-base"])])
        on = self.row(True, [later])
        on["immediate"]["views"]["front"]["marks"] = []
        report = worker.compare_cases([self.row(False, []), on])
        self.assertEqual(report["verdict"], "confirmed")
        self.assertEqual(report["first_observed"], "after_rebuild")
        self.assertEqual(report["counts"]["on"]["immediate"]["front"], 0)
        self.assertEqual(report["counts"]["on"]["reopened"]["front"], 1)
        on["after_rebuild"]["views"]["front"]["marks"] = []
        on["after_save"]["views"]["front"]["marks"] = []
        self.assertEqual(worker.compare_cases([self.row(False, []), on])["first_observed"], "reopened")

    def test_doc_close_allows_only_exact_source_to_remain_or_unload(self):
        drawing = SimpleNamespace(GetTitle=lambda: "drawing")
        part = SimpleNamespace(GetPathName=lambda: "known.sldprt")
        wrong = SimpleNamespace(GetPathName=lambda: "unrelated.sldprt")
        app = SimpleNamespace(CloseDoc=lambda title: self.assertEqual(title, "drawing"))
        with patch.object(worker.os.path, "samefile", side_effect=lambda left, right: left == right):
            for remaining in ([], [part]):
                live = dict(document=drawing, foreground=part)
                with patch.object(worker, "native_catalog", return_value=remaining):
                    self.assertTrue(worker.close(app, live, "known.sldprt")["drawing_closed"])
                self.assertIsNone(live["document"])
                self.assertIs(live["foreground"], part if remaining else None)
            with patch.object(worker, "native_catalog", return_value=[wrong]):
                with self.assertRaisesRegex(RuntimeError, "unexpected unrelated"):
                    worker.close(app, dict(document=drawing, foreground=part), "known.sldprt")

    def test_trace_refuses_direct_annotation_insert(self):
        for api in ("IDrawingDoc.InsertCenterMark", "IView.AutoInsertCenterMarks2", "InsertModelAnnotations3"):
            with self.subTest(api=api), self.assertRaisesRegex(RuntimeError, "direct annotation insertion"):
                worker.verify_trace([dict(event="swcli.native-call", worker_pid=123, call=api)], {}, 123)


if __name__ == "__main__":
    unittest.main()
