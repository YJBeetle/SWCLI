"""Contracts and mutation boundaries for the fixed-width chamfer edit."""
from contextlib import ExitStack
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from swcli.cli import _typed_operation, build_parser
from swcli.hosts import windows_chamfer_width_edit as width_edit
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk._generated import FeatureOperations

OPERATION = "feature.set-chamfer-width"
FEATURE = "f-abc123"
CONTEXT = dict(document_id="d-abc123", expected_update_stamp=12, lease_id="l-abcdefghjkmn")


class ChamferWidthEditTests(unittest.TestCase):
    def setUp(self):
        self.app = Mock()
        self.app.IsSame.side_effect = lambda first, second: int(first is second)
        self.data = Mock()
        self.data.ReleaseSelectionAccess = Mock(spec=[])
        self.data.AccessSelections.return_value = True
        self.data.SetEdgeChamferDistance.return_value = None
        self.feature = SimpleNamespace(
            GetDefinition=lambda: self.data,
            ModifyDefinition=Mock(return_value=True),
        )
        self.document = SimpleNamespace(
            IsOpenedReadOnly=False, IsOpenedViewOnly=False, GetType=1,
            GetConfigurationCount=1, GetConfigurationNames=["Default"],
            SelectionManager=SimpleNamespace(GetSelectedObjectCount2=lambda mark: 0),
            EditRebuild3=True,
            Extension=object(),
        )
        self.before = dict(configuration="Default", update_stamp=12, modified=False, editing=False)
        self.after = self.before | dict(update_stamp=14, modified=True)
        self.evidence = {}
        self.reference = object()
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(width_edit, "_null_dispatch", return_value=None))
        self.observe_state = stack.enter_context(patch.object(width_edit, "_state"))
        self.observe_state.side_effect = [
            (state, None, self.document) for state in (self.before, self.before, self.after)
        ]
        self.geometry = stack.enter_context(patch.object(width_edit, "_geometry", side_effect=[11980, 11955]))
        self.target = stack.enter_context(patch.object(width_edit, "_only_chamfer"))
        self.definition = stack.enter_context(patch.object(width_edit, "_definition", side_effect=[
            (self.observed(width), self.reference) for width in (2, 3, 3)
        ]))
        stack.enter_context(patch.object(width_edit, "_feature_id", return_value=7))
        stack.enter_context(patch.object(width_edit, "_supported_chamfer_host", return_value=True))
        stack.enter_context(patch.object(width_edit, "_running_command", return_value={"ui_active": False}))
        stack.enter_context(patch.object(width_edit, "_diagnose_features", return_value={
            "healthy": True, "truncated": False,
        }))

    @staticmethod
    def observed(width):
        return dict(native_type=2, equal_distance=False, edge_count=1, tangent_propagation=False,
                    distance_mm=width, second_distance_mm=width)

    def edit(self, *, stamp=12, width=3):
        width_edit.edit_chamfer_width(self.app, self.document, self.feature,
                                     expected_update_stamp=stamp, distance_mm=width, evidence=self.evidence)

    def test_success_verifies_original_edge_and_both_distances(self):
        self.edit()
        self.assertEqual(self.data.SetEdgeChamferDistance.call_args_list, [call(0, .003), call(1, .003)])
        self.feature.ModifyDefinition.assert_called_once()
        self.data.ReleaseSelectionAccess.assert_called_once()
        self.assertEqual([c.args[3:] for c in self.definition.call_args_list],
                         [(2,), (3, self.reference), (3, self.reference)])
        self.assertEqual(self.evidence["after"], dict(definition=self.observed(3), volume_mm3=11955))
        receipt = dict(self.evidence, ok=True, action=OPERATION, feature_id=FEATURE,
                       document=dict(title="Part", path="", type=1, modified=True, update_stamp=14))
        validate_operation_result(OPERATION, receipt)
        invalid = dict(receipt, after=dict(self.evidence["after"], definition=self.observed(2)))
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OPERATION, invalid)

    def test_wrong_stamp_or_width_stops_before_native_write(self):
        for kwargs in (dict(stamp=11), dict(width=4)):
            with self.subTest(kwargs=kwargs), self.assertRaises(width_edit._FeatureError):
                self.edit(**kwargs)
        self.target.assert_not_called()
        self.data.AccessSelections.assert_not_called()
        self.assertFalse(any(self.evidence["mutation"].values()))

    def test_read_only_or_wrong_feature_is_refused_before_selection_access(self):
        self.document.IsOpenedReadOnly = True
        with self.assertRaisesRegex(width_edit._FeatureError, "writable part"):
            self.edit()
        self.document.IsOpenedReadOnly = False
        self.target.side_effect = width_edit._FeatureError("ChamferEditTargetMismatch", "wrong target")
        with self.assertRaisesRegex(width_edit._FeatureError, "wrong target"):
            self.edit()
        self.data.AccessSelections.assert_not_called()
        self.assertFalse(any(self.evidence["mutation"].values()))

    def test_setter_failure_releases_selections_and_preserves_first_error(self):
        self.data.SetEdgeChamferDistance.return_value = False
        self.data.ReleaseSelectionAccess.side_effect = RuntimeError("cleanup")
        with self.assertRaisesRegex(width_edit._FeatureError, "distance setter refused"):
            self.edit()
        self.data.ReleaseSelectionAccess.assert_called_once()
        self.feature.ModifyDefinition.assert_not_called()
        self.assertEqual(self.evidence["cleanup_error"], "cleanup")
        self.assertEqual(self.evidence["mutation"], dict(setter_attempted=True, commit_attempted=False, committed=False))

    def test_commit_failure_is_not_reported_as_untouched(self):
        self.feature.ModifyDefinition.return_value = False
        with self.assertRaisesRegex(width_edit._FeatureError, "commit did not return true"):
            self.edit()
        self.data.ReleaseSelectionAccess.assert_called_once()
        self.assertEqual(self.evidence["mutation"], dict(setter_attempted=True, commit_attempted=True, committed=False))


    def test_public_cli_sdk_and_mcp_catalog_use_same_contract(self):
        from jsonschema import Draft202012Validator
        from swcli.operation_schemas import OPERATION_CATALOG

        args = build_parser().parse_args([
            "feature", "set-chamfer-width", FEATURE, "--distance-mm", "3", "--document", CONTEXT["document_id"],
            "--if-update-stamp", "12", "--lease", CONTEXT["lease_id"], "--json",
        ])
        parameters = dict(feature_id=FEATURE, distance_mm=3.0)
        assert _typed_operation(args) == (OPERATION, parameters, True, *CONTEXT.values())
        validate_operation_request(OPERATION, parameters, **CONTEXT)
        validator = Draft202012Validator(OPERATION_CATALOG[OPERATION].parameters)
        assert validator.is_valid(parameters)
        assert not validator.is_valid(dict(parameters, distance_mm=2))
        with self.assertRaises(ValueError):
            validate_operation_request(OPERATION, dict(parameters, distance_mm=2), **CONTEXT)
        with self.assertRaises(ValueError):
            validate_operation_request(OPERATION, parameters, **dict(CONTEXT, lease_id=None))
        with self.assertRaises(ValueError):
            validate_operation_request("feature.list", dict(chamfers=True, revolves=True))
        client = Mock()
        features = FeatureOperations(client)
        features.set_chamfer_width(**parameters, **CONTEXT)
        client._execute.assert_called_once_with(OPERATION, parameters, request_id=None, **CONTEXT)
        features.list(chamfers=True, document_id=CONTEXT["document_id"])
        assert client._execute.call_args.args == ("feature.list", {"chamfers": True})
