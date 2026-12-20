"""Selection, document isolation, mutation evidence and one-shot native writes."""

from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swcli.hosts import windows_profile_extrusion as host
from test_material_profiles_api import REF, fixture, inspect


class Model:
    def __init__(self):
        ctx = fixture()
        self.ctx = ctx
        self.app, self.doc, self.profile = ctx.app, ctx.document, ctx.sketch_feature
        self.sketch = self.profile.GetSpecificFeature2
        self.profile.IsSuppressed = self.profile.IsFrozen = self.profile.IsRolledBack = False
        self.app.ActiveDoc = self.doc
        self.groups = inspect(ctx)["material_profiles"]
        self.selected = []
        self.doc.GetConfigurationCount = 1
        self.doc.GetSaveFlag = False
        self.doc.IsOpenedReadOnly = self.doc.IsOpenedViewOnly = False
        self.doc.ConfigurationManager = NS(ActiveConfiguration=NS(Name="default"))
        self.doc.GetBodies2 = Mock(return_value=[])
        self.doc.EditRebuild3 = Mock(spec=[], return_value=True)
        self.doc.ClearSelection2 = Mock(side_effect=lambda all_marks: self.selected.clear())
        self.sm = self.doc.SelectionManager = NS(
            EnableContourSelection=False, CreateSelectData=lambda: NS(Mark=0),
            GetSelectedObjectCount2=lambda mark: len(self.selected),
            GetSelectedObjectType3=lambda i, mark: 96, GetSelectedObjectMark=lambda i: 4,
            GetSelectedObject6=lambda i, mark: self.selected[i-1])
        self.contours = self.sketch.GetSketchContours
        segments = {s.GetID: s for s in self.sketch.GetSketchSegments}
        for c in self.contours:
            c.GetSketchSegments = [segments[s.GetID] for s in c.GetSketchSegments]
            c.GetSketchSegmentsCount = len(c.GetSketchSegments)
            c.Select2 = Mock(side_effect=lambda append, data, obj=c: self.select(obj, append, data))
        self.boss = NS(GetID=2, GetTypeName2="ICE", GetTypeName="Extrusion", Name="boss",
                       GetNextFeature=None, GetFirstSubFeature=None, GetNextSubFeature=None)
        self.definition = self.boss.GetDefinition = NS(
            GetDepth=lambda forward: 0.0055, ReverseDirection=False, BothDirections=False, IsThinFeature=False,
            FromType=0, GetEndCondition=lambda forward: 0, GetDraftWhileExtruding=lambda forward: False, Merge=True)
        self.write = Mock(side_effect=self.create)
        self.doc.FeatureManager = NS(FeatureExtrusion3=self.write)
        self.check = Mock()

    def select(self, obj, append, data):
        assert self.sm.EnableContourSelection and append and data.Mark == 4
        self.selected.append(obj)
        return True

    def create(self, *args):
        self.inputs = self.selected.copy()
        self.definition.ReverseDirection = args[2]
        self.doc.GetUpdateStamp = 14
        self.doc.GetSaveFlag = True
        self.profile.GetNextFeature = self.profile.GetOwnerFeature = self.boss
        return self.boss

    def run(self, holes=2, **kwargs):
        defaults = dict(scope=REF, profile_id=next(p["profile_id"] for p in self.groups
                                                   if len(p["hole_contour_ids"]) == holes),
                        depth_mm=5.5, reverse=False, check_target=self.check)
        return host.create_profile_boss(**vars(self.ctx), **{**defaults, **kwargs})


class TestProfileExtrusion(unittest.TestCase):
    def setUp(self):
        def stub(name, value):
            mock = patch.object(host, name, return_value=value)
            self.addCleanup(mock.stop)
            return mock.start()

        self.command = stub("_running_command", {"ui_active": False})
        self.rolled_back = False

        def diagnose(doc, maximum, *, observations):
            observations.append(dict(rolled_back=self.rolled_back))
            return dict(healthy=True, truncated=False, scanned_feature_count=1)

        self.diagnose = stub("_diagnose_features", None)
        self.diagnose.side_effect = diagnose
        self.proof = stub("verify_profile_solid", {"solid_body_count": 1})
        self.m = Model()

    def refused(self, m, **kw):
        result, feature = m.run(**kw)
        self.assertFalse(result["ok"], result)
        self.assertIsNone(feature)
        self.assertFalse(any(result["mutation"].values()))
        m.write.assert_not_called()
        m.doc.EditRebuild3.assert_not_called()
        return result

    def test_only_the_outer_and_its_circles_pass_the_last_native_check(self):
        for holes, indices, reverse in [(1, [1, 3], False), (2, [2, 0, 4], True)]:
            m = Model()
            result, feature = m.run(holes, reverse=reverse)
            self.assertTrue(result["ok"], result)
            self.assertIs(feature, m.boss)
            self.assertTrue(all(result["mutation"].values()))
            self.assertEqual(result["selected_contour_count"], len(indices))
            self.assertEqual(result["final_update_stamp"], 14)
            self.assertIs(m.inputs[0], m.contours[indices[0]])
            self.assertEqual(set(map(id, m.inputs)), {id(m.contours[i]) for i in indices})
            m.write.assert_called_once()
            self.assertEqual(m.write.call_args[0][:6], (True, False, reverse, 0, 0, .0055))
            self.assertEqual(m.selected, [])
            self.assertIs(m.sm.EnableContourSelection, False)

    def test_bad_target_or_existing_body_refused_before_selection(self):
        for key, bad in (("IsOpenedReadOnly", True), ("IsOpenedViewOnly", True),
                         ("GetBodies2", lambda *a: (NS(),)), ("GetUpdateStamp", 13),
                         ("GetConfigurationCount", 2), ("GetBodies2", lambda *a: False)):
            m = Model()
            setattr(m.doc, key, bad)
            self.assertFalse(self.refused(m)["selection_attempted"])
        self.command.return_value = {"ui_active": True}
        self.refused(self.m)

    def test_reference_is_specific_to_document_sketch_and_session(self):
        for i in range(3):
            scope = list(REF)
            scope[i] += "2"
            result = self.refused(self.m, scope=tuple(scope))
            self.assertEqual(result["error"]["type"], "ProfileReferenceStale")
            self.assertFalse(result["selection_attempted"])
        self.m.selected.append(NS())
        self.refused(self.m)
        self.m.doc.ClearSelection2.assert_not_called()

    def test_rollback_or_suppressed_input_rejected_even_on_empty_part(self):
        self.rolled_back = True
        self.assertFalse(self.refused(self.m)["selection_attempted"])
        self.rolled_back = False
        self.m.profile.IsSuppressed = True
        self.assertFalse(self.refused(self.m)["selection_attempted"])

    def test_selection_rejects_wrong_type_mark_identity_duplicate_or_foreign_member(self):
        for key, bad in (("GetSelectedObjectType3", lambda i, mark: 9),
                         ("GetSelectedObjectMark", lambda i: 0),
                         ("GetSelectedObject6", lambda i, mark: self.m.contours[2]),
                         ("GetSelectedObject6", lambda i, mark: NS(_oleobj_=True))):
            m = Model()
            setattr(m.sm, key, bad)
            result = self.refused(m)
            self.assertFalse(result["selection_verified"])
            self.assertFalse(m.sm.EnableContourSelection)
            self.assertTrue(result["cleanup_errors"])
            self.assertEqual(len(m.selected), 3)
            m.doc.ClearSelection2.assert_not_called()

    def test_stale_selection_and_geometry_drift_do_not_write(self):
        for change in ("stamp", "member", "lease", "length", "body", "sketch"):
            m = Model()

            def interfere():
                if len(m.selected) != 3:
                    return
                if change == "stamp":
                    m.doc.GetUpdateStamp = 13
                elif change == "member":
                    c = m.contours[2]
                    c.GetSketchSegments[0] = NS(**vars(c.GetSketchSegments[0]))
                elif change == "length":
                    m.contours[2].GetSketchSegments[0].GetLength += 0.001
                elif change == "body":
                    m.doc.GetBodies2.return_value = [NS()]
                elif change == "sketch":
                    m.profile.GetSpecificFeature2 = NS()
                else:
                    raise ValueError("lease expired")

            m.check.side_effect = interfere
            result = self.refused(m)
            self.assertFalse(result["cleanup_errors"], change)

    def test_late_selection_or_document_change_prevents_native_write(self):
        for change in ("swap", "extra", "mark", "edit", "rollback", "tree", "suppressed", "frozen", "active"):
            m = Model()

            def change_at_final_check():
                # Inject after both member censuses, at the final target check.
                if m.check.call_count != 7:
                    return
                if change == "swap":
                    m.selected[0] = m.contours[1]
                elif change == "extra":
                    m.selected.append(m.contours[1])
                elif change == "mark":
                    m.sm.GetSelectedObjectMark = lambda i: 0
                elif change == "edit":
                    m.doc.SketchManager.ActiveSketch = m.sketch
                elif change == "rollback":
                    m.profile.IsRolledBack = True
                elif change == "tree":
                    m.profile.GetNextFeature = NS(IsRolledBack=True)
                elif change == "suppressed":
                    m.profile.IsSuppressed = True
                elif change == "frozen":
                    m.profile.IsFrozen = True
                else:
                    m.app.ActiveDoc = NS()

            with self.subTest(change=change):
                m.check.side_effect = change_at_final_check
                result = self.refused(m)
                self.assertFalse(result["selection_verified"])
                self.assertEqual(m.check.call_count, 7)
                if change in ("swap", "extra", "mark", "active", "edit"):
                    self.assertTrue(result["cleanup_errors"])
                    m.doc.ClearSelection2.assert_not_called()
                    self.assertTrue(m.selected)

    def test_extra_selection_before_validation_is_left_intact(self):
        m = self.m
        def interfere():
            if len(m.selected) == 3:
                m.selected.append(m.contours[1])
        m.check.side_effect = interfere
        result = self.refused(m)
        self.assertIn("selection count", result["error"]["message"])
        self.assertIn("unexpected selection", result["cleanup_errors"][0])
        self.assertIs(m.selected[-1], m.contours[1])
        m.doc.ClearSelection2.assert_not_called()

    def test_cleanup_allows_only_the_attempted_prefix_on_partial_selection_failure(self):
        for foreign in (False, True):
            m = Model()
            def interrupt():
                if len(m.selected) == 1:
                    if foreign:
                        m.selected[0] = m.contours[0]  # target hole not attempted yet
                    raise RuntimeError("lease expired")
            m.check.side_effect = interrupt
            result = self.refused(m)
            self.assertEqual(result["error"]["message"], "lease expired")
            self.assertEqual(bool(result["cleanup_errors"]), foreign)
            self.assertEqual(m.doc.ClearSelection2.call_count, int(not foreign))

    def test_failed_select_cannot_claim_a_new_selection(self):
        m = self.m
        def failed(append, data):
            m.selected.append(m.contours[2])
            raise RuntimeError("selection failed during COM call")
        m.contours[2].Select2.side_effect = failed
        result = self.refused(m)
        self.assertEqual(result["error"]["message"], "selection failed during COM call")
        self.assertIn("unexpected selection", result["cleanup_errors"][0])
        m.doc.ClearSelection2.assert_not_called()

    def test_consumed_selection_or_foreign_selection_after_creation(self):
        for foreign in (False, True):
            m = Model()
            def write(*args):
                boss = m.create(*args)
                m.selected[:] = [m.contours[1]] if foreign else []
                return boss
            m.write.side_effect = write
            result, feature = m.run()
            self.assertIs(feature, m.boss)
            self.assertEqual(result["ok"], not foreign)
            m.doc.ClearSelection2.assert_not_called()
            self.assertTrue(result["mutation"]["creation_returned"])
            if foreign:
                self.assertEqual(result["error"]["message"], result["cleanup_errors"][0])
                self.assertIn("unowned selection", result["error"]["message"])
                m.doc.EditRebuild3.assert_not_called()

    def test_same_count_selection_swap_during_final_cleanup_is_preserved(self):
        for swap in ("foreign", "reordered", "another-boss"):
            with self.subTest(swap=swap):
                m = Model()
                def interfere():
                    if swap == "reordered":
                        m.selected.reverse()
                    else:
                        m.selected[0] = m.contours[1] if swap == "foreign" else NS(_oleobj_=True)
                    return None
                def write(*args):
                    boss = m.create(*args)
                    if swap == "another-boss":
                        boss._oleobj_ = True
                        m.selected[:] = [boss]
                        m.sm.GetSelectedObjectMark = lambda i: 0
                        m.sm.GetSelectedObjectCount2 = lambda mark: len(m.selected) if mark in (-1, 0) else 0
                        m.sm.GetSelectedObjectType3 = lambda i, mark: 22
                    m.doc.SketchManager.ActiveSketch = interfere
                    return boss
                m.write.side_effect = write
                result, created = m.run()
                self.assertIs(created, m.boss)
                self.assertFalse(result["ok"])
                self.assertTrue(result["mutation"]["creation_returned"])
                self.assertTrue(result["cleanup_errors"])
                m.doc.ClearSelection2.assert_not_called()
                m.doc.EditRebuild3.assert_not_called()

    def test_clear_only_native_automatic_selection_of_returned_boss(self):
        for scenario in ("own", "different", "wrong-mark", "wrong-object-by-mark", "unknown"):
            m = Model()
            def write(*args):
                boss = m.create(*args)
                boss._oleobj_ = True
                other = NS(**vars(boss))
                m.selected[:] = [other if scenario == "different" else boss]
                m.sm.GetSelectedObjectMark = lambda i: 4 if scenario == "wrong-mark" else 0
                m.sm.GetSelectedObjectCount2 = lambda mark: len(m.selected) if mark in (-1, 0) else 0
                m.sm.GetSelectedObjectType3 = lambda i, mark: 22
                m.sm.GetSelectedObject6 = lambda i, mark: (
                    other if scenario == "wrong-object-by-mark" and mark == 0 else m.selected[i-1])
                if scenario == "unknown":
                    m.app.IsSame = lambda a, b: 2 if b is boss else int(a is b)
                return boss
            m.write.side_effect = write
            result, created = m.run()
            self.assertIs(created, m.boss)
            self.assertEqual(result["ok"], scenario == "own", result)
            self.assertTrue(result["mutation"]["creation_returned"])
            if scenario == "own":
                m.doc.ClearSelection2.assert_called_once_with(True)
                self.assertFalse(m.selected)
            else:
                self.assertTrue(result["cleanup_errors"])
                self.assertTrue(m.selected)
                m.doc.ClearSelection2.assert_not_called()
                m.doc.EditRebuild3.assert_not_called()

    def test_native_exception_and_null_preserve_uncertainty_never_retry(self):
        for bad in (lambda *a: None, RuntimeError("COM disconnected")):
            m = Model()
            m.write.side_effect = bad
            m.doc.ClearSelection2.side_effect = RuntimeError("also failed")
            result, feature = m.run()
            self.assertIsNone(feature)
            self.assertEqual(result["mutation"], dict(attempted=True, may_have_changed=True, creation_returned=False))
            self.assertTrue(result["cleanup_errors"])
            self.assertIn("COM disconnected" if isinstance(bad, Exception) else "FeatureExtrusion3",
                          result["error"]["message"])
            m.write.assert_called_once()

    def test_bad_native_definition_rebuild_or_geometry_keeps_created_feature(self):
        for change in ("thin", "draft", "depth", "rebuild", "solid"):
            m = Model()
            m.sm.EnableContourSelection = True
            if change == "thin":
                m.definition.IsThinFeature = True
            elif change == "draft":
                m.definition.GetDraftWhileExtruding = lambda f: True
            elif change == "depth":
                m.definition.GetDepth = lambda f: .006
            elif change == "rebuild":
                m.doc.EditRebuild3.return_value = False
            else:
                self.proof.side_effect = ValueError("wrong solid")
            result, feature = m.run()
            self.assertFalse(result["ok"], change)
            self.assertIs(feature, m.boss)
            self.assertTrue(all(result["mutation"].values()))
            self.assertTrue(m.sm.EnableContourSelection)
            m.write.assert_called_once()
