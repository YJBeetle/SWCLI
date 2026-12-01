from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from swcli.hosts import windows_dimxpert


def dispatch(**members):
    return SimpleNamespace(_oleobj_=SimpleNamespace(), **members)


class DimXpertFeatureTests(unittest.TestCase):
    def setUp(self):
        self.app = SimpleNamespace(RevisionNumber="33.5.0")
        self.invoke = Mock()
        self.document = SimpleNamespace(
            GetType=1, GetSaveFlag=False, GetUpdateStamp=10,
            ConfigurationManager=SimpleNamespace(ActiveConfiguration=SimpleNamespace(Name="默认")),
            Extension=SimpleNamespace(_oleobj_=SimpleNamespace(Invoke=self.invoke)),
        )

    def read(self, part):
        self.invoke.return_value = dispatch(DimXpertPart=part)
        with patch.object(windows_dimxpert.sys, "platform", "win32"):
            return windows_dimxpert.read_dimxpert_features_windows(app=self.app, document=self.document)

    def test_missing_dimxpert_part_is_a_successful_empty_result(self):
        result = self.read(None)
        self.assertTrue(result["ok"])
        self.assertIs(result["dimxpert_part_present"], False)
        self.assertEqual(result["feature_types"], [])
        self.invoke.assert_called_once_with(195, 0, 2, True, "默认", False)

    def test_feature_types_preserve_native_order_and_duplicates(self):
        part = dispatch(GetFeatureCount=4, GetFeatures=[dispatch(Type=kind) for kind in (1, 2, 1, 7)])
        result = self.read(part)
        self.assertTrue(result["ok"])
        self.assertIs(result["dimxpert_part_present"], True)
        self.assertEqual(result["feature_types"], [1, 2, 1, 7])

    def test_incomplete_enumeration_reports_failure(self):
        result = self.read(dispatch(GetFeatureCount=1, GetFeatures=None))
        self.assertFalse(result["ok"])
        self.assertNotIn("feature_types", result)
