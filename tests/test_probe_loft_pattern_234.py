"""Offline controls for the private downstream fixture."""
import math
from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import patch

from scripts.ci import probe_loft_pattern_234 as probe


class LoftPatternProbeTests(TestCase):
    def setUp(self):
        self.app = Obj(IsSame=lambda a, b: int(a is b))
        self.target, self.control = Obj(), Obj()
        self.solids = [self.control, self.target]
        self.doc = Obj(GetBodies2=lambda kind, _: None if kind == 1 else self.solids)
        target = self.target
        target.GetFaceCount = 19
        target.GetMassProperties = lambda _: [0., 0., 0., (750*math.pi-4*37.8)*1e-9] + [0.]*8
        self.control.GetFaceCount = 3
        self.control.GetMassProperties = lambda _: [.03, .0075, 0., 60*math.pi*1e-9, 68*math.pi*1e-6] + [0.]*7
        self.control.GetFaces = [Obj(GetBody=self.control) for _ in range(3)]
        # Local point fixtures only; no claim to simulate a native trimmed surface.
        def face(x, z):
            item = Obj(GetBody=target, GetSurface=Obj(IsCylinder=False), point=(x/1000, .015, z/1000))
            item.GetClosestPointOn = lambda *_: [*item.point, 0., 0.]
            return item
        target.GetFaces = [face(5, 0), face(6, 0), face(7, 0)]
        self.axis = target.GetFaces[0]
        self.axis.GetSurface = Obj(IsCylinder=True, CylinderParams=[0, 0, 0, 0, 1, 0, .005])
        for x, z in ((1.5, 0), (2.9, 0), (2.2, -.45), (2.2, .45)):
            target.GetFaces.extend([face(x, z), face(z, -x), face(-x, -z), face(-z, x)])
        dispatch = patch("swcli.hosts.windows_loft_scope._dispatch", side_effect=lambda value: value)
        dispatch.start()
        self.addCleanup(dispatch.stop)

    def test_complete(self):
        axis, facts = probe._geometry(self.app, self.doc, 4)
        self.assertIs(axis, self.axis)
        self.assertEqual(len(set(r["face"] for r in facts["samples"])), 16)
        self.assertEqual({r["instance"] for r in facts["samples"]}, set(range(4)))

    def test_shifted_instance_wall(self):
        self.target.GetFaces[-1].point = (.001, .015, .001)
        with self.assertRaisesRegex(ValueError, "instance wall"):
            probe._geometry(self.app, self.doc, 4)

    def test_blocked_opening(self):
        self.target.GetFaces[1].point = (0, .015, .0022)
        with self.assertRaisesRegex(ValueError, "obstructed"):
            probe._geometry(self.app, self.doc, 4)

    def test_wrong_control(self):
        self.control.GetMassProperties = lambda _: [0.]*12
        with self.assertRaisesRegex(ValueError, "control solid"):
            probe._geometry(self.app, self.doc, 4)

    def test_moved_axis(self):
        self.axis.GetSurface.CylinderParams[2] = .001
        with self.assertRaisesRegex(ValueError, "outer cylinder"):
            probe._geometry(self.app, self.doc, 4)

    def test_duplicate_face(self):
        self.target.GetFaces[2] = self.target.GetFaces[1]
        with self.assertRaisesRegex(ValueError, "duplicate face"):
            probe._geometry(self.app, self.doc, 4)

    def test_wrong_total_volume(self):
        self.target.GetMassProperties = lambda _: [0.]*12
        with self.assertRaisesRegex(ValueError, "target volume"):
            probe._geometry(self.app, self.doc, 4)
