"""Chamfer exposes typed evidence for the fixed equal-distance and angle-distance chamfers."""
import unittest

from swcli.cli import build_parser, _typed_operation
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result

from test_fillet_contract import success


class ChamferContractTests(unittest.TestCase):
    def test_cli_and_write_context(self):
        args = build_parser().parse_args([
            "feature", "chamfer", "e-ab12cd", "--distance-mm", "2.54", "--document", "d-ab12cd",
            "--if-update-stamp", "12", "--lease", "l-ab12cd34ef56", "--json",
        ])
        self.assertEqual(_typed_operation(args), (
            "feature.chamfer", {"entity_id": "e-ab12cd", "distance_mm": 2.54}, True,
            "d-ab12cd", 12, "l-ab12cd34ef56"))
        spec = OPERATION_CATALOG["feature.chamfer"]
        self.assertTrue(spec.selected_document and spec.lease_guarded and spec.temporary_activation)
        for token, distance in (("f-ab12cd", 2.54), ("e-ab12cd", 0), ("e-ab12cd", float("inf")), ("e-ab12cd", 2.1)):
            with self.assertRaises(ValueError):
                validate_operation_request("feature.chamfer", {"entity_id": token, "distance_mm": distance},
                                           document_id="d-ab12cd", expected_update_stamp=12, lease_id="l-ab12cd34ef56")

    def test_modes_and_context_remain_closed(self):
        parameters = {"entity_id": "e-ab12cd", "distance_mm": 2.54}
        context = dict(document_id="d-ab12cd", expected_update_stamp=12, lease_id="l-ab12cd34ef56")
        validate_operation_request("feature.chamfer", parameters, **context)
        for field, value in (("chamfer_type", 2), ("chamfer_type", 18), ("angle_deg", 45)):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                validate_operation_request("feature.chamfer", dict(parameters, **{field: value}), **context)
        for field, value in (("lease_id", None), ("expected_update_stamp", None), ("document_id", "active")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_operation_request("feature.chamfer", parameters, **dict(context, **{field: value}))

    def test_readback_requires_width_angle_and_native_kind(self):
        result = success()
        del result["radius_mm"]
        result.update(action="feature.chamfer", distance_mm=2.54, after_volume_mm3=11967.742)
        result["feature"].update(name="Chamfer1", type="Chamfer")
        result["verification"] = dict(passed=True, distance_mm=2.54, angle_deg=45,
                                       edge_count=1, tangent_propagation=True)
        validate_operation_result("feature.chamfer", result)
        for field, value in (("angle_deg", 30), ("distance_mm", 3), ("tangent_propagation", False)):
            broken = dict(result, verification=dict(result["verification"], **{field: value}))
            with self.subTest(field=field), self.assertRaises(OperationResultInvalid):
                validate_operation_result("feature.chamfer", broken)
        del result["verification"]["angle_deg"]
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result("feature.chamfer", result)


    def test_equal_distance_requires_both_readbacks(self):
        parameters = {"entity_id": "e-ab12cd", "distance_mm": 2}
        validate_operation_request("feature.chamfer", parameters, document_id="d-ab12cd",
                                   expected_update_stamp=12, lease_id="l-ab12cd34ef56")
        result = success()
        del result["radius_mm"]
        result.update(action="feature.chamfer", distance_mm=2, after_volume_mm3=11980)
        result["feature"].update(name="Chamfer1", type="Chamfer")
        result["verification"] = dict(passed=True, distance_mm=2, second_distance_mm=2,
                                       edge_count=1, tangent_propagation=False)
        validate_operation_result("feature.chamfer", result)
        for wrong_proof in (dict(result["verification"], second_distance_mm=2.54),
                            dict(result["verification"], tangent_propagation=True),
                            dict(result["verification"], angle_deg=45)):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result("feature.chamfer", dict(result, verification=wrong_proof))
