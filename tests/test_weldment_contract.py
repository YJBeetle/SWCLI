import unittest
from types import SimpleNamespace
from unittest.mock import patch

from swcli.hosts import windows_weldments
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.weldment_contract import PATH_LENGTH_MM, PROFILE_CONFIGURATION, WELDMENT_OPERATION


class WeldmentContractTests(unittest.TestCase):
    def test_only_fixed_profile_and_length_with_explicit_cas_and_lease(self):
        context = dict(document_id="d-000001", expected_update_stamp=1, lease_id="l-000000000001")
        parameters = {"configuration": PROFILE_CONFIGURATION, "length_mm": PATH_LENGTH_MM}
        self.assertEqual(validate_operation_request(WELDMENT_OPERATION, parameters, **context), parameters)
        for parameter, value in (("length_mm", 199), ("length_mm", True), ("configuration", "Default"),
                                 ("profile", r"C:\tmp\other.sldlfp")):
            with self.subTest(parameter=parameter, value=value), self.assertRaises(ValueError):
                validate_operation_request(WELDMENT_OPERATION, dict(parameters, **{parameter: value}), **context)
        for key, value in (("document_id", "active"), ("expected_update_stamp", None), ("lease_id", None)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_operation_request(WELDMENT_OPERATION, parameters, **dict(context, **{key: value}))

    def test_stale_native_stamp_refuses_before_mutation(self):
        app = SimpleNamespace(RevisionNumber="33.5.0")
        document = object()
        with patch.object(windows_weldments, "_native_windows", return_value=True), patch.object(
            windows_weldments, "_state", return_value=({"update_stamp": 2}, None, document),
        ):
            result, feature = windows_weldments.create_weldment_windows_with_handle(
                app=app, document=document, expected_update_stamp=1,
            )
        self.assertIsNone(feature)
        self.assertEqual(result["error"]["type"], "DocumentUpdateConflict")
        self.assertFalse(any(result["mutation"].values()))
        self.assertEqual(result["cleanup_errors"], [])
        validate_operation_result(WELDMENT_OPERATION, result)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(WELDMENT_OPERATION, dict(result, mutation={"attempted": True}))
