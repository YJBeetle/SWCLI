"""Offline checks for native-extrema radial pattern clearance."""
import math
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swcli.hosts import windows_combo_clearance as clearance


class NativeClearance(unittest.TestCase):
    def setUp(self):
        self.target = object()
        self.groups = (self.walls(1.3, 2.9, .45), self.walls(3.65, 4.15, .35))
        self.app = NS(IsSame=lambda a, b: int(a is b))
        self.document = object()
        self.before = dict(configuration="Default", update_stamp=72, modified=False, editing=False)
        self.axis = (0., -1., 0.)
        modules = {
            "win32com.client": NS(VARIANT=lambda vt, value: NS(vt=vt, value=value)),
            "win32com.client.dynamic": NS(DumbDispatch=lambda value: value),
            "pythoncom": NS(VT_BYREF=0x4000, VT_R8=5),
        }
        for mock in (
            patch.dict(sys.modules, modules),
            patch.object(clearance, "face_dispatch", side_effect=lambda face, *_: face.body),
            patch.object(clearance, "_state", return_value=(self.before, None, self.document)),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    def walls(self, xmin, xmax, zmax):
        return self.wall_faces(((xmin, -zmax), (xmax, -zmax), (xmax, zmax), (xmin, zmax)))

    def wall_faces(self, corners):
        faces = []
        for a, b in zip(corners, (*corners[1:], corners[0])):
            face = NS(GetArea=1e-6, GetEdgeCount=4, body=self.target,
                      points=[(x, y, z) for x, z in (a, b) for y in (0., 30.)])
            face._oleobj_ = NS(GetIDsOfNames=Mock(return_value=59),
                               InvokeTypes=Mock(side_effect=lambda *_, item=face: self.sheet(item)))
            faces.append(face)
        return faces

    def sheet(self, face):
        copy = NS(GetEdgeCount=face.GetEdgeCount, GetArea=face.GetArea)

        def extreme(x, y, z, *outputs):
            point = max(face.points, key=lambda p: clearance._dot(p, (x, y, z)))
            for output, coordinate in zip(outputs, point):
                self.assertEqual(output.vt, 0x4005)
                output.value = coordinate*.001
            return True

        return NS(IsTemporaryBody=True, GetType=1, GetFaces=[copy], GetFaceCount=1,
                  GetExtremePoint=Mock(side_effect=extreme), _FlagAsMethod=Mock())

    def prove(self, count=4, origin=(0., 0., 0.), radius_mm=5.):
        return clearance.prove_clearance(self.app, self.document, self.target, self.groups,
                                         origin, self.axis, count, radius_mm=radius_mm)

    def test_all_pairs_and_32_exact_extrema(self):
        faces = [face for group in self.groups for face in group]
        sheets = [self.sheet(face) for face in faces]
        for face, sheet in zip(faces, sheets):
            face._oleobj_.InvokeTypes.side_effect = None
            face._oleobj_.InvokeTypes.return_value = sheet
        result = self.prove()
        self.assertEqual(result["method"], "native-trimmed-face-extrema")
        self.assertEqual(result["checked_pairs"], 28)
        self.assertAlmostEqual(result["minimum_gap_mm"], .7498)
        for face, sheet in zip(faces, sheets):
            face._oleobj_.GetIDsOfNames.assert_called_once_with("CreateSheetBody")
            face._oleobj_.InvokeTypes.assert_called_once_with(59, 0, 1, (9, 0), ())
            sheet._FlagAsMethod.assert_called_once_with("GetExtremePoint")
            self.assertEqual(sheet.GetExtremePoint.call_count, 4)

    def test_triangle_checks_all_native_walls_and_retains_the_same_pair_count(self):
        self.groups = (self.groups[0], self.wall_faces(((3.65, -.35), (4.15, 0.), (3.65, .35))))
        result = self.prove()
        self.assertEqual(result["checked_pairs"], 28)
        self.assertAlmostEqual(result["minimum_gap_mm"], .7498)
        for member in [face for group in self.groups for face in group]:
            member._oleobj_.InvokeTypes.assert_called_once()

    def test_relocation_and_reversed_axis(self):
        reference = self.prove()
        origin = (127.5, 0., -62.)
        for group in self.groups:
            for face in group:
                face.points = [tuple(v+d for v, d in zip(p, origin)) for p in face.points]
        self.axis = (0., 1., 0.)
        self.assertAlmostEqual(self.prove(origin=origin)["minimum_gap_mm"], reference["minimum_gap_mm"])

    def test_native_interior_bulge_can_overlap_with_clear_vertices(self):
        # A trim need not attain its extrema at vertices. Mock the kernel
        # returning the tip of a bulge from inside the trimmed sidewall.
        self.assertGreater(self.prove()["minimum_gap_mm"], 0.)
        self.groups[0][1].points.append((3.8, 15., 0.))
        with self.assertRaisesRegex(ValueError, "cannot prove separation"):
            self.prove()

    def test_same_seed_rotated_collision_despite_seed_separation(self):
        self.assertGreater(self.prove()["minimum_gap_mm"], 0.)
        with self.assertRaisesRegex(ValueError, r"seed 1 position 0 and seed 1 position 1"):
            self.prove(count=16)

    def test_cannot_use_touching_or_near_touching_boxes(self):
        for xmin in (2.9, 2.9001):
            self.groups = (self.groups[0], self.walls(xmin, 4.15, .35))
            with self.assertRaisesRegex(ValueError, "cannot prove separation"):
                self.prove()

    def test_seed_envelope_must_clear_the_cylindrical_rim(self):
        with self.assertRaisesRegex(ValueError, "cylindrical rim"):
            self.prove(radius_mm=4.16)

    def test_wrong_body_and_duplicate_face_stop_before_copy(self):
        face = self.groups[0][0]
        face.body = object()
        with self.assertRaisesRegex(ValueError, "target body"):
            self.prove()
        face.body = self.target
        self.groups[1][0] = face
        with self.assertRaisesRegex(ValueError, "duplicate clearance face"):
            self.prove()
        for group in self.groups:
            for member in group:
                member._oleobj_.InvokeTypes.assert_not_called()

    def test_unavailable_unchanged_or_approximate_api_cannot_substitute(self):
        face = self.groups[0][0]
        native = face._oleobj_
        sheet = self.sheet(face)
        native.InvokeTypes.side_effect = None
        native.GetIDsOfNames.return_value = 60
        with self.assertRaisesRegex(ValueError, "unexpected CreateSheetBody member"):
            self.prove()
        native.InvokeTypes.assert_not_called()
        native.GetIDsOfNames.return_value = 59
        native.InvokeTypes.return_value = None
        with self.assertRaisesRegex(ValueError, "sheet is unavailable"):
            self.prove()
        native.InvokeTypes.return_value = sheet
        sheet.GetExtremePoint.side_effect = None
        for value in (False, True):
            sheet.GetExtremePoint.return_value = value
            with self.assertRaisesRegex(ValueError, "extreme point is unavailable"):
                self.prove()
        sheet.IsTemporaryBody = False
        with self.assertRaisesRegex(ValueError, "not a temporary surface"):
            self.prove()

    def test_mismatched_trim_and_changed_document_are_rejected(self):
        face = self.groups[0][0]
        sheet = self.sheet(face)
        sheet.GetFaces[0].GetArea *= 1.01
        with patch.object(face._oleobj_, "InvokeTypes", return_value=sheet):
            with self.assertRaisesRegex(ValueError, "different trimmed area"):
                self.prove()
        with patch.object(clearance, "_state", side_effect=[
            (self.before, None, self.document), (dict(self.before, update_stamp=73), None, self.document),
        ]):
            with self.assertRaisesRegex(ValueError, "document changed"):
                self.prove()

    def test_basis_for_tilted_axis_is_orthonormal(self):
        axis = (0., .6, .8)
        u, v = clearance._basis(axis)
        for direction in (u, v):
            self.assertAlmostEqual(math.hypot(*direction), 1.)
            self.assertAlmostEqual(clearance._dot(axis, direction), 0.)
        self.assertAlmostEqual(clearance._dot(u, v), 0.)
