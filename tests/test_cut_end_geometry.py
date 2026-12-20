import math
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from swcli.hosts import windows_cut_end_geometry as cut


class CutEndGeometryTests(unittest.TestCase):
    def fixture(self, offset=0):
        width, height, thickness = 26.0, 18.0, 12.0
        center, radius = [3.0, -2.0], 2.5
        depth = thickness - offset
        disk = math.pi * radius**2
        cylinder = math.tau * radius * depth
        area = 2 * (width * height + (width + height) * thickness) + cylinder - (0 if offset else 2 * disk)
        volume = width * height * thickness - disk * depth
        body = SimpleNamespace(GetMassProperties=lambda _: (0, 0, 0, volume / 1e9, area / 1e6))
        faces, face_handles = [], []

        def face(kind, face_area, geometry):
            handle = object()
            faces.append(dict(surface_kind=kind, area_mm2=face_area,
                              surface_geometry={"available": True, kind: geometry}))
            face_handles.append(SimpleNamespace(face=handle, body=body))
            return handle

        def plane(axis, sign, position, face_area):
            point, normal = [0, 0, 0], [0, 0, 0]
            point[axis], normal[axis] = position, sign
            return face("plane", face_area, dict(point_mm=point, outward_normal=normal))

        for sign in (-1, 1):
            plane(0, sign, sign * width / 2, height * thickness)
            plane(1, sign, sign * height / 2, width * thickness)
        entry = plane(2, -1, 0, width * height - disk)
        target = plane(2, 1, thickness, width * height - (0 if offset else disk))
        wall = face("cylinder", cylinder, dict(axis_direction=[0, 0, -1],
                                               axis_point_mm=[*center, 4], radius_mm=radius))
        end = plane(2, -1, depth, disk) if offset else target

        edges, edge_handles = [], []

        def edge(kind, start, stop, geometry=None, adjacent=(), interval=math.tau):
            edges.append(dict(curve_kind=kind, curve_geometry=geometry,
                              parameter_data=dict(start_point_mm=start, end_point_mm=stop,
                                                  u_min_native=0, u_max_native=interval)))
            edge_handles.append(SimpleNamespace(edge=SimpleNamespace(GetTwoAdjacentFaces2=adjacent), body=body))

        x0, x1, y0, y1 = -13, 13, -9, 9
        for x in (x0, x1):
            for y in (y0, y1):
                edge("line", (x, y, thickness), (x, y, 0))
        for z in (0, thickness):
            for x in (x0, x1):
                edge("line", (x, y0, z), (x, y1, z))
            for y in (y0, y1):
                edge("line", (x1, y, z), (x0, y, z))
        for z, cap in ((0, entry), (depth, end)):
            start = (center[0] + radius, center[1], z)
            geometry = dict(available=True, circle=dict(center_mm=[*center, z], radius_mm=radius,
                                                        axis_direction=[0, 0, 1]))
            edge("circle", start, start, geometry, (cap, wall))
        if offset:
            edge("line", (center[0] + radius, center[1], 0), (center[0] + radius, center[1], depth))

        document = object()
        app = SimpleNamespace(IsSame=lambda a, b: int(a is b))
        observed_faces = dict(ok=True, body_count=1, faces=faces, face_count=len(faces))
        observed_edges = dict(ok=True, body_count=1, edges=edges, edge_count=len(edges))
        expected = dict(width_mm=width, height_mm=height, thickness_mm=thickness, center_mm=center,
                        radius_mm=radius, depth_mm=depth, volume_mm3=volume, surface_area_mm2=area,
                        face_count=len(faces))
        return SimpleNamespace(app=app, document=document, body=body, target=target, entry=entry, wall=wall,
                               offset=offset, faces=observed_faces, face_handles=face_handles,
                               edges=observed_edges, edge_handles=edge_handles, expected=expected)

    def observe(self, model, states=None):
        if states is None:
            states = [dict(update_stamp=42), dict(update_stamp=42)]
        with (
            patch.object(cut, "_state", side_effect=[(state, None, model.document) for state in states]),
            patch.object(cut, "_single_body", return_value=model.body),
            patch.object(cut, "observe_part_faces_with_handles", return_value=(model.faces, model.face_handles)),
            patch.object(cut, "observe_part_edges_with_handles", return_value=(model.edges, model.edge_handles)),
        ):
            return cut.observe_cut_geometry(model.app, model.document, model.target, offset_mm=model.offset)

    def test_through_and_blind_offset(self):
        for offset in (0, 3.25):
            with self.subTest(offset=offset):
                model = self.fixture(offset)
                result = self.observe(model)
                self.assertEqual(result.keys(), model.expected.keys())
                for field, expected in model.expected.items():
                    if isinstance(expected, float):
                        self.assertAlmostEqual(result[field], expected)
                    else:
                        self.assertEqual(result[field], expected)

    def test_foreign_target_with_matching_geometry_cannot_bind(self):
        model = self.fixture()
        model.target = object()
        with self.assertRaisesRegex(cut._FeatureError, "not a unique plane"):
            self.observe(model)

    def test_wrong_signed_back_face_rejected(self):
        model = self.fixture()
        model.target = model.entry
        with self.assertRaisesRegex(cut._FeatureError, r"outer \+Z"):
            self.observe(model)

    def test_wrong_floor_offset_rejected(self):
        model = self.fixture(3)
        model.faces["faces"][-1]["surface_geometry"]["plane"]["point_mm"][2] -= .01
        with self.assertRaisesRegex(cut._FeatureError, "wrong blind-hole floor position"):
            self.observe(model)

    def test_floor_circle_requires_exact_face_adjacency(self):
        model = self.fixture(3)
        model.edge_handles[13].edge.GetTwoAdjacentFaces2 = (model.target, model.wall)
        with self.assertRaisesRegex(cut._FeatureError, "required face"):
            self.observe(model)

    def test_partial_circle_rejected_even_with_equal_endpoints(self):
        model = self.fixture()
        model.edges["edges"][13]["parameter_data"]["u_max_native"] = math.pi
        with self.assertRaisesRegex(cut._FeatureError, "full coaxial"):
            self.observe(model)

    def test_incomplete_face_census_rejected(self):
        model = self.fixture()
        model.faces["face_count"] += 1
        with self.assertRaisesRegex(cut._FeatureError, "face census"):
            self.observe(model)

    def test_metrics_and_state_each_required(self):
        model = self.fixture(3)
        with self.assertRaisesRegex(cut._FeatureError, "changed document state"):
            self.observe(model, states=[dict(update_stamp=42), dict(update_stamp=43)])
        measure = model.body.GetMassProperties
        model.body.GetMassProperties = lambda density: (*measure(density)[:4], .1)
        with self.assertRaisesRegex(cut._FeatureError, "surface area differs"):
            self.observe(model)
