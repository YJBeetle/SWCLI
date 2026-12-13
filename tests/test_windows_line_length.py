"""Public length host controls against the two-line native trial specimen."""
from contextlib import redirect_stderr
import io
import json
import os
from types import SimpleNamespace as NS
import unittest
from unittest import mock

from swcli.hosts import windows_line_constraints as lines
from swcli.hosts import windows_line_length as length
from swcli.hosts.native_trace import trace_native_request
from swcli.line_length import check_length
from test_sketch_distance_trial import Part


class GeneratedPart(Part):
    def __init__(self):
        super().__init__()
        self.app.RevisionNumber = "33.5.0"
        self.app.SetUserPreferenceToggle = mock.Mock(side_effect=AssertionError("preference write"))
        self.doc.GetSaveFlag = True
        self.doc.GetBodies2 = lambda *args: []
        self.doc.EditRebuild3 = mock.Mock(spec=[], return_value=True)
        self.feature.Select2 = mock.Mock(return_value=True)
        self.target = mock.Mock()

    def add_dimension(self, *args):
        super().add_dimension()
        ends = (self.h.GetStartPoint2, self.h.GetEndPoint2)
        for point in ends:
            point._oleobj_ = True
        self.distance.GetEntitiesCount = 2
        self.distance.GetEntitiesType = (2, 2)
        self.distance.GetEntities = ends
        self.distance.GetDefinitionEntities2 = ends[::-1]
        self.doc.GetUpdateStamp += 1
        return self.display

    def set_value(self, value, which, options):
        self.value = value
        self.h.GetStartPoint2.X = self.h.GetEndPoint2.X - value
        self.doc.GetUpdateStamp += 1
        return 0

    def write(self, stamp=1):
        return length.drive_line_length(self.app, self.doc, self.feature, stamp, self.target)

    def inspect(self):
        return length.inspect_line_length(self.app, self.doc, self.feature)

    def reopen(self):
        self.add_dimension()
        self.set_value(.011, 1, None)
        self.doc.GetPathName = "generated.SLDPRT"
        self.doc.IsOpenedReadOnly = True
        self.doc.GetSaveFlag = False
        self.h.GetID = (99, 0)
        self.lines.reverse()
        self.relations.reverse()


class LineLengthTests(unittest.TestCase):
    def setUp(self):
        for module, kwargs in (
                (length, dict(_variant=lambda kind, value: value,
                              _annotation_location=lambda app, sketch, x, y: (x, y, 0))),
                (lines, dict(_native_windows=lambda: True, _running_command=lambda app: dict(ui_active=False),
                             _diagnose_features=lambda *args: dict(healthy=True, truncated=False)))):
            patch = mock.patch.multiple(module, **kwargs)
            patch.start()
            self.addCleanup(patch.stop)

    def test_live_and_reopened_observations(self):
        part = GeneratedPart()
        edited = part.write()
        self.assertTrue(edited["ok"], edited)
        self.assertTrue(edited["modification_may_have_happened"])
        self.assertEqual(edited["initial_length_mm"], length.INITIAL_MM)
        self.assertEqual(edited["setter_status"], 0)
        self.assertIs(edited["rebuilt"], True)
        self.assertEqual(edited["update_stamp"], 3)
        part.doc.AddHorizontalDimension2.assert_called_once()
        part.dimension.SetSystemValue3.assert_called_once_with(.011, 1, None)
        part.doc.EditRebuild3.assert_called_once()
        self.assertEqual({c.args[0] for c in part.target.call_args_list}, {1, 2, 3})
        part.app.SetUserPreferenceToggle.assert_not_called()
        live = part.inspect()
        other = GeneratedPart()
        other.reopen()
        reopened = other.inspect()
        for reply in (edited, live, reopened):
            self.assertTrue(reply["ok"], reply)
            self.assertEqual(reply["relation_count"], 3)
            self.assertEqual(reply["horizontal"], edited["horizontal"])
            self.assertEqual(reply["vertical"], edited["vertical"])
            check_length(reply)
            json.dumps(reply, allow_nan=False)
        self.assertFalse(reopened["modification_may_have_happened"])
        self.assertFalse(lines.inspect_constraints(other.app, other.doc, other.feature)["ok"])
        other.feature.Select2.assert_not_called()
        other.doc.AddHorizontalDimension2.assert_not_called()
        other.dimension.SetSystemValue3.assert_not_called()
        other.doc.EditRebuild3.assert_not_called()
        other.app.GetUserPreferenceToggle.assert_not_called()

    def test_trace_has_one_bounded_edit_and_no_preference_writes(self):
        part = GeneratedPart()
        trace = io.StringIO()
        with mock.patch.dict(os.environ, SWCLI_TRACE_NATIVE_CALLS="1"), redirect_stderr(trace):
            with trace_native_request("write", length.CREATE):
                self.assertTrue(part.write()["ok"])
            with trace_native_request("read", length.INSPECT):
                self.assertTrue(part.inspect()["ok"])
        rows = [json.loads(line) for line in trace.getvalue().splitlines()]
        calls = [r for r in rows if r.get("phase") == "begin"]
        self.assertEqual([r["call"] for r in calls if r["stage"] == "line-length"], [
            "GetUserPreferenceToggle.swInputDimValOnCreate", "ModelDoc2.EditSketch",
            "GetUserPreferenceToggle.swInputDimValOnCreate", "ModelDoc2.AddHorizontalDimension2",
            "SketchManager.InsertSketch(exit)", "GetUserPreferenceToggle.swInputDimValOnCreate",
            "Dimension.SetSystemValue3"])
        for request, distance_reads, value_reads in (("write", 2, 3), ("read", 1, 1)):
            names = [r["call"] for r in calls if r["request_id"] == request]
            self.assertEqual(names.count("GetDisplayDimension"), distance_reads)
            self.assertEqual(names.count("IDimension.GetSystemValue3"), value_reads)
            self.assertEqual(names.count("EditRebuild3"), int(request == "write"))
            self.assertFalse(any("SetUserPreference" in n for n in names))

    def test_read_only_preflight_refusals(self):
        for issue in ("prompt", "unknown", "saved", "readonly", "wrong-host", "body", "stale",
                      "lease", "existing", "foreign", "geometry", "selection", "wrong-config", "clean"):
            with self.subTest(issue=issue):
                p = GeneratedPart()
                if issue == "prompt":
                    p.app.GetUserPreferenceToggle.return_value = True
                elif issue == "unknown":
                    p.app.GetUserPreferenceToggle.return_value = 0
                elif issue == "saved":
                    p.doc.GetPathName = "model.SLDPRT"
                elif issue == "readonly":
                    p.doc.IsOpenedReadOnly = True
                elif issue == "wrong-host":
                    p.app.RevisionNumber = "33.4.0"
                elif issue == "body":
                    p.doc.GetBodies2 = lambda *args: [object()]
                elif issue == "stale":
                    p.doc.GetUpdateStamp += 1
                elif issue == "lease":
                    p.target.side_effect = RuntimeError("expired")
                elif issue == "existing":
                    p.feature.GetFirstDisplayDimension = p.display
                elif issue == "foreign":
                    p.doc.FirstFeature = NS(**vars(p.feature))
                elif issue == "geometry":
                    p.h.GetStartPoint2.X += .0001
                elif issue == "selection":
                    p.selection.GetSelectedObjectCount2 = lambda mark: 1
                elif issue == "wrong-config":
                    p.doc.GetConfigurationNames = ["Alternate"]
                else:
                    p.doc.GetSaveFlag = False
                result = p.write()
                self.assertFalse(result["ok"])
                self.assertFalse(result["modification_may_have_happened"])
                if issue == "prompt":
                    self.assertEqual(result["error"]["type"], "DimensionPromptEnabled")
                p.feature.Select2.assert_not_called()
                p.doc.AddHorizontalDimension2.assert_not_called()
                p.app.SetUserPreferenceToggle.assert_not_called()

    def test_edit_failure_preserves_first_error_and_partial_mutation(self):
        for issue in ("selection", "prompt", "expired", "cleanup"):
            with self.subTest(issue=issue):
                p = GeneratedPart()
                if issue == "selection":
                    p.selection.GetSelectedObject6 = lambda *args: p.v
                elif issue == "prompt":
                    p.app.GetUserPreferenceToggle.side_effect = [False, True]
                elif issue == "expired":
                    p.target.side_effect = [None, None, None, RuntimeError("expired in edit")]
                else:
                    p.doc.AddHorizontalDimension2.side_effect = RuntimeError("creation failed")
                    p.drawing.InsertSketch = mock.Mock(side_effect=RuntimeError("cleanup failed"))
                result = p.write()
                self.assertFalse(result["ok"])
                self.assertTrue(result["modification_may_have_happened"])
                if issue == "cleanup":
                    self.assertEqual(result["error"]["message"], "creation failed")
                    self.assertEqual(result["warnings"][0]["message"], "cleanup failed")
                    p.drawing.InsertSketch.assert_called_once_with(True)
                else:
                    self.assertIsNone(p.drawing.ActiveSketch)
                    p.doc.AddHorizontalDimension2.assert_not_called()
                p.dimension.SetSystemValue3.assert_not_called()
                p.app.SetUserPreferenceToggle.assert_not_called()

    def test_bad_distance_binding_cannot_drive_or_pass_readback(self):
        for issue in ("edge", "wrong-end", "suppressed", "foreign", "wrong-definition", "duplicate",
                      "wrong-display", "extra", "driven", "foreign-owner", "equation", "design", "direction"):
            def damage(p):
                r = p.distance
                if issue == "edge":
                    r.GetEntitiesCount, r.GetEntitiesType, r.GetEntities = 1, (3,), (p.h,)
                elif issue == "wrong-end":
                    r.GetEntities = (p.h.GetStartPoint2,) * 2
                elif issue == "suppressed":
                    r.Suppressed = True
                elif issue == "foreign":
                    r.GetDisplayDimension.GetDimension2 = lambda i: NS(**vars(p.dimension))
                elif issue == "wrong-definition":
                    r.GetDefinitionEntities2 = (p.h.GetEndPoint2,) * 2
                elif issue == "duplicate":
                    p.relations[1] = r
                elif issue == "wrong-display":
                    r.GetDisplayDimension.Type2 = 12
                elif issue == "extra":
                    p.feature.GetNextDisplayDimension = lambda d: d
                elif issue == "driven":
                    p.dimension.DrivenState = 1
                elif issue == "foreign-owner":
                    p.dimension.GetFeatureOwner = object()
                elif issue == "equation":
                    p.doc.GetEquationMgr = NS(GetCount=1, Equation=lambda index: '"D1@Sketch1"=1')
                elif issue == "design":
                    p.dimension.IsDesignTableDimension = True
                else:
                    p.h.GetEndPoint2.Y += .0001

            with self.subTest(issue=issue):
                p = GeneratedPart()

                def add(*args):
                    p.add_dimension()
                    damage(p)
                    return p.display

                p.doc.AddHorizontalDimension2.side_effect = add
                self.assertFalse(p.write()["ok"])
                p.dimension.SetSystemValue3.assert_not_called()
                other = GeneratedPart()
                other.reopen()
                damage(other)
                self.assertFalse(other.inspect()["ok"])

    def test_no_retry_or_acceptance_after_false_success(self):
        for issue in ("status", "bool", "no-motion", "wrong-end", "vertical", "rebuild", "pending", "lease"):
            with self.subTest(issue=issue):
                p = GeneratedPart()

                def setter(*args):
                    p.set_value(*args)
                    if issue == "no-motion":
                        p.h.GetStartPoint2.X = .002
                    elif issue == "wrong-end":
                        p.h.GetStartPoint2.X = .002
                        p.h.GetEndPoint2.X = .013
                    elif issue == "vertical":
                        p.v.GetEndPoint2.Y += .0001
                    elif issue == "rebuild":
                        p.doc.EditRebuild3.return_value = False
                    elif issue == "pending":
                        p.doc.Extension.NeedsRebuild2 = 1
                    elif issue == "lease":
                        p.target.side_effect = RuntimeError("lease lost after setter")
                    return {"status": 1, "bool": False}.get(issue, 0)

                p.dimension.SetSystemValue3.side_effect = setter
                result = p.write()
                self.assertFalse(result["ok"])
                self.assertTrue(result["modification_may_have_happened"])
                p.dimension.SetSystemValue3.assert_called_once()
                p.doc.AddHorizontalDimension2.assert_called_once()
                if issue in ("status", "bool", "lease"):
                    p.doc.EditRebuild3.assert_not_called()
