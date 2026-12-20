import unittest
from unittest.mock import patch

from swcli import cli
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client

OP = "sketch.set-grid"
CTX = dict(document_id="d-abc123", expected_update_stamp=12, lease_id="l-abc123abc123")
PARAMS = dict(sketch_id="s-abc123", anchor_id="se-" + "a"*32,
              from_x_mm=10., from_y_mm=7., pitch_x_mm=11., pitch_y_mm=8., from_diameter_mm=3.5, diameter_mm=4.)


STEPS = ["width", "center_x", "height", "center_y", "diameter"]


def receipt():
    return dict(**PARAMS, action=OP, ok=True, session_id="test", may_have_changed=True,
                attempted_steps=STEPS, completed_steps=STEPS, drivers=["dx", "cx", "dy", "cy", "d"],
                configuration="Default", cleanup_errors=[], measured_diameter_mm=4., original_center_mm=[39, 37.5],
                centers_mm=[[33.5, 33.5], [33.5, 41.5], [44.5, 33.5], [44.5, 41.5]],
                document=dict(title="P", path="", type=1, modified=True, update_stamp=16,
                              document_id=CTX["document_id"], active=True, current=True))


class SetGridTests(unittest.TestCase):
    def test_interfaces(self):
        args = cli.build_parser().parse_args(["sketch", "set-grid", "s-abc123", "--anchor-id",
            PARAMS["anchor_id"], "--from-x-mm", "10", "--from-y-mm", "7", "--pitch-x-mm", "11",
            "--pitch-y-mm", "8", "--from-diameter-mm", "3.5", "--diameter-mm", "4", "--document", CTX["document_id"], "--if-update-stamp", "12",
            "--lease", CTX["lease_id"], "--json"])
        self.assertEqual(cli._typed_operation(args), (OP, PARAMS, True, *CTX.values()))
        response = dict(api_version="swcli/v1", request_id="grid", duration_ms=5, success=True, result=receipt())
        with patch("swcli.sdk.client.call_daemon", return_value=response) as sdk, \
             patch("swcli.mcp.call_daemon", return_value=response) as mcp:
            Client(session_id="test").sketch.set_grid(**PARAMS, **CTX, request_id="grid")
            DaemonBridge(session_id="test").call("execute", dict(operation=OP, parameters=PARAMS,
                                                               request_id="grid", **CTX))
        for transport in (sdk, mcp):
            self.assertEqual(transport.call_args.args, (OP, PARAMS))

    def test_context_and_bounds(self):
        for override in (dict(anchor_id="bad"), dict(from_x_mm=True), dict(pitch_y_mm=float("nan")),
                         dict(from_y_mm=-1), dict(pitch_x_mm=10.00000001), dict(pitch_x_mm=10, pitch_y_mm=7, diameter_mm=3.5),
                         dict(diameter_mm=False), dict(from_diameter_mm=0)):
            with self.subTest(override=override), self.assertRaises(ValueError):
                validate_operation_request(OP, dict(PARAMS, **override), **CTX)
        for key in CTX:
            with self.assertRaises(ValueError):
                validate_operation_request(OP, PARAMS, **dict(CTX, **{key: None}))

    def test_partial_receipts(self):
        validate_operation_result(OP, receipt())
        for update in (dict(completed_steps=["width"]), dict(attempted_steps=STEPS[::-1]), dict(drivers=["x", "x"]),
                       dict(original_center_mm=[39, 38]), dict(measured_diameter_mm=3.), dict(pitch_x_mm=9.), dict(cleanup_errors=["failed"])):
            with self.subTest(update=update), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(receipt(), **update))
        failure = dict(receipt(), ok=False, error=dict(type="ValueError", message="failed"),
                       attempted_steps=STEPS[:2], completed_steps=STEPS[:1])
        validate_operation_result(OP, failure)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, dict(failure, may_have_changed=False))

    def test_rechecks_second_driver_after_first_rebuild(self):
        from contextlib import ExitStack
        from types import SimpleNamespace as NS
        from unittest.mock import Mock
        from swcli.hosts import windows_hole_pitch as host

        doc = NS(IsOpenedReadOnly=False, IsOpenedViewOnly=False, SketchManager=NS(ActiveSketch=None),
                 SelectionManager=NS(GetSelectedObjectCount2=lambda _: 0), GetUpdateStamp=12)
        app = NS(RevisionNumber="33.5.0", ActiveDoc=doc)
        feature = NS(GetSpecificFeature2=object())
        width = Mock(SetSystemValue3=Mock(return_value=0))
        height = Mock()
        def rebuild():
            doc.GetUpdateStamp += 1
            return True

        doc.EditRebuild3 = rebuild

        def inspect(*, native_index, **kwargs):
            right = 44 if doc.GetUpdateStamp == 12 else 45
            for i, (x, y) in enumerate(((34, 34), (34, 41), (right, 34), (right, 41))):
                native_index[i] = dict(geometry=dict(kind="arc", complete_circle=True,
                    center_mm=dict(x=x, y=y, z=0), radius_mm=1.75), references=dict(center=PARAMS["anchor_id"]))
            native_index[4] = dict(geometry=dict(kind="line", start_mm=dict(x=50, y=30, z=0),
                                                end_mm=dict(x=50, y=50, z=0)))
            return dict(ok=True, model_to_sketch_transform=[])

        initial = (dict(width="dx", height="dy", center_x="cx", center_y="cy", diameter="d"), dict(width=width, height=height), {})
        with ExitStack() as stack:
            for name, value in (("_native_windows", True), ("_same", True), ("_health", None),
                                ("_configuration", "Default"), ("_variant", None),
                                ("_running_command", dict(ui_active=False))):
                stack.enter_context(patch.object(host, name, return_value=value))
            stack.enter_context(patch.object(host, "inspect_sketch_windows", side_effect=inspect))
            stack.enter_context(patch.object(host, "_bindings", side_effect=[initial, ValueError("Y read-only")]))
            result = host.set_grid(app, doc, feature, ("test", "d-abc123", "s-abc123", 12), PARAMS, lambda: None)
        self.assertFalse(result["ok"])
        self.assertIn("Y read-only", result["error"]["message"])
        self.assertEqual(result["attempted_steps"], ["width"])
        self.assertTrue(result["may_have_changed"])
        width.SetSystemValue3.assert_called_once()
        height.SetSystemValue3.assert_not_called()
        validate_operation_result(OP, result)

    def test_order_and_unchanged_axes(self):
        from swcli.hole_pitch import grid_steps
        self.assertEqual(grid_steps(PARAMS), STEPS)
        self.assertEqual(grid_steps(dict(PARAMS, diameter_mm=3., pitch_y_mm=7.)),
                         ["diameter", "width", "center_x"])
        self.assertEqual(grid_steps(dict(PARAMS, pitch_x_mm=10., pitch_y_mm=7.)), ["diameter"])
        self.assertEqual(grid_steps(dict(PARAMS, pitch_x_mm=10., diameter_mm=3.5)), ["height", "center_y"])

    def test_clearance_before_compensation(self):
        from swcli.hole_pitch import grid_plan
        rows = [dict(geometry=dict(kind="arc", complete_circle=True,
                                   center_mm=dict(x=x, y=y, z=0), radius_mm=1.75))
                for x in (34, 44) for y in (34, 41)]
        rows.append(dict(geometry=dict(kind="line", start_mm=dict(x=50, y=30, z=0),
                                       end_mm=dict(x=50, y=50, z=0))))
        self.assertEqual(grid_plan(rows, PARAMS)[-1][2][-1], (44.5, 41.5))
        # The final right column at 46.5 fits, but it first moves to 49.
        for override, message in [(dict(pitch_x_mm=15.), "intermediate"),
                                  (dict(from_diameter_mm=3.), "initial grid diameter"),
                                  (dict(diameter_mm=8.), "touch")]:
            with self.subTest(override=override), self.assertRaisesRegex(ValueError, message):
                grid_plan(rows, dict(PARAMS, **override))
