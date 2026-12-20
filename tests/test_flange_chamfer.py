"""Exercise the public host dispatch, including both sides of its write boundary."""
import math
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

from swcli import flange_chamfer as contract
from swcli.hosts import windows_fillets as host
from swcli.hosts import windows_flange_chamfer as flange
from swcli.hosts.windows_edge_observation import EdgeBinding
from test_flange_chamfer_probe import finished, rim
from test_flanged_hub_sdk import faces


class FlangeTests(unittest.TestCase):
    def test_reject_displaced_holes_changed_height_and_wrong_cone(self):
        for row in (0, 9):
            rows = faces()
            rows[row]["surface_geometry"]["cylinder"]["axis_point_mm"][2 if row else 0] += .1
            with self.assertRaises(ValueError):
                flange._faces(rows, False)
        for index in (3, 8, 15, 18):
            rows = finished()
            rows[index]["area_mm2"] += .01
            with self.assertRaises(ValueError):
                flange._faces(rows, True)
        rows = finished()
        rows[-1]["surface_geometry"]["cone"]["half_angle_rad"] = .78
        with self.assertRaises(ValueError):
            flange._faces(rows, True)
        self.assertEqual(flange._faces(finished()[::-1], True), (3, 10, 0))

    def exercise(self, *, lower=False, split=False, dirty=False, width=2, adjacent=True,
                 broken=False, wrong_cone=False, bad_loss=False, asymmetric=False):
        body = object()
        app = Obj(GetDocumentCount=1, IsSame=lambda a, b: int(a is b))
        selection = Obj(CreateSelectData=Obj(), GetSelectedObjectMark=lambda i: 0)
        selection.selected = None
        selection.GetSelectedObjectCount2 = lambda mark: int(selection.selected is not None)
        selection.GetSelectedObject6 = lambda *a: selection.selected

        def select(append, data):
            selection.selected = target
            return True

        target = Obj(Select4=select)
        bottom, top, side = object(), object(), object()
        rows = [rim(15, 0), rim(15, 6, math.pi if split else math.tau)]
        rows.extend(rim(1.5, 0) for _ in range(4))
        pre = [EdgeBinding(e, body, b"ref") for e in [bottom, target, *[object() for _ in range(4)]]]
        post = [EdgeBinding(e, body, b"ref") for e in (bottom, top, side)]

        def face(*edges):
            return Obj(body=body, face=Obj(GetEdges=edges, GetEdgeCount=len(edges)))

        def stage(edited):
            r = finished() if edited else faces()
            bindings = [face() for _ in r]
            boundary = target if adjacent else object()
            bindings[15] = face(top if edited else boundary, *[object() for _ in range(5)])
            bindings[8] = face(bottom, side if edited else target)
            if edited:
                bindings[-1] = cone
                if broken:
                    r[1]["area_mm2"] -= .2
            return dict(ok=True, faces=r), bindings

        cone = face(top, side)
        self.release = Mock(spec=[])
        definition = Obj(Type=2, EqualDistance=False, TangentPropagation=False, GetEdgeCount=1,
                         GetFaceCount=0, LoopCount=0, Edges=[target], AccessSelections=lambda *a: True,
                         ReleaseSelectionAccess=self.release, GetEdgeChamferDistance=lambda i: .002)
        feature = Obj(GetDefinition=definition, GetTypeName2="Chamfer", Name="倒角1",
                      GetFaces=[object() if wrong_cone else cone.face], GetFaceCount=1)
        self.insert = Mock(return_value=feature)
        manager = Obj(CreateDefinition=lambda _: Obj(Initialize=lambda _: True), InsertFeatureChamfer=self.insert)
        doc = Obj(GetType=1, IsOpenedReadOnly=False, IsOpenedViewOnly=False, GetConfigurationCount=1,
                  GetConfigurationNames=["A"], SelectionManager=selection, Extension=object(),
                  FeatureManager=manager, EditRebuild3=True,
                  ClearSelection2=lambda _: setattr(selection, "selected", None))
        initial = dict(configuration="A", update_stamp=243, modified=dirty, editing=False)
        after = dict(initial, update_stamp=247, modified=True)
        observed = [(dict(ok=True, edges=rows), pre),
                    (dict(ok=True, edges=[rim(15, 0), rim(13, 6), rim(15, 4)]), post)]
        volume = contract.STOCK_VOLUME_MM3
        with patch.multiple(host, _supported_chamfer_host=lambda _: True,
                            _running_command=lambda _: dict(ui_active=False), _null_dispatch=lambda: None,
                            _state=lambda *_: (after if self.insert.called else initial, None, doc),
                            _diagnose_features=lambda *_: dict(healthy=True, truncated=False),
                            observe_part_edges_with_handles=Mock(side_effect=observed),
                            capture_verified_reference=lambda *a: b"ref",
                            _volume=Mock(side_effect=[volume, volume-contract.REMOVAL_MM3+int(bad_loss)])), \
             patch.object(flange, "observe_part_faces_with_handles", side_effect=[stage(False), stage(True)]):
            binding = pre[0 if lower else 1]
            if asymmetric:
                other = object()
                binding = EdgeBinding(other, body, b"ref")
                app.IsSame = lambda a, b: int(a is b or (a is target and b is other))
            return host.create_edge_chamfer_windows_with_handle(
                app=app, document=doc, binding=binding, distance_mm=width)

    def test_success(self):
        result, feature = self.exercise()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["verification"]["target"], "flanged-hub-outer-rim")
        self.assertEqual(result["verification"]["second_distance_mm"], 2)
        self.assertAlmostEqual(result["after_volume_mm3"], 4157.027332, places=5)
        self.assertEqual(feature.Name, "倒角1")
        self.insert.assert_called_once_with(2, 2, .002, 0., .002, 0., 0., 0.)
        self.release.assert_called_once()

    def test_preflight_refusal_does_not_write(self):
        for kwargs in (dict(lower=True), dict(split=True), dict(dirty=True), dict(width=2.54),
                       dict(adjacent=False), dict(asymmetric=True)):
            with self.subTest(kwargs):
                result, feature = self.exercise(**kwargs)
                self.assertFalse(result["ok"])
                self.assertIsNone(feature)
                self.assertFalse(any(result["mutation"].values()))
                self.insert.assert_not_called()

    def test_postflight_failure_retains_feature_and_does_not_repeat(self):
        for kwargs in (dict(broken=True), dict(wrong_cone=True), dict(bad_loss=True)):
            with self.subTest(kwargs):
                result, feature = self.exercise(**kwargs)
                self.assertFalse(result["ok"])
                self.assertIsNotNone(feature)
                self.assertTrue(all(result["mutation"].values()))
                self.assertEqual(result["cleanup_errors"], [])
                self.insert.assert_called_once()
                self.release.assert_called_once()
