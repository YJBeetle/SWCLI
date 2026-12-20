"""A round rim needs a complete coaxial body and enough radial and axial stock."""
import math
from types import SimpleNamespace
import unittest

from swcli.cylinder_chamfer import SECOND_TARGET, TARGET, volumes
from swcli.hosts.windows_cylinder_chamfer import _bind, _match
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from test_fillet_contract import success


def rim(z, radius):
    point = [5+radius, -2, z]
    return dict(curve_kind="circle", curve_geometry=dict(circle=dict(
        center_mm=[5, -2, z], axis_direction=[0, 0, 1], radius_mm=radius)),
        parameter_data=dict(start_point_mm=point, end_point_mm=point,
                            u_min_native=0, u_max_native=math.tau))


class CylinderChamferTests(unittest.TestCase):
    def test_clearance_and_resolution(self):
        for dimensions in [(5, 3, 8), (8, 0, 2), (2, 0, 5), (4, -1, 10),
                           (4, 0, float("inf")), (1e8, 0, 5), (5, True, 6)]:
            with self.subTest(dimensions=dimensions), self.assertRaises(ValueError):
                volumes(*dimensions)
        before, after = volumes(10, 0, 12)
        self.assertAlmostEqual(before, 1200*math.pi)
        self.assertAlmostEqual(after, 3652.625058573733)

    def test_bottom_setback_preserves_bore_and_opposite_rim(self):
        stock = ([5, -2, 0], [0, 0, -1], 12.5, 4, 7)
        edges = [rim(7, 4), rim(7, 12.5), rim(0, 4), rim(2, 12.5), rim(0, 10.5)]
        self.assertEqual(_match(edges, *stock, True)["end"], 4)
        for wrong in (edges[:-1], edges + edges[:1], edges[:3]+[rim(-2, 12.5), edges[-1]],
                      [rim(7, 4.01)] + edges[1:]):
            with self.assertRaises(ValueError):
                _match(wrong, *stock, True)
        edges[0]["parameter_data"]["u_max_native"] = math.pi
        with self.assertRaises(ValueError):
            _match(edges, *stock, True)

    def test_second_end_requires_original_setback_and_remaining_wall(self):
        with self.assertRaises(ValueError):
            volumes(10, 0, 4, opposite=True)
        stock = ([5, -2, 0], [0, 0, -1], 10, 0, 12)
        edges = [rim(10, 10), rim(0, 10), rim(12, 8)]
        self.assertEqual(_match(edges, *stock, False, True)["end"], 1)
        both = [edges[0], rim(0, 8), edges[2], rim(2, 10)]
        self.assertEqual(_match(both, *stock, True, True)["far_wall"], 0)
        for wrong in ([rim(10.1, 10)] + both[1:], both[:2] + [rim(12, 8.1), both[3]],
                      both[:-1], both + [rim(2, 10)]):
            with self.assertRaises(ValueError):
                _match(wrong, *stock, True, True)

    def test_disk_rejects_eccentric_or_tilted_opposite_rim(self):
        stock = ([5, -2, 7], [0, 0, 1], 8, 0, 7)
        for key, value in (("center_mm", [5.01, -2, 0]), ("axis_direction", [0, 1, 0])):
            edges = [rim(0, 8), rim(7, 8)]
            edges[0]["curve_geometry"]["circle"][key] = value
            with self.assertRaises(ValueError):
                _match(edges, *stock, False)

    def test_face_edge_identity_is_bidirectional(self):
        a, b = object(), object()
        app = SimpleNamespace(IsSame=lambda first, second: int(first is second))
        face = SimpleNamespace(GetEdgeCount=1, GetEdges=[a])
        handles = [SimpleNamespace(edge=b)]
        with self.assertRaises(ValueError):
            _bind(app, face, handles, [0])
        app.IsSame = lambda first, second: int(first is a)
        with self.assertRaises(ValueError):
            _bind(app, face, handles, [0])

    def test_wire_geometry_must_match_volume_and_target(self):
        result = success()
        del result["radius_mm"]
        result["feature"]["type"] = "Chamfer"
        before, after = volumes(12.5, 4, 7)
        proof = dict(passed=True, distance_mm=2, second_distance_mm=2, edge_count=1,
                     tangent_propagation=False, target=TARGET, outer_radius_mm=12.5,
                     bore_radius_mm=4, length_mm=7)
        result.update(action="feature.chamfer", distance_mm=2, before_volume_mm3=before,
                      after_volume_mm3=after, verification=proof)
        validate_operation_result("feature.chamfer", result)
        for key in ("length_mm", "outer_radius_mm", "target", "bore_radius_mm"):
            invalid = dict(proof)
            del invalid[key]
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result("feature.chamfer", dict(result, verification=invalid))
        for change in (dict(length_mm=7.1), dict(bore_radius_mm=10.5), dict(outer_radius_mm=13)):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result("feature.chamfer", dict(result, verification=dict(proof, **change)))

        second = dict(result, verification=dict(proof, target=SECOND_TARGET))
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result("feature.chamfer", second)
        second.update(before_volume_mm3=after, after_volume_mm3=2*after-before)
        validate_operation_result("feature.chamfer", second)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result("feature.chamfer", dict(second, verification=proof))
