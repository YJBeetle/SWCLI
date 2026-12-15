"""Synthetic geometry/access/trace controls; never a Windows acceptance result."""
from copy import deepcopy
import importlib
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from test_linear_pattern_edit import fixture, REFS
from swcli.hosts import windows_linear_pattern_observation as native

with patch.object(sys,"path",[str(Path(__file__).resolve().parents[1]/"scripts"/"ci"),*sys.path]):
    gate=importlib.import_module("gate_support.linear_pattern_edit_gate")


class GeometryTests(unittest.TestCase):
    def setUp(self):
        self.faces=[];self.body=object()
        for x in (0,8,16):
            self.faces.append(dict(surface_kind="cylinder",area_mm2=16*math.pi,surface_geometry=dict(
                cylinder=dict(axis_point_mm=[x,0,0],axis_direction=[0,0,1],radius_mm=2))))
        for point,normal,area in [([-30,0,0],[-1,0,0],300),([30,0,0],[1,0,0],300),
                ([0,-15,0],[0,-1,0],600),([0,15,0],[0,1,0],600),([0,0,0],[0,0,-1],1800-12*math.pi),
                ([0,0,10],[0,0,1],1800),*[( [99,77,4],[0,0,-1],4*math.pi) for _ in range(3)]]:
            # Arbitrary plane parameter point x/y is intentionally NOT the hole center.
            self.faces.append(dict(surface_kind="plane",area_mm2=area,surface_geometry=dict(plane=dict(point_mm=point,outward_normal=normal))))
        self.live=[NS(face=object(),body=self.body) for _ in self.faces]
        self.edges=dict(edges=[dict(curve_kind="circle",curve_geometry=dict(circle=dict(center_mm=[x,0,4],radius_mm=2))) for x in (0,8,16)])
        self.edge_handles=[NS(edge=NS(GetTwoAdjacentFaces2=[self.live[i].face,self.live[9+i].face])) for i in range(3)]
        self.metrics=dict(fixture()["geometry"])
        self.metrics["solid_body_count"]=1
        self.metrics["centroid_mm"]=dict(zip("xyz",self.metrics["centroid_mm"]))
        self.doc=NS(GetBodies2=lambda *a:[self.body])
        self.app=NS(IsSame=lambda a,b:1 if a is b else 0)

    def observe(self):
        with patch.object(native,"observe_part_faces_with_handles",return_value=(dict(ok=True,body_count=1,face_count=12,faces=self.faces),self.live)), \
             patch.object(native,"_measurement",return_value=self.metrics):
            return native.geometry(self.app,self.doc,8,self.edges,self.edge_handles)

    def test_circle_boundary_not_arbitrary_plane_point(self):
        self.assertEqual(self.observe(),fixture()["geometry"])

    def test_wrong_floor_geometry_rejected(self):
        for field,value in (("center_mm",[0,0,5]),("radius_mm",3)):
            old=deepcopy(self.edges)
            self.edges["edges"][0]["curve_geometry"]["circle"][field]=value
            with self.subTest(field=field),self.assertRaises(ValueError): self.observe()
            self.edges=old

    def test_disconnected_same_shape_floor_rejected(self):
        self.edge_handles[0].edge.GetTwoAdjacentFaces2=[self.live[0].face,object()]
        with self.assertRaises(ValueError): self.observe()

    def test_wrong_hole_floor_adjacency_rejected(self):
        self.edge_handles[0].edge.GetTwoAdjacentFaces2=[self.live[1].face,self.live[9].face]
        with self.assertRaises(ValueError): self.observe()

    def test_hidden_solid_rejected(self):
        self.doc.GetBodies2=lambda *a:[]
        with self.assertRaises(ValueError): self.observe()

    def test_same_volume_shifted_holes_fails_contract(self):
        from swcli.linear_pattern_edit import check_snapshot
        self.faces[1]["surface_geometry"]["cylinder"]["axis_point_mm"][0]=9
        self.edges["edges"][1]["curve_geometry"]["circle"]["center_mm"][0]=9
        s=fixture();s["geometry"]=self.observe()
        with self.assertRaises(ValueError): check_snapshot(s,8)


class AccessTests(unittest.TestCase):
    def test_unavailable_definition_identity_names_the_missing_member(self):
        seed, axis = object(), object()
        app = NS(IsSame=lambda a, b: int(a is b))
        for member, value in (("PatternFeatureArray", [None]), ("D1Axis", None)):
            data = NS(PatternFeatureArray=[seed], D1Axis=axis)
            setattr(data, member, value)
            with self.subTest(member=member), patch.object(native, "_check_settings"), patch.object(
                    native, "get", side_effect=lambda obj, key: getattr(obj, key, False)):
                with self.assertRaisesRegex(ValueError, "missing native identity: " + member):
                    native.definition(data, app, None, dict(seed=seed, direction=axis), 8, False, REFS)

    def test_passive_definition_never_rolls_back_or_accepts_stamp_drift(self):
        for mode in ("success", "missing identity", "stamp drift"):
            with self.subTest(mode=mode):
                errors = []
                data = NS(D1Spacing=.008, AccessSelections=Mock(return_value=True),
                          ReleaseSelectionAccess=Mock())
                pattern = NS(GetDefinition=lambda: data)
                state = dict(configuration="Default", update_stamp=12, modified=True)
                observed = dict(state, update_stamp=13) if mode == "stamp drift" else state
                definition = Mock(return_value=fixture()["definition"])
                if mode == "missing identity":
                    definition.side_effect = ValueError("unsupported seed array")
                geometry = Mock(return_value=fixture()["geometry"])
                with patch.multiple(native, ready=Mock(side_effect=[state, observed, observed]),
                        census=lambda *a: (fixture()["tree"], [pattern], object()),
                        direction=lambda *a: (object(), False, {}, []),
                        reference_identity=lambda *a: (REFS, {r: [1, 1] for r in REFS}),
                        definition=definition, geometry=geometry):
                    if mode == "success":
                        native.snapshot(None, None, pattern, errors)
                        geometry.assert_called_once()
                    else:
                        reason = "unsupported seed array" if mode == "missing identity" else "changed native state"
                        with self.assertRaisesRegex(ValueError, reason):
                            native.snapshot(None, None, pattern, errors)
                        geometry.assert_not_called()
                data.AccessSelections.assert_not_called()
                data.ReleaseSelectionAccess.assert_not_called()
                self.assertEqual(errors, [])



class EvidenceTests(unittest.TestCase):
    def test_checkpoints_never_replace_existing_files(self):
        with TemporaryDirectory() as d:
            path=Path(d)/"checkpoint.json"
            gate.write_once(path,dict(first=True))
            old=path.read_bytes()
            with self.assertRaises(FileExistsError):gate.write_once(path,dict(first=False))
            self.assertEqual(path.read_bytes(),old)

    def test_trace_negative_matrix(self):
        cases=[dict(route=route,edit_request_id=route) for route in gate.ROUTES]
        rows=[]
        for route in gate.ROUTES:
            boundary=dict(event="swcli.native-call",request_id=route,operation=gate.EDIT,
                          stage="operation",call=gate.EDIT,sequence=0,worker_pid=11)
            rows.append(dict(boundary,phase="begin"))
            for seq,name in enumerate(gate.STEPS,1):
                for phase in ("begin","end"):
                    rows.append(dict(event="swcli.native-call",request_id=route,operation=gate.EDIT,
                                     call=name,phase=phase,sequence=seq,worker_pid=11))
            rows.append(dict(boundary,phase="end"))
        with TemporaryDirectory() as d:
            root=Path(d)
            def verify(values):
                (root/"daemon.stderr").write_text("\n".join(map(json.dumps,values)),encoding="utf-8")
                return gate.trace(root,cases)
            self.assertEqual(verify(rows)["worker_pid"],11)
            variants=[rows[:-1],rows+rows,rows[::-1],[dict(rows[0],worker_pid=12),*rows[1:]],
                      [dict(rows[0],sequence=99),*rows[1:]],
                      rows+[dict(rows[0],call="CreateFeature")],rows+[dict(rows[0],call="DeleteSelection2")]]
            variants.extend([
                rows + [dict(rows[1], request_id="negative-control")],
                [rows[0], dict(rows[1], sequence=0), *rows[2:]],
                [dict(rows[0], sequence=False), *rows[1:]],
                [dict(rows[0], stage="other"), *rows[1:]],
                [rows[0], *rows],
                [*rows[:9],dict(rows[9],phase="error"),*rows[10:]],
                [*rows[:2],dict(rows[2],sequence=99),*rows[3:]],
                [dict(r, worker_pid=True) for r in rows],
                [dict(r, sequence=1) for r in rows],
                [rows[0], dict(rows[1], sequence=True), *rows[2:]],
                [dict(rows[0], event="not-swcli.native-call"), *rows[1:]],
            ])
            for i,variant in enumerate(variants):
                with self.subTest(case=i),self.assertRaises(RuntimeError): verify(variant)


if __name__ == "__main__":unittest.main()
