"""Portable negative controls for the single independent downstream rectangle."""
import unittest
from types import SimpleNamespace as Obj
from unittest.mock import patch

import test_windows_rectangle_center as rectangles
from swcli.hosts import windows_move_face_tail as tail


class Tail(unittest.TestCase):
    def setUp(self):
        f = self.fixture = rectangles.RectangleCenterTests()
        f.setUp()
        self.plane = Obj()
        self.move = Obj(GetChildren=None)
        f.document.ListAuxiliaryExternalFileReferencesCount = 0
        f.document.GetEquationMgr = Obj(LinkToFile=False)
        f.document.Extension = Obj(ListExternalFileReferencesCount=0)
        f.feature.GetFirstDisplayDimension = f.feature.GetOwnerFeature = f.feature.GetChildren = None
        f.feature.GetParents = [self.plane]
        f.sketch.Is3D = False
        f.sketch.GetConstrainedStatus = 2
        f.sketch.ModelToSketchTransform = Obj(ArrayData=[1,0,0, 0,1,0, 0,0,1, 0,0,0, 1,0,0,0])
        self.counts = [2, 0, 0, 0]
        f.sketch.RelationManager = Obj(GetRelationsCount=self.counts.__getitem__, GetRelations=lambda _: f.relations)
        mocks = patch.multiple(tail, _standard_plane=lambda *a, **kw: self.plane,
                               _dispatch=lambda obj: obj, _sketch_has_plane=lambda *a, **kw: True,
                               capture_verified_reference=lambda *args: b"sketch",
                               resolve_verified_reference=lambda ext, ref: f.feature)
        mocks.start()
        self.addCleanup(mocks.stop)

    def observe(self, prior=None):
        f = self.fixture
        return tail.observe(f.app, f.document, self.move, f.feature, prior)

    def test_snapshot_and_identity(self):
        before = self.observe()
        self.fixture.segments.reverse()
        self.assertIs(self.observe(before), before)
        with patch.object(tail, "resolve_verified_reference", return_value=object()), self.assertRaises(RuntimeError):
            self.observe(before)
        with patch.object(tail, "_sketch_has_plane", return_value=False), self.assertRaises(RuntimeError):
            self.observe(before)
        self.fixture.edges[0].GetID = lambda: (50, 51)
        with self.assertRaisesRegex(RuntimeError, "changed"):
            self.observe(before)

    def test_dependency_and_ambiguity(self):
        f = self.fixture
        for target, key, value in (
            (self.move, "GetChildren", [f.feature]), (f.feature, "GetParents", [self.move]),
            (f.feature, "GetChildren", [self.move]), (f.feature, "GetParents", [self.plane, self.plane]),
            (f.feature, "GetOwnerFeature", self.move), (f.feature, "GetFirstDisplayDimension", object()),
            (f.sketch, "Is3D", True), (f.sketch, "GetConstrainedStatus", 3),
            (f.document.Extension, "ListExternalFileReferencesCount", 1),
            (f.document, "ListAuxiliaryExternalFileReferencesCount", 1),
            (f.document.GetEquationMgr, "LinkToFile", True),
        ):
            with self.subTest(key=key), patch.object(target, key, value), self.assertRaises(RuntimeError):
                self.observe()
        relations = f.relations + [Obj(GetRelationType=123, Suppressed=False)]
        self.counts[0] = 3
        with patch.object(f.sketch.RelationManager, "GetRelations", return_value=relations), \
                self.assertRaisesRegex(RuntimeError, "rectangle relations"):
            self.observe()
        for counts in ([3,0,0,0], [2,1,0,0], [2,0,1,0], [2,0,0,1], [2,0,0,False]):
            self.counts[:] = counts
            with self.subTest(counts=counts), self.assertRaises(RuntimeError):
                self.observe()

    def test_box_other_size_and_wrong_support(self):
        planes = [((1,0,0), 8), ((-1,0,0), 4), ((0,1,0), 6),
                  ((0,-1,0), 2), ((0,0,-1), 0), ((0,0,1), 7)]
        source = ((0,0,1), 5.5)
        tail.box(planes, 672, source, 1.5)
        for bad in ((planes[:-1],672,source,1.5), (planes,673,source,1.5),
                    (planes,672,((1,0,0), 6.5),1.5), (planes,672,source,2),
                    (planes,672,((0,0,1),8),-1), (planes[:-1]+planes[:1],672,source,1.5)):
            with self.assertRaises(RuntimeError):
                tail.box(*bad)
