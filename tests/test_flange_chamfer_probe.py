import json
import math
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

from test_flanged_hub_sdk import faces

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import probe_flange_chamfer as case


def rim(r, z, span=math.tau):
    return dict(curve_kind="circle",
                curve_geometry=dict(circle=dict(center_mm=[20, 20, z], radius_mm=r, axis_direction=[0, 0, -1])),
                parameter_data=dict(u_min_native=0, u_max_native=span, start_point_mm=[20+r, 20, z],
                                    end_point_mm=[20+r, 20, z]))


def finished():
    rows = faces()
    rows[8]["area_mm2"] = 120*math.pi
    rows[15]["area_mm2"] = 144*math.pi
    rows.append(dict(surface_kind="cone", area_mm2=56*math.sqrt(2)*math.pi, surface_geometry=dict(
        face_normal_opposes_surface=False, cone=dict(axis_point_mm=[20, 20, 6], radius_mm=13,
                                                   axis_direction=[0, 0, 1], half_angle_rad=math.pi/4))))
    return rows


class ProbeTests(unittest.TestCase):
    def test_split_missing_partial_and_residual(self):
        record = Mock()
        base = rim(15, 0)
        self.assertEqual(case._rims([base, rim(15, 6)], False, record), {0: 0, 6: 1})
        for arcs in ([], [rim(15, 6, math.pi)], [rim(15, 6, math.pi)]*2):
            with self.assertRaises(ValueError):
                case._rims([base, *arcs], False, record)
            self.assertEqual(len(record.call_args.kwargs["probe"]["candidates"]), 1+len(arcs))
        post = [base, rim(15, 4), rim(13, 6)]
        self.assertEqual(case._rims(post, True, record), {0: 0, 4: 1, 6: 2})
        with self.assertRaises(ValueError):
            case._rims(post+[rim(15, 6)], True, record)

    def test_trim_and_unaffected_faces(self):
        self.assertEqual(case._surfaces(faces(), False), (15, 8, []))
        self.assertEqual(case._surfaces(finished(), True), (15, 8, [18]))
        for i in (0, 6, 8, 9, 15, 18):
            rows = finished()
            rows.pop(i)
            with self.assertRaises(ValueError):
                case._surfaces(rows, True)
        rows = finished()
        rows[-1]["surface_geometry"]["cone"]["half_angle_rad"] = .79
        with self.assertRaises(ValueError):
            case._surfaces(rows, True)
        self.assertAlmostEqual(case.LOSS, math.pi*(2*225-2*(225+195+169)/3))

    def test_boundary_requires_mutual_identity(self):
        face = Obj(GetEdges=["a", "b"], GetEdgeCount=2)
        app = Obj(IsSame=lambda a, b: int(a == b))
        case._boundary(app, face, 2, "b", "a")
        with self.assertRaises(ValueError):
            case._boundary(app, face, 2, "a", "a")
        with self.assertRaises(ValueError):
            case._boundary(Obj(IsSame=Mock(side_effect=[1, 0])), face, 2, "a")

    def test_disallow_same_file_and_wrong_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            a, b = [Path(folder)/(n+".SLDPRT") for n in "ab"]
            a.write_bytes(b"test")
            b.write_bytes(b"test")
            with self.assertRaises(ValueError):
                case._files(a, b)
            with patch.object(case, "SHA", case.digest(a)):
                case._files(a, b)
                with self.assertRaises(ValueError):
                    case._files(a, a)
                b.write_bytes(b"changed")
                with self.assertRaises(ValueError):
                    case._files(a, b)

    def exercise(self, *, mismatch=False, fail_release=False, wrong_mark=False, split=False):
        edge = Obj(Select4=Mock(return_value=True))
        selection = Obj(CreateSelectData=Obj(), GetSelectedObjectMark=lambda _: int(wrong_mark),
                        GetSelectedObjectCount2=lambda _: 1, GetSelectedObject6=lambda *args: edge)
        definition = Obj(AccessSelections=Mock(return_value=True), Edges=[None if mismatch else edge],
                         ReleaseSelectionAccess=Mock(spec=[], side_effect=ValueError("locked") if fail_release else None),
                         Type=2, EqualDistance=True, TangentPropagation=False,
                         GetEdgeCount=1, GetFaceCount=0, LoopCount=0, GetEdgeChamferDistance=lambda i: .002)
        feature = Obj(GetTypeName2="Chamfer", GetDefinition=definition)
        self.manager = Obj(CreateDefinition=lambda _: Obj(Initialize=lambda _: True),
                           InsertFeatureChamfer=Mock(return_value=feature))
        doc = Obj(Extension=Obj(), FeatureManager=self.manager, SelectionManager=selection,
                  ClearSelection2=Mock(), EditRebuild3=True)
        self.release = definition.ReleaseSelectionAccess
        self.events = []

        def record(probe):
            self.events.append(json.loads(json.dumps(probe)))

        before = dict(modified=False, update_stamp=1, configuration="A")
        after = dict(modified=True, update_stamp=2, configuration="A")
        target = Obj(edge=edge, reference=b"ref")
        volume = case.expected_volume(3)
        geometry = [ValueError("split")] if split else [(target, volume), (None, volume-case.LOSS)]
        with patch.multiple(case, _files=Mock(return_value={}), _supported_chamfer_host=lambda app: True,
                            _guard=Mock(side_effect=[before, before, before, after]), _healthy=Mock(),
                            _geometry=Mock(side_effect=geometry), _null_dispatch=lambda: None,
                            capture_verified_reference=lambda a, e, obj: b"ref" if obj is edge else b"other"):
            return case.run(Obj(IsSame=lambda a, b: int(a is b)), doc, "a", "b", record)

    def test_single_write_and_readback(self):
        result = self.exercise()
        self.assertTrue(all(result[k] for k in ("ok", "released", "attempted", "creation_returned", "rebuilt")))
        self.manager.InsertFeatureChamfer.assert_called_once_with(2, 2, .002, 0., .002, 0., 0., 0.)
        self.release.assert_called_once()

    def test_no_write_on_preflight_failure(self):
        for kwargs in (dict(split=True), dict(wrong_mark=True)):
            with self.assertRaises(ValueError):
                self.exercise(**kwargs)
            self.manager.InsertFeatureChamfer.assert_not_called()
            self.assertFalse(self.events[-1]["attempted"])

    def test_definition_failure_keeps_primary_and_cleanup_error(self):
        with self.assertRaisesRegex(ValueError, "another edge"):
            self.exercise(mismatch=True, fail_release=True)
        self.manager.InsertFeatureChamfer.assert_called_once()
        self.release.assert_called_once()
        self.assertEqual(self.events[-1]["cleanup_errors"], [dict(stage="release", error="locked")])
        self.assertFalse(self.events[-1]["ok"])
        self.assertFalse(self.events[-1]["rebuilt"])
