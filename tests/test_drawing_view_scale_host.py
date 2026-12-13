"""Native boundary checks for a single independent right view at 1:1."""
from contextlib import redirect_stderr
from copy import copy, deepcopy
import io
import json
import os
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import test_drawing_view_move as move_fixture
from swcli.hosts.native_trace import trace_native_request
from swcli.hosts import windows_drawing_view as host


class ScaleHost(unittest.TestCase):
    def setUp(self):
        trial = move_fixture.TrialTests()
        trial.setUp()
        f = trial.f
        self.doc = f.doc
        self.sheet = f.doc.GetCurrentSheet
        self.right = f.views[2]
        self.right.Type = 7
        self.right.UseSheetScale = True
        self.params = (f.app, f.doc, f.part, self.sheet, host._source(f.part), str(f.path), False)
        self.before, self.view = host.observe(self.params)
        self.mutation = dict(attempted=False, may_have_changed=False, native_succeeded=False)
        self.events = []
        self.put = Mock(side_effect=self.resize)
        self.recheck = Mock(side_effect=lambda: self.events.append("admission"))
        self.rebuild = Mock(side_effect=lambda: self.events.append("rebuild") or True)
        self.doc.EditRebuild3 = lambda: self.rebuild()

    def resize(self, view):
        self.assertIs(view, self.right)
        self.assertTrue(self.mutation["attempted"] and self.mutation["may_have_changed"])
        self.assertFalse(self.mutation["native_succeeded"])
        self.events.append("put")
        view.UseSheetScale = False
        view.ScaleDecimal = 1.
        view.ScaleRatio = [1., 1.]
        view.GetOutline = [.1403, .1058, .1567, .1442]
        view.ModelToViewTransform.ArrayData[9:13] = [.1525, .125, 0., 1.]
        self.doc.GetSaveFlag = True

    def apply(self):
        with patch.object(host, "_put_scale", self.put), patch.object(host, "_put") as move:
            try:
                return host.scale(self.params, self.before, self.view, self.mutation, self.recheck)
            finally:
                move.assert_not_called()

    def test_exact_native_property_and_dispatch_value(self):
        dispatch = Mock()
        dispatch.GetIDsOfNames.return_value = 29
        with patch.dict(sys.modules, pythoncom=SimpleNamespace(DISPATCH_PROPERTYPUT=4)):
            host._put_scale(SimpleNamespace(_oleobj_=dispatch))
        dispatch.GetIDsOfNames.assert_called_once_with("ScaleDecimal")
        dispatch.Invoke.assert_called_once_with(29, 0, 4, False, 1.)
        self.assertIs(type(dispatch.Invoke.call_args.args[-1]), float)

    def test_only_one_write_and_rebuild_then_read_only_observation(self):
        before = deepcopy(self.before)
        result = self.apply()
        self.assertEqual(before, self.before)
        self.assertTrue(all(self.mutation.values()))
        self.assertEqual(self.events, ["admission", "put", "rebuild"])
        self.put.assert_called_once_with(self.view)
        self.assertEqual(result["sheet"], before["sheet"])
        self.assertEqual(result["views"][0]["scale"], [1., 1.])
        with self.assertRaises(RuntimeError):
            host.observe(self.params)  # Already independent, so no writable position ticket.
        self.doc.GetSaveFlag = False
        self.doc.IsOpenedReadOnly = True
        reopened = (*self.params[:-1], True)
        self.assertEqual(host.observe(reopened)[0], result)
        with self.assertRaises(ValueError):
            host.observe(reopened, moved=True)
        self.params = reopened
        self.assertRaises(RuntimeError, self.apply)
        self.put.assert_called_once()

    def test_trace_has_one_rebuild_with_nested_member_read(self):
        log = io.StringIO()
        with patch.dict(os.environ, SWCLI_TRACE_NATIVE_CALLS="1"), redirect_stderr(log):
            with trace_native_request("scale-1", "drawing.view.scale"):
                self.apply()
        events = [json.loads(line) for line in log.getvalue().splitlines()]
        writes = [(e["stage"], e["call"], e["phase"]) for e in events
                  if e["call"].endswith(".put") or e["call"] == "EditRebuild3"]
        self.assertEqual(writes, [
            ("view-scale", "ScaleDecimal.put", "begin"), ("view-scale", "ScaleDecimal.put", "end"),
            ("drawing", "EditRebuild3", "begin"), ("read", "EditRebuild3", "begin"),
            ("read", "EditRebuild3", "end"), ("drawing", "EditRebuild3", "end")])

    def test_refuse_change_between_ticket_and_write(self):
        for item, field, bad in (
            (self.right, "PositionLocked", True), (self.right, "GetAlignment", 1),
            (self.right, "GetBaseView", object()), (self.right, "GetDependentViewCount", lambda *_: 1),
            (self.right, "ScaleDecimal", 2.000000001), (self.right, "UseSheetScale", 1),
            (self.right, "UseParentScale", 0), (self.right, "ScaleRatio", [4., 2.]),
            (self.right, "GetName2", "new"), (self.right, "GetTableAnnotationCount", 1),
            (self.right, "GetOutline", [.1363, .0908, .1607, .1591]),
            (self.doc, "GetViews", [[self.doc.GetFirstView, copy(self.right)]]),
            (self.doc, "GetViews", [[self.doc.GetFirstView, self.right, copy(self.right)]]),
            (self.sheet, "TitleBlock", object()),
        ):
            with self.subTest(field=field), patch.object(item, field, bad):
                self.assertRaises((RuntimeError, ValueError), self.apply)
        self.recheck.assert_not_called()
        self.recheck.side_effect = RuntimeError("expired")
        self.assertRaisesRegex(RuntimeError, "expired", self.apply)
        self.put.assert_not_called()
        self.rebuild.assert_not_called()
        self.assertFalse(any(self.mutation.values()))

    def test_put_raises_after_possible_change_no_retry(self):
        self.put.side_effect = RuntimeError("COM error")
        self.assertRaisesRegex(RuntimeError, "COM error", self.apply)
        self.put.assert_called_once()
        self.rebuild.assert_not_called()
        self.assertEqual(self.mutation, dict(attempted=True, may_have_changed=True, native_succeeded=False))

    def test_rebuild_failure_has_no_second_put(self):
        self.rebuild.side_effect = None
        self.rebuild.return_value = False
        self.assertRaisesRegex(RuntimeError, "rebuild", self.apply)
        self.put.assert_called_once()
        self.rebuild.assert_called_once()
        self.assertTrue(all(self.mutation.values()))

    def test_failed_readback_or_replaced_identity_does_not_retry(self):
        for item, field, bad in (
            ("right", "UseSheetScale", True), ("right", "UseSheetScale", 0),
            ("right", "UseParentScale", True), ("right", "ScaleRatio", [2., 2.]),
            ("right", "ScaleDecimal", True), ("right", "ScaleDecimal", 1.000000001),
            ("right", "GetName2", "other"), ("right", "Position", [.1495, .125]),
            ("right", "GetOutline", [.1403, .1058, .1568, .1442]),
            ("right", "ModelToViewTransform", SimpleNamespace(ArrayData=self.before["views"][0]["transform"])),
            ("sheet", "GetProperties2", [6, 13, 1, 1, 0, .297, .21, 1]),
            ("doc", "GetViews", None),
        ):
            with self.subTest(field=field):
                trial = ScaleHost()
                trial.setUp()

                def drift(view):
                    trial.resize(view)
                    value = [[trial.doc.GetFirstView, copy(view)]] if field == "GetViews" else bad
                    setattr(getattr(trial, item), field, value)

                trial.put.side_effect = drift
                self.assertRaises((RuntimeError, ValueError), trial.apply)
                trial.put.assert_called_once()
                trial.rebuild.assert_called_once()
                self.assertTrue(all(trial.mutation.values()))
