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
        self.profile.IsSuppressed = self.profile.IsFrozen = False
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
            self.assertFalse(self.refused(m)["selection_verified"])
            self.assertFalse(m.sm.EnableContourSelection)
            self.assertEqual(m.selected, [])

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
