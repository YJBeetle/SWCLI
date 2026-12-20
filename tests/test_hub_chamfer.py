"""Only the observed upper rim and the verified resulting cone are eligible."""
import math
import unittest

from swcli.hosts.windows_hub_chamfer import _faces, _rings
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from test_fillet_contract import success


def faces():
    rows = [dict(surface_kind="plane", surface_geometry=dict(plane=dict(
        point_mm=[2, 1, z], outward_normal=[0, 0, sign])))
        for z, sign in [(0, -1), (3, -1), (8, 1), (10, 1)]]
    for r in [8, 1.5, 3, 3, .75, .75]:
        rows.append(dict(surface_kind="cylinder", surface_geometry=dict(
            face_normal_opposes_surface=r != 8, cylinder=dict(
                axis_point_mm=[2, 1, 5.5], axis_direction=[0, 1, 0] if r < 1 else [0, 0, 1],
                radius_mm=r))))
    return rows


def edges():
    rows = [dict(curve_kind="unclassified", parameter_data=dict(curve_type=3004)) for _ in range(4)]
    for r, z in [(8, 10), (3, 10), (1.5, 3), (3, 3), (1.5, 8), (3, 8), (3, 0), (8, 0)]:
        start = [2+r, 1, z]
        rows.append(dict(curve_kind="circle", curve_geometry=dict(circle=dict(
            center_mm=[2, 1, z], radius_mm=r, axis_direction=[0, 0, 1])),
            parameter_data=dict(u_min_native=0, u_max_native=math.tau,
                                start_point_mm=start, end_point_mm=start)))
    return rows


class HubChamferTests(unittest.TestCase):
    def test_shoulder_normals_and_cross_axis(self):
        self.assertEqual(_faces(faces(), False), 3)
        for i in range(4):
            rows = faces()
            rows[i]["surface_geometry"]["plane"]["outward_normal"][2] *= -1
            with self.assertRaises(ValueError):
                _faces(rows, False)
        rows = faces()
        rows[-1]["surface_geometry"]["cylinder"]["axis_point_mm"][2] += .1
        with self.assertRaises(ValueError):
            _faces(rows, False)

    def test_cone_required_only_after_edit(self):
        rows = faces()
        with self.assertRaises(ValueError):
            _faces(rows, True)
        cone = dict(axis_direction=[0, 0, 1], radius_mm=6, half_angle_rad=math.pi/4,
                    axis_point_mm=[2, 1, 10])
        rows.append(dict(surface_kind="cone", surface_geometry=dict(
            cone=cone, face_normal_opposes_surface=False)))
        self.assertEqual(_faces(rows[::-1], True), 0)
        with self.assertRaises(ValueError):
            _faces(rows, False)
        cone["half_angle_rad"] += .01
        with self.assertRaises(ValueError):
            _faces(rows, True)

    def test_reject_inner_lower_or_partial_rim(self):
        self.assertEqual(_rings(edges(), 4)[8, 10], 4)
        for index in [0, 5, 11]:
            with self.assertRaises(ValueError):
                _rings(edges(), index)
        rows = edges()
        rows[4]["parameter_data"]["u_max_native"] = math.pi
        with self.assertRaises(ValueError):
            _rings(rows, 4)

    def test_volume_and_target_cannot_be_transplanted(self):
        result = success()
        del result["radius_mm"]
        result["feature"]["type"] = "Chamfer"
        result.update(action="feature.chamfer", distance_mm=2, before_volume_mm3=1810.7949771507087,
                      after_volume_mm3=1718.641606130391)
        proof = dict(passed=True, distance_mm=2, second_distance_mm=2, edge_count=1,
                     tangent_propagation=False, target="cross-drilled-hub-outer-rim")
        result["verification"] = proof
        validate_operation_result("feature.chamfer", result)
        for change in (dict(after_volume_mm3=1718), dict(before_volume_mm3=12000, after_volume_mm3=11980),
                       dict(verification=dict(proof, target="other")),
                       dict(verification={k: v for k, v in proof.items() if k != "target"})):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result("feature.chamfer", dict(result, **change))

    def test_flange_result_cannot_be_used_on_other_stock(self):
        result = success()
        del result["radius_mm"]
        result["feature"]["type"] = "Chamfer"
        proof = dict(passed=True, distance_mm=2, second_distance_mm=2, edge_count=1,
                     tangent_propagation=False, target="flanged-hub-outer-rim")
        result.update(action="feature.chamfer", distance_mm=2, before_volume_mm3=4337.145310754717,
                      after_volume_mm3=4157.027331948902, verification=proof)
        validate_operation_result("feature.chamfer", result)
        for change in (dict(before_volume_mm3=4337), dict(after_volume_mm3=4157),
                       dict(verification=dict(proof, target="cross-drilled-hub-outer-rim")),
                       dict(verification=dict(proof, second_distance_mm=3))):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result("feature.chamfer", dict(result, **change))
