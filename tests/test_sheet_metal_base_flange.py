from contextlib import ExitStack
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from swcli import PROTOCOL_VERSION
from swcli.cli import build_parser, _typed_operation
from swcli.daemon.server import _preserve_profile_feature_worker_receipt
from swcli.hosts import windows_sheet_metal as native
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import validate_operation_result
from swcli.sdk import Client


ACTION = "feature.sheet-metal-base-flange"
CONTEXT = {"document_id": "d-ab1234", "expected_update_stamp": 42, "lease_id": "l-abcdefghjkmn"}
VALUES = {"sketch_id": "s-ab1234"}


class SheetMetalContractTests(unittest.TestCase):
    def test_requires_all_three_context_values_and_exposes_only_fixed_profile_input(self):
        validate_operation_request(ACTION, VALUES, **CONTEXT)
        for key in CONTEXT:
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_operation_request(ACTION, VALUES, **{k: v for k, v in CONTEXT.items() if k != key})
        with self.assertRaises(ValueError):
            validate_operation_request(ACTION, dict(VALUES, thickness_mm=1.7), **CONTEXT)

    def test_cli_and_sdk_forward_the_same_exact_request(self):
        args = build_parser().parse_args([
            "feature", "sheet-metal-base-flange", VALUES["sketch_id"], "--document",
            CONTEXT["document_id"], "--if-update-stamp", "42", "--lease", CONTEXT["lease_id"], "--json",
        ])
        self.assertEqual(_typed_operation(args), (ACTION, VALUES, True, *CONTEXT.values()))
        client = Client()
        with patch.object(client, "_execute") as execute:
            client.feature.sheet_metal_base_flange(**VALUES, **CONTEXT)
        execute.assert_called_once_with(ACTION, VALUES, request_id=None, **CONTEXT)

    def test_mcp_generic_execute_forwards_context(self):
        bridge = DaemonBridge(session_id="sheet-metal")
        with patch("swcli.mcp.call_daemon", return_value={
            "api_version": PROTOCOL_VERSION, "duration_ms": 0, "success": False, "request_id": "mcp-test",
            "error": {"code": "DocumentUpdateConflict", "message": "stale"},
        }) as execute:
            result = bridge.call("execute", {
                "operation": ACTION, "parameters": VALUES, "request_id": "mcp-test", **CONTEXT,
            })
        self.assertEqual(result["error"]["code"], "DocumentUpdateConflict")
        self.assertEqual(execute.call_args.args, (ACTION, VALUES))
        for key, value in CONTEXT.items():
            self.assertEqual(execute.call_args.kwargs[key], value)

    def test_worker_postflight_keeps_first_error_and_mutation_boundary(self):
        receipt = {"ok": False, "action": ACTION, **VALUES, "cleanup_errors": [],
                   "mutation": {"attempted": True, "creation_returned": True, "may_have_changed": True},
                   "error": {"type": "SheetMetalGeometryMismatch", "message": "first"}}
        response = {}
        _preserve_profile_feature_worker_receipt(
            response, {"operation": ACTION, "parameters": VALUES}, receipt, RuntimeError("late"))
        self.assertEqual(response["result"]["error"], receipt["error"])
        self.assertEqual(response["result"]["mutation"], receipt["mutation"])
        self.assertEqual(response["result"]["cleanup_errors"][0]["stage"], "worker-postflight")
        validate_operation_result(ACTION, response["result"])


class SheetMetalNativeBoundaryTests(unittest.TestCase):
    def setUp(self):
        mocks = ExitStack()
        self.addCleanup(mocks.close)
        self.app = Mock(RevisionNumber="33.5.0")
        self.sketch = Mock()
        self.sketch.Is3D = False
        self.sketch_feature = Mock()
        self.sketch_feature.GetSpecificFeature2.return_value = self.sketch
        self.sketch_feature.Select2.return_value = True
        self.document = Mock()
        self.document.GetType.return_value = 1
        self.document.IsOpenedReadOnly = False
        self.document.IsOpenedViewOnly = False
        self.document.GetConfigurationNames.return_value = ("Default",)
        self.document.GetBodies2.return_value = ()
        self.selection = Mock()
        self.selection.GetSelectedObjectCount2.side_effect = (0, 0, 1, 0)
        self.selection.GetSelectedObject6.return_value = self.sketch_feature
        self.document.SelectionManager = self.selection
        self.manager = Mock()
        self.allowance = SimpleNamespace()
        self.data = SimpleNamespace(GetCustomBendAllowance=lambda: self.allowance, Initialize=Mock())
        self.manager.CreateDefinition.return_value = self.data
        self.feature = Mock(Name="Base-Flange1")
        self.feature.GetTypeName2.return_value = "SMBaseFlange"
        self.manager.CreateFeature.return_value = self.feature
        self.document.FeatureManager = self.manager
        self.state = {"update_stamp": 42, "editing": False, "configuration": "Default", "modified": True}

        def value(obj, name):
            member = getattr(obj, name)
            if obj is self.document and name in ("SelectionManager", "FeatureManager"):
                return member
            return member() if callable(member) else member

        for name, callback in {
            "_native_windows": lambda: True,
            "_com_value": value,
            "_state": lambda app, doc: (dict(self.state), None, self.document),
            "_same": lambda app, a, b: a is b,
            "_running_command": lambda app: {"ui_active": False},
            "_unabsorbed_profile": lambda app, doc, sketch: sketch,
            "_standard_plane": lambda *a, **kw: object(),
            "calibrated_revolve_plane": lambda frame: "front",
            "_sketch_transform": lambda sketch: [],
            "_sketch_has_plane": lambda *a, **kw: True,
            "observe_rectangle_profile": lambda sketch: SimpleNamespace(
                native_segment_count=6, construction_segment_count=2, bounds_mm=(-40, -20, 40, 20)),
        }.items():
            mocks.enter_context(patch.object(native, name, side_effect=callback))
        self.observe = mocks.enter_context(patch.object(native, "_observe", return_value={"definition": {}}))

    def create(self, template_verified=True):
        return native.create_sheet_metal_base_flange_windows(
            app=self.app, document=self.document, sketch_feature=self.sketch_feature, expected_update_stamp=42,
            template_verified=template_verified)

    def test_unverified_template_and_stale_update_stop_before_mutation(self):
        for template_verified, stamp, error in (
            (False, 42, "SheetMetalTemplateUnverified"), (True, 41, "DocumentUpdateConflict"),
        ):
            with self.subTest(error=error):
                self.state["update_stamp"] = stamp
                result, feature = self.create(template_verified)
                self.assertIsNone(feature)
                self.assertEqual(result["error"]["type"], error)
                self.assertFalse(any(result["mutation"].values()))
        self.manager.CreateDefinition.assert_not_called()

    def test_exact_native_definition_and_single_create(self):
        result, feature = self.create()
        self.assertTrue(result["ok"], result)
        self.assertIs(feature, self.feature)
        self.assertEqual((self.data.Thickness, self.data.BendRadius, self.data.KFactor), (0.0015, 0.001, 0.4))
        self.assertEqual((self.allowance.Type, self.allowance.KFactor), (2, 0.4))
        self.data.Initialize.assert_called_once_with(False, True, self.allowance, False, 1, False, 0.0, 0.0, 0.0)
        self.manager.CreateDefinition.assert_called_once_with(34)
        self.manager.CreateFeature.assert_called_once_with(self.data)

    def test_post_create_failure_retains_exact_handle_and_first_error(self):
        self.observe.side_effect = RuntimeError("native readback failed")
        self.document.ClearSelection2.side_effect = [None, RuntimeError("cleanup failed")]
        result, feature = self.create()
        self.assertFalse(result["ok"])
        self.assertIs(feature, self.feature)
        self.assertTrue(all(result["mutation"].values()))
        self.assertEqual(result["error"]["message"], "native readback failed")
        self.assertEqual(result["cleanup_errors"], [{"stage": "clear-selection", "error": "cleanup failed"}])
