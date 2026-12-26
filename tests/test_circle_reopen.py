"""Passive pattern recovery must bind the Cut wall independently of face order."""
from contextlib import ExitStack
import math
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swcli.hosts import windows_circle_reopen as host, windows_full_circle


class ReopenedCircleTests(unittest.TestCase):
    def setUp(self):
        self.count = 7
        self.area = math.pi * (15**2 - self.count)
        self.body = NS(_oleobj_=object(), GetMassProperties=lambda _: [0, 0, 0, self.area*5e-9])

        def face(kind, params, area):
            row = dict(surface_kind=kind, surface_geometry={kind: params}, area_mm2=area)
            return NS(_oleobj_=object(), GetBody=self.body, row=row)

        def cylinder(x, y, radius):
            return face("cylinder", dict(radius_mm=radius, axis_point_mm=[x, y, 0],
                                        axis_direction=[0, 0, 1]), math.tau * radius * 5)

        self.outer = cylinder(-4, 3, 15)
        self.holes = [cylinder(-4+9*math.cos(i*math.tau/self.count), 3+9*math.sin(i*math.tau/self.count), 1)
                      for i in range(self.count)]
        self.wall = self.holes[0]
        caps = [face("plane", dict(point_mm=[0, 0, z], outward_normal=[0, 0, sign]), self.area)
                for sign, z in ((-1, -2), (1, 3))]
        self.faces = [*reversed(self.holes), caps[0], self.outer, caps[1]]
        self.body.GetFaces = self.faces
        self.body.GetFaceCount = len(self.faces)
        self.cut = NS(GetEndCondition=Mock(return_value=1), BothDirections=False)
        self.seed = NS(GetTypeName2="ICE", GetTypeName="Cut", GetDefinition=self.cut,
                       GetFaces=[self.wall], GetFaceCount=1)
        self.pattern = NS(GetTypeName2="CirPattern", GetDefinition=Mock(), ModifyDefinition=Mock())
        self.tree = [NS(GetTypeName2=t) for t in host._TEMPLATE]
        self.tree[-2].GetFirstSubFeature = self.tree[-1]
        self.tree[-1].GetNextSubFeature = self.tree[-1].GetFirstSubFeature = None
        self.tree.extend([NS(GetTypeName2="ProfileFeature"), NS(GetTypeName2="Extrusion"),
                          NS(GetTypeName2="ProfileFeature"), self.seed, self.pattern])
        self.doc = NS(GetType=1, GetPathName="disk.SLDPRT", GetConfigurationCount=1,
                      IsOpenedReadOnly=False, IsOpenedViewOnly=False, GetUpdateStamp=23, GetSaveFlag=False,
                      SketchManager=NS(ActiveSketch=None), GetBodies2=lambda kind, _: [self.body] if kind == 0 else [],
                      ConfigurationManager=NS(ActiveConfiguration=NS(Name="Default")),
                      Extension=NS(HasDesignTable=False), GetEquationMgr=NS(GetCount=0),
                      SelectionManager=NS(GetSelectedObjectCount2=lambda mark: 0))
        self.app = NS(ActiveDoc=self.doc, IsSame=lambda a, b: int(a is b))
        self.controls = dict(configurations=["Default"], equation_count=0, has_design_table=False, read_only=False,
                             view_only=False, suppressed=False, frozen=False, rolled_back=False, command=dict(ui_active=False))
        self.capture = Mock(side_effect=self.capture_ref)
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(windows_full_circle, "_running_command", lambda app: dict(ui_active=False)))
        stack.enter_context(patch.multiple(host, _supported_chamfer_host=lambda app: True, _healthy=Mock(),
                                           _list_features=lambda *_: self.tree, _geometry=lambda face: face.row,
                                           _controls=lambda *_: self.controls, capture_and_resolve=self.capture))

    def capture_ref(self, app, ext, item):
        return {id(self.outer): b"outer", id(self.seed): b"seed", id(self.pattern): b"pattern"}[id(item)], item

    def recover(self):
        return host.recover(self.app, self.doc, self.pattern, self.count, 23)

    def tearDown(self):
        self.pattern.GetDefinition.assert_not_called()
        self.pattern.ModifyDefinition.assert_not_called()

    def test_recovers_principal_axis_and_rejects_wrong_projection(self):
        for axis in ("x", "y"):
            for face in self.faces:
                row = face.row
                geometry = row["surface_geometry"][row["surface_kind"]]
                for key, vector in geometry.items():
                    if isinstance(vector, list):
                        geometry[key] = vector[-1:] + vector[:-1]
            with self.assertRaisesRegex(ValueError, "opposite axial end faces"):
                self.recover()
            binding = host.recover(self.app, self.doc, self.pattern, self.count, 23, principal_axis=axis)
            self.assertIs(binding.seed, self.seed)
            self.assertEqual(binding.geometry, dict(principal_axis=axis, axis_uv_mm=[-4, 3],
                                                    seed_uv_mm=[5, 3], depth_mm=5, hole_radius_mm=1,
                                                    outer_radius_mm=15, low_mm=-2))

    def test_recovers_exact_seed_and_exterior_even_after_reordering(self):
        for _ in range(2):
            binding = self.recover()
            self.assertIs(binding.seed, self.seed)
            self.assertIs(binding.pattern, self.pattern)
            self.assertEqual((binding.count, binding.state["update_stamp"]), (7, 23))
            self.assertEqual(binding.refs, (b"seed", b"pattern"))
            self.assertEqual(binding.reference, b"outer")
            self.assertEqual(binding.geometry, dict(axis_xy_mm=[-4, 3], seed_xy_mm=[5, 3], depth_mm=5,
                                                    hole_radius_mm=1, outer_radius_mm=15, low_mm=-2))
            self.faces.reverse()

    def test_foreign_pattern_or_unexpected_tree(self):
        for item in (self.seed, self.pattern, NS(GetTypeName2="MoveFace")):
            self.tree.append(item)
            with self.assertRaisesRegex(RuntimeError, "expected only"):
                self.recover()
            self.tree.pop()
        self.tree[-1] = NS(GetTypeName2="CirPattern")
        with self.assertRaisesRegex(RuntimeError, "registered pattern"):
            self.recover()

    def test_invalid_cut_owner(self):
        for faces in ([], [self.wall, self.holes[1]], [self.outer], [self.faces[-1]],
                      [NS(**vars(self.wall))], [NS(_oleobj_=object(), GetBody=object())]):
            self.seed.GetFaces = faces
            self.seed.GetFaceCount = len(faces)
            with self.assertRaises((ValueError, RuntimeError)):
                self.recover()
        self.capture.assert_not_called()

    def test_ambiguous_wall_and_tampered_geometry(self):
        self.faces[0] = self.wall
        with self.assertRaisesRegex(RuntimeError, "one native seed wall"):
            self.recover()
        self.faces[0] = self.holes[-1]
        self.holes[1].row["area_mm2"] *= 2
        with self.assertRaisesRegex(ValueError, "wall"):
            self.recover()

    def test_invalid_controls_or_non_through_cut(self):
        for key in ("suppressed", "frozen", "rolled_back", "has_design_table"):
            with patch.dict(self.controls, {key: True}), self.assertRaisesRegex(RuntimeError, "controls"):
                self.recover()
        self.cut.GetEndCondition.return_value = 0
        with self.assertRaisesRegex(RuntimeError, "through-all"):
            self.recover()

    def test_dirty_stale_selected_or_wrong_configuration(self):
        for change in (dict(GetSaveFlag=True), dict(GetUpdateStamp=24), dict(GetConfigurationCount=2),
                       dict(IsOpenedReadOnly=True), dict(SelectionManager=NS(GetSelectedObjectCount2=lambda _: 1))):
            with patch.multiple(self.doc, **change), self.assertRaises(RuntimeError):
                self.recover()
        self.capture.assert_not_called()

    def test_reference_mismatch_or_ambiguous_bytes(self):
        self.capture.side_effect = lambda app, ext, item: (b"shared", item)
        with self.assertRaisesRegex(RuntimeError, "ambiguous"):
            self.recover()
        self.capture.side_effect = lambda app, ext, item: (b"other", object())
        with self.assertRaisesRegex(RuntimeError, "seed identity"):
            self.recover()

    def test_stamp_drift_after_capture(self):
        def capture(app, ext, item):
            self.doc.GetUpdateStamp = 24
            return self.capture_ref(app, ext, item)

        self.capture.side_effect = capture
        with self.assertRaisesRegex(RuntimeError, "changed during recovery"):
            self.recover()
