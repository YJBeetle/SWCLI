"""Offline controls for the exact offset revolve edit admission."""

import unittest
from unittest.mock import Mock, patch

from swcli.hosts import windows_revolve_angle_edit as edit
from swcli.hosts.windows_feature_inspection import _FeatureError


class RevolveAngleEditAdmissionTests(unittest.TestCase):
    def test_invalid_target_never_touches_native_state(self):
        receipt = {}
        with patch.object(edit, "_state") as state:
            with self.assertRaisesRegex(_FeatureError, "90 degree target"):
                edit.edit_offset_revolve_angle(None, None, None, expected_update_stamp=12,
                                               angle_deg=45, evidence=receipt)
        state.assert_not_called()
        self.assertFalse(any(receipt["mutation"].values()))

    def test_stale_stamp_never_accesses_feature_definition(self):
        receipt = {}
        feature = Mock()
        with patch.object(edit, "_state", return_value=({"update_stamp": 13}, None, None)):
            with self.assertRaisesRegex(_FeatureError, "stale document stamp"):
                edit.edit_offset_revolve_angle(None, None, feature, expected_update_stamp=12,
                                               angle_deg=90, evidence=receipt)
        feature.GetDefinition.assert_not_called()
        self.assertFalse(any(receipt["mutation"].values()))
