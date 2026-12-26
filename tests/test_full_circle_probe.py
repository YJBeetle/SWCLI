"""Offline negative controls for the isolated native full-circle probe."""
import math
from pathlib import Path
from runpy import run_path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

probe = run_path(str(Path(__file__).resolve().parents[1] / "scripts/ci/verify_full_circle.py"))
centers = probe["ring_centers"]
verify = probe["verify_centers"]


class PatternData(SimpleNamespace):
    def __init__(self, seed, axis):
        settings = probe["full_settings"](20)
        super().__init__(count=settings.pop("TotalInstances"), **settings, Axis=axis, PatternFeatureArray=[seed],
                         AccessSelections=Mock(return_value=True), ReleaseSelectionAccess=Mock(),
                         GetPatternFeatureCount=1, GetPatternFaceCount=0, GetPatternBodyCount=0,
                         GetSkippedItemCount=0, put=Mock(side_effect=lambda value: value))

    @property
    def TotalInstances(self):
        return self.count

    @TotalInstances.setter
    def TotalInstances(self, value):
        self.count = self.put(value)


class FullCircleProbeTests(unittest.TestCase):
    def test_translated_quarter_turn_without_closing_duplicate(self):
        expected = centers((2, 3), (2, 8), 4, 1, 8)
        verify([(7, 3), (2, 8), (-3, 3), (2, -2)], expected)
        for bad in (expected[:-1], expected + expected[:1], [expected[0]] + expected[:-1]):
            with self.assertRaises(ValueError):
                verify(bad, expected)

    def test_geometric_preconditions(self):
        for count, radius, outer in ((True, 1, 10), (1, 1, 10), (30, 2, 20),
                                     (20, 1, 11), (20, math.nan, 15), (2, 0, 15)):
            with self.subTest(count=count, radius=radius), self.assertRaises(ValueError):
                centers((0, 0), (10, 0), count, radius, outer)

    def test_settings_use_total_angle(self):
        for n in (7, 20, 30):
            settings = probe["full_settings"](n)
            self.assertEqual(settings["TotalInstances"], n)
            self.assertIs(settings["EqualSpacing"], True)
            self.assertEqual(settings["Spacing"], math.tau)

    def test_definition_release_and_rebound_axis(self):
        check = probe["verify_definition"]
        seed, axis = object(), object()
        data = PatternData(seed, axis)
        feature = SimpleNamespace(GetTypeName2="CirPattern", GetDefinition=data)
        app = SimpleNamespace(IsSame=lambda a, b: int(a is b))
        with patch.dict(check.__globals__, _null_dispatch=lambda: None,
                        resolve_verified_reference=lambda ext, ref: axis):
            def run():
                check(app, SimpleNamespace(Extension=object()), feature, seed, b"id", 20, Mock())
            run()
            for field, value in (("Axis", object()), ("PatternFeatureArray", [object()]),
                                 ("GetSkippedItemCount", 1), ("EqualSpacing", False),
                                 ("Spacing", math.tau / 20), ("TotalInstances", 20.0)):
                original = getattr(data, field)
                setattr(data, field, value)
                with self.subTest(field=field), self.assertRaises(ValueError):
                    run()
                setattr(data, field, original)
            self.assertEqual(data.ReleaseSelectionAccess.call_count, 7)


class FullCircleEditTests(unittest.TestCase):
    def setUp(self):
        self.edit = probe["edit_count"]
        self.app = SimpleNamespace(IsSame=lambda a, b: int(a is b))
        self.doc = SimpleNamespace(Extension=object(), EditRebuild3=Mock())
        self.seed, self.axis, self.null = object(), object(), object()
        self.data = PatternData(self.seed, self.axis)
        self.feature = SimpleNamespace(GetTypeName2="CirPattern", GetDefinition=self.data,
                                       ModifyDefinition=Mock(return_value=True))
        self.resolve = Mock(return_value=self.axis)
        self.record, self.guard = Mock(), Mock()
        patcher = patch.dict(self.edit.__globals__, _null_dispatch=lambda: self.null,
                             resolve_verified_reference=self.resolve)
        patcher.start()
        self.addCleanup(patcher.stop)

    def edit_count(self, count=20, target=30):
        self.edit(self.app, self.doc, self.feature, self.seed, b"axis", count, target, self.record, self.guard)

    def test_checks_before_setter_and_commit_then_hands_off_to_caller(self):
        ordered = Mock()
        ordered.attach_mock(self.guard, "guard")
        ordered.attach_mock(self.data.put, "put")
        ordered.attach_mock(self.feature.ModifyDefinition, "commit")
        self.edit_count()
        self.data.AccessSelections.assert_called_once_with(self.doc, self.null)
        self.assertEqual(self.resolve.call_args_list, [call(self.doc.Extension, b"axis")] * 2)
        self.record.assert_has_calls([call(setter_attempted=True, previous=20, target=30), call(staged=30)])
        self.record.assert_has_calls([call(commit_attempted=True), call(committed=True)])
        self.assertEqual(ordered.mock_calls, [call.guard(), call.put(30), call.guard(),
                                              call.commit(self.data, self.doc, self.null)])
        self.assertEqual(self.data.TotalInstances, 30)
        self.data.ReleaseSelectionAccess.assert_not_called()
        self.doc.EditRebuild3.assert_not_called()

    def test_bad_counts_or_no_change_stop_before_access(self):
        for bad in (True, 1, 61, 20.0, "20", None):
            for count, target in ((bad, 30), (20, bad)):
                with self.subTest(count=count, target=target), self.assertRaises(ValueError):
                    self.edit_count(count, target)
        with self.assertRaises(ValueError):
            self.edit_count(20, 20)
        self.data.AccessSelections.assert_not_called()
        self.data.put.assert_not_called()
        self.feature.ModifyDefinition.assert_not_called()
        self.data.ReleaseSelectionAccess.assert_not_called()

    def test_old_definition_and_scope_must_match_before_setter(self):
        changes = [(key, not value) for key, value in probe["full_settings"](20).items() if type(value) is bool]
        changes.extend([("Spacing", math.tau / 20), ("count", 21), ("count", 20.0),
                        ("GetPatternFeatureCount", True), ("GetPatternFaceCount", 1),
                        ("GetPatternBodyCount", 1), ("GetSkippedItemCount", 1),
                        ("Axis", object()), ("PatternFeatureArray", [object()])])
        for name, value in changes:
            with self.subTest(field=name, value=value), patch.object(self.data, name, value):
                self.data.ReleaseSelectionAccess.reset_mock()
                with self.assertRaises(ValueError):
                    self.edit_count()
                self.data.ReleaseSelectionAccess.assert_called_once_with()
                self.data.put.assert_not_called()
                self.feature.ModifyDefinition.assert_not_called()

    def test_staged_definition_rechecks_axis_even_with_correct_count(self):
        self.resolve.side_effect = [self.axis, object()]
        with self.assertRaisesRegex(ValueError, "axis or seed"):
            self.edit_count()
        self.data.put.assert_called_once_with(30)
        self.guard.assert_called_once_with()
        self.feature.ModifyDefinition.assert_not_called()
        self.data.ReleaseSelectionAccess.assert_called_once_with()

    def test_failed_access_does_not_release(self):
        self.data.AccessSelections.return_value = False
        with self.assertRaises(ValueError):
            self.edit_count()
        self.data.ReleaseSelectionAccess.assert_not_called()
        self.data.put.assert_not_called()
        self.feature.ModifyDefinition.assert_not_called()

    def test_stale_target_before_setter_or_before_commit_releases(self):
        for phase in (0, 1):
            with self.subTest(phase=phase):
                self.guard.side_effect = [None] * phase + [RuntimeError("stale target")]
                self.data.ReleaseSelectionAccess.reset_mock()
                with self.assertRaisesRegex(RuntimeError, "stale target"):
                    self.edit_count()
                self.assertEqual(self.data.put.call_count, phase)
                self.data.ReleaseSelectionAccess.assert_called_once_with()
                self.feature.ModifyDefinition.assert_not_called()

    def test_setter_exception_or_wrong_readback_releases_without_commit(self):
        for value, error in ((RuntimeError("setter"), RuntimeError), (20, ValueError), (30.0, ValueError)):
            with self.subTest(value=value):
                self.data.count = 20
                self.data.put.reset_mock()
                self.data.put.side_effect = [value]
                self.data.ReleaseSelectionAccess.reset_mock()
                with self.assertRaises(error):
                    self.edit_count()
                self.data.put.assert_called_once_with(30)
                self.data.ReleaseSelectionAccess.assert_called_once_with()
                self.feature.ModifyDefinition.assert_not_called()

    def test_attempted_commit_never_releases_or_retries(self):
        for value, error in ((False, ValueError), (1, ValueError), (RuntimeError("commit"), RuntimeError)):
            with self.subTest(value=value):
                self.data.count = 20
                self.data.put.reset_mock()
                self.feature.ModifyDefinition.reset_mock()
                self.feature.ModifyDefinition.side_effect = [value]
                with self.assertRaises(error):
                    self.edit_count()
                self.data.put.assert_called_once_with(30)
                self.feature.ModifyDefinition.assert_called_once_with(self.data, self.doc, self.null)
                self.data.ReleaseSelectionAccess.assert_not_called()
                self.doc.EditRebuild3.assert_not_called()
