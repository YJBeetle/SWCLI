"""Portable tests for ownership, mutation boundaries and native readback."""
import math
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from swcli.hosts import windows_full_circle as host
from swcli.hosts.windows_entity_observation import FaceBinding


class FullCircleHostTests(unittest.TestCase):
    def setUp(self):
        self.outer = NS(Select4=Mock(return_value=True))
        self.rebound = object()
        self.hole, self.body = object(), object()
        self.binding = FaceBinding(self.outer, self.body, b"outer")
        self.cut = NS(GetEndCondition=Mock(return_value=1), BothDirections=False)
        self.seed = NS(GetTypeName2="Cut", GetNextFeature=None, GetDefinition=self.cut,
                       GetFaces=[self.hole], GetFaceCount=1, Select2=Mock(return_value=True))
        self.chosen = []
        self.selection = NS(CreateSelectData=NS(), GetSelectedObjectMark=lambda i: self.chosen[i-1][0],
                            GetSelectedObjectCount2=lambda mark: sum(mark in (-1, m) for m, _ in self.chosen),
                            GetSelectedObject6=lambda i, mark: dict(self.chosen)[mark])
        self.outer.Select4.side_effect = lambda append, mark: self.choose(mark.Mark, self.outer)
        self.seed.Select2.side_effect = lambda append, m: self.choose(m, self.seed)
        self.data = NS(Axis=self.rebound, PatternFeatureArray=[self.seed], GetPatternFeatureCount=1,
                       GetPatternFaceCount=0, GetPatternBodyCount=0, GetSkippedItemCount=0,
                       AccessSelections=Mock(return_value=True), ReleaseSelectionAccess=Mock())
        self.feature = NS(Name="Pattern", GetTypeName2="CirPattern", GetDefinition=self.data)
        self.manager = NS(CreateDefinition=Mock(return_value=NS()), CreateFeature=Mock(side_effect=self.create))
        self.doc = NS(GetType=1, GetConfigurationCount=1, IsOpenedReadOnly=False, IsOpenedViewOnly=False,
                      GetUpdateStamp=15, GetSaveFlag=False, SketchManager=NS(ActiveSketch=None),
                      ConfigurationManager=NS(ActiveConfiguration=NS(Name="Default")),
                      SelectionManager=self.selection, FirstFeature=self.seed, FeatureManager=self.manager,
                      Extension=object(), ClearSelection2=Mock(side_effect=lambda _: self.chosen.clear()),
                      ForceRebuild3=Mock(return_value=True))
        self.app = NS(ActiveDoc=self.doc, IsSame=lambda a, b: int(a is b))
        self.proof = dict(outer_radius_mm=30.)
        self.inspect = Mock(side_effect=[self.proof, dict(passed=True)])
        self.resolve = Mock(side_effect=[self.outer, self.rebound, self.rebound])
        self.census = Mock(side_effect=self.observe)
        mocks = patch.multiple(host, _supported_chamfer_host=lambda app: True,
                               _running_command=lambda app: dict(ui_active=False),
                               _null_dispatch=lambda: None, _volume=Mock(side_effect=[123., 110.]),
                               _diagnose_features=lambda *_: dict(healthy=True, truncated=False),
                               observe_part_faces_with_handles=self.census,
                               resolve_verified_reference=self.resolve, inspect_disk=self.inspect)
        mocks.start()
        self.addCleanup(mocks.stop)

    def observe(self, app, doc):
        axis = self.rebound if self.manager.CreateFeature.called else self.outer
        rows = [dict(surface_kind="cylinder", surface_geometry=dict(cylinder=dict(radius_mm=r)))
                for r in (30., 1.)]
        return dict(ok=True, faces=rows), [FaceBinding(axis, self.body, b"wall"),
                                           FaceBinding(self.hole, self.body, b"hole")]

    def choose(self, mark, item):
        self.chosen.append((mark, item))
        return True

    def create(self, definition):
        self.doc.GetUpdateStamp += 1
        vars(self.data).update(vars(definition))
        return self.feature

    def write(self):
        return host.create_full_circle(app=self.app, document=self.doc, binding=self.binding,
                                       seed=self.seed, total_instances=20)

    def refused(self):
        result, feature = self.write()
        self.assertIsNone(feature)
        self.assertFalse(result["ok"])
        self.assertFalse(any(result["mutation"].values()))
        self.manager.CreateFeature.assert_not_called()

    def test_rebind_axis_at_rollback_and_full_depth(self):
        result, feature = self.write()
        self.assertTrue(result["ok"], result)
        self.assertIs(feature, self.feature)
        self.manager.CreateDefinition.assert_called_once_with(5)
        self.manager.CreateFeature.assert_called_once()
        self.assertEqual((self.data.EqualSpacing, self.data.Spacing, self.data.TotalInstances),
                         (True, math.tau, 20))
        self.doc.ForceRebuild3.assert_called_once_with(False)
        self.assertEqual(self.resolve.call_count, 3)
        self.assertIs(self.inspect.call_args.kwargs["before"], self.proof)
        self.assertEqual(result["after_volume_mm3"], 110.)
        self.assertTrue(all(result["mutation"].values()))
        self.data.ReleaseSelectionAccess.assert_called_once_with()
        self.assertFalse(self.chosen)

    def test_foreign_document(self):
        self.app.ActiveDoc = object()
        self.refused()

    def test_keep_existing_selection(self):
        self.chosen.append((0, object()))
        self.refused()
        self.doc.ClearSelection2.assert_not_called()

    def test_wrong_face(self):
        self.binding = FaceBinding(self.hole, self.body, b"outer")
        self.refused()

    def test_stale_reference(self):
        self.resolve.side_effect = RuntimeError("stale")
        self.refused()

    def test_wrong_body(self):
        self.binding = FaceBinding(self.outer, object(), b"outer")
        self.refused()

    def test_wrong_owner(self):
        self.seed.GetFaces = [self.outer]
        self.refused()

    def test_blind_seed(self):
        self.cut.GetEndCondition.return_value = 0
        self.refused()

    def test_duplicate_cut(self):
        self.seed.GetNextFeature = NS(GetTypeName2="Cut", GetNextFeature=None)
        self.refused()

    def test_invalid_disk(self):
        self.inspect.side_effect = ValueError("overlapping holes")
        self.refused()
        self.outer.Select4.assert_not_called()

    def test_replaced_axis_before_write(self):
        def swap(kind):
            self.chosen[0] = (1, self.hole)
            return NS()
        self.manager.CreateDefinition.side_effect = swap
        self.refused()
        self.assertIs(self.chosen[0][1], self.hole)
        self.doc.ClearSelection2.assert_not_called()

    def test_failed_seed_clears_only_confirmed_axis(self):
        self.seed.Select2.side_effect = None
        self.seed.Select2.return_value = False
        self.refused()
        self.outer.Select4.assert_called_once_with(True, self.selection.CreateSelectData)
        self.doc.ClearSelection2.assert_called_once_with(True)
        self.assertFalse(self.chosen)

    def test_foreign_selection_before_seed(self):
        self.outer.Select4.side_effect = lambda *_: self.choose(1, self.hole)
        self.refused()
        self.seed.Select2.assert_not_called()
        self.doc.ClearSelection2.assert_not_called()

    def test_foreign_selection_after_native_error(self):
        def failed(_):
            self.chosen.append((0, self.hole))
            raise RuntimeError("native error")
        self.manager.CreateFeature.side_effect = failed
        result, _ = self.write()
        self.assertEqual(result["error"]["message"], "native error")
        self.assertEqual(result["cleanup_errors"][0]["stage"], "ClearSelection2")
        self.doc.ClearSelection2.assert_not_called()
        self.assertIs(self.chosen[-1][1], self.hole)

    def test_selected_creation_is_proven_before_cleanup(self):
        def selected(definition):
            self.chosen[:] = [(0, self.feature)]
            return self.create(definition)
        self.manager.CreateFeature.side_effect = selected
        result, _ = self.write()
        self.assertTrue(result["ok"], result)
        self.doc.ClearSelection2.assert_called_once_with(True)

    def test_other_pattern_after_creation_is_preserved(self):
        def replaced(definition):
            self.chosen[:] = [(0, NS(GetTypeName2="CirPattern"))]
            return self.create(definition)
        self.manager.CreateFeature.side_effect = replaced
        result, _ = self.write()
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["creation_returned"])
        self.doc.ClearSelection2.assert_not_called()
        self.doc.ForceRebuild3.assert_not_called()

    def test_consumed_selection(self):
        def consume(definition):
            self.chosen.clear()
            return self.create(definition)
        self.manager.CreateFeature.side_effect = consume
        result, _ = self.write()
        self.assertTrue(result["ok"], result)
        self.doc.ClearSelection2.assert_not_called()

    def test_create_exception_no_retry(self):
        self.manager.CreateFeature.side_effect = RuntimeError("unknown")
        result, feature = self.write()
        self.assertIsNone(feature)
        self.assertEqual(result["mutation"], dict(attempted=True, creation_returned=False, may_have_changed=True))
        self.manager.CreateFeature.assert_called_once()
        self.assertFalse(self.chosen)

    def test_rebuild_failure_keeps_feature(self):
        self.doc.ForceRebuild3.return_value = False
        result, feature = self.write()
        self.assertIs(feature, self.feature)
        self.assertFalse(result["ok"])
        self.assertTrue(all(result["mutation"].values()))
        self.data.AccessSelections.assert_not_called()

    def test_first_error_survives_release_failure(self):
        self.data.Axis = self.outer
        self.data.ReleaseSelectionAccess.side_effect = RuntimeError("cleanup")
        result, _ = self.write()
        self.assertFalse(result["ok"])
        self.assertIn("pattern axis", result["error"]["message"])
        self.assertEqual(result["cleanup_errors"], [dict(stage="ReleaseSelectionAccess", error="cleanup")])

    def test_skipped_instance(self):
        self.data.GetSkippedItemCount = 1
        result, _ = self.write()
        self.assertFalse(result["ok"])
        self.data.ReleaseSelectionAccess.assert_called_once_with()

    def test_post_verification_failure(self):
        self.inspect.side_effect = [self.proof, ValueError("missing hole")]
        result, _ = self.write()
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["message"], "missing hole")
        self.assertTrue(all(result["mutation"].values()))

    def test_full_host_with_real_disk_validation(self):
        from swcli.full_circle import inspect_disk, validate_success

        def disk(n, outside):
            area = math.pi * (30 ** 2 - n * 1.5 ** 2)
            rows = [dict(surface_kind="plane", area_mm2=area, surface_geometry=dict(
                plane=dict(outward_normal=[0, 0, sign], point_mm=[2, 1, z])))
                for sign, z in ((-1, 0), (1, 10))]
            faces = [object(), object(), outside, self.hole] + [object() for _ in range(n - 1)]
            for i in range(-1, n):
                angle = i * math.tau / 20
                x, y, r = (2, 1, 30) if i < 0 else (2 + 24 * math.cos(angle), 1 + 24 * math.sin(angle), 1.5)
                rows.append(dict(surface_kind="cylinder", area_mm2=math.tau * r * 10,
                                 surface_geometry=dict(cylinder=dict(
                                     axis_direction=[0, 0, 1], axis_point_mm=[x, y, 0], radius_mm=r))))
            handles = [FaceBinding(face, self.body, bytes([i])) for i, face in enumerate(faces)]
            return (dict(ok=True, faces=rows), handles), area * 10

        first, initial = disk(1, self.outer)
        last, final = disk(20, self.rebound)
        self.census.side_effect = [first, last]
        self.inspect.side_effect = inspect_disk
        with patch.object(host, "_volume", side_effect=[initial, final]):
            result, _ = self.write()
        self.assertTrue(result["ok"], result)
        result["feature"]["feature_id"] = "pattern"
        validate_success(dict(result, feature_id="seed", total_instances=20))
