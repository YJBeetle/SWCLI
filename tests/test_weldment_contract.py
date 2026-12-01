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


    def test_empty_part_allows_the_observed_native_configuration_table_folder(self):
        folder = SimpleNamespace(GetTypeName2="ConfigTableFolder", GetNextFeature=None, GetFirstSubFeature=None)
        folder.GetFirstSubFeature = SimpleNamespace(GetTypeName2="NativeConfigurationTableFeature",
                                                   GetNextSubFeature=None, GetFirstSubFeature=None)
        plane = SimpleNamespace(GetTypeName2="RefPlane", GetNextFeature=folder)
        document = SimpleNamespace(GetPathName="", GetConfigurationCount=1, IsWeldment=False,
                                   GetBodies2=lambda *args: None, Extension=SimpleNamespace(HasDesignTable=False), FirstFeature=plane)
        windows_weldments._require_empty_part(document)

    def test_empty_part_rejects_saved_configured_or_modeled_targets(self):
        folder = SimpleNamespace(GetTypeName2="ConfigTableFolder", GetNextFeature=None, GetFirstSubFeature=None)
        full_folder = SimpleNamespace(GetTypeName2="ConfigTableFolder", GetNextFeature=None,
                                      GetFirstSubFeature=SimpleNamespace(GetTypeName2="DesignTable"))
        extra_child_folder = SimpleNamespace(
            GetTypeName2="ConfigTableFolder", GetNextFeature=None,
            GetFirstSubFeature=SimpleNamespace(GetTypeName2="NativeConfigurationTableFeature",
                                               GetNextSubFeature=object()),
        )
        admissible = dict(GetPathName="", GetConfigurationCount=1, IsWeldment=False, Extension=SimpleNamespace(HasDesignTable=False),
                          GetBodies2=lambda *args: (), FirstFeature=folder)
        for changed, reason in (
            ({"GetPathName": r"C:\work\part.sldprt"}, "saved-part"),
            ({"GetConfigurationCount": 2}, "configurations"),
            ({"GetConfigurationCount": True}, "configurations"),
            ({"IsWeldment": True}, "existing-weldment"),
            ({"GetBodies2": lambda *args: (object(),)}, "bodies"),
            ({"GetBodies2": lambda *args: 0}, "bodies"),
            ({"Extension": SimpleNamespace(HasDesignTable=True)}, "design-table"),
            ({"Extension": SimpleNamespace(HasDesignTable=None)}, "design-table-unavailable"),
            ({"FirstFeature": full_folder}, "configuration-table-content"),
            ({"FirstFeature": extra_child_folder}, "configuration-table-content"),
            ({"FirstFeature": SimpleNamespace(GetTypeName2="ProfileFeature")}, "feature-tree"),
        ):
            with self.subTest(reason=reason):
                with self.assertRaises(windows_weldments._EmptyPartConflict) as error:
                    windows_weldments._require_empty_part(SimpleNamespace(**dict(admissible, **changed)))
                self.assertEqual(error.exception.stage, "preflight-" + reason)

    def test_weldment_configurations_require_the_native_parent_child_pair(self):
        root = SimpleNamespace(Name="machined", Type=1, IsDerived=False, GetParent=None)
        child = SimpleNamespace(Name="welded", Type=2, IsDerived=True, GetParent=root)
        root.GetChildren = (child,)
        document = SimpleNamespace(ConfigurationManager=SimpleNamespace(ActiveConfiguration=root),
                                   GetConfigurationCount=2)
        with patch.object(windows_weldments, "_dispatch", side_effect=lambda value: value), patch.object(
            windows_weldments, "_same", side_effect=lambda app, left, right: left is right,
        ):
            self.assertEqual(windows_weldments.observe_weldment_configurations(None, document),
                             {"as_machined": "machined", "as_welded": "welded"})
            for value in (None, SimpleNamespace(Name=root.Name)):
                child.GetParent = value
                with self.assertRaisesRegex(ValueError, "child of the active"):
                    windows_weldments.observe_weldment_configurations(None, document)
            child.GetParent = root
            root.GetChildren = (child, object())
            with self.assertRaisesRegex(ValueError, "one derived configuration"):
                windows_weldments.observe_weldment_configurations(None, document)
