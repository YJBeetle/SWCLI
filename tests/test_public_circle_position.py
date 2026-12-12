"""Exercise the public registry, native circle adapter, and wire contracts together."""

from copy import deepcopy
import math
from types import SimpleNamespace as NS
import unittest
from unittest import mock

import test_circle_position as fixtures
from swcli.circle_position import CREATE, DISCOVER, MOVE
from swcli.cli import build_parser, _typed_operation
from swcli.daemon import operations
from swcli.daemon.documents import DocumentLeaseConflict, DocumentRegistry
from swcli.hosts import windows_positioned_hole as native
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result


class PublicCircleTests(unittest.TestCase):
    def setUp(self):
        f = self.fixture = fixtures.CirclePositionTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.app.GetDocuments = lambda: (f.document,)
        f.document.GetTitle = "Part1"
        f.document.GetSaveFlag = False
        f.document.GetBodies2 = lambda *args: [NS(GetType=0, IsSheetMetal=False)]
        f.diagnostics.update(issues=[], issue_count=0, scanned_feature_count=3, limit=500)
        f.sketch.ModelToSketchTransform = NS(ArrayData=(*native._FRONT, 0, 0, 0))
        self.boss = NS(GetTypeName2="Extrusion", GetNextFeature=None, GetFirstSubFeature=None,
                       GetNextSubFeature=None, GetID=3)
        f.feature.GetNextFeature = self.boss
        self.stock = dict(model_to_sketch_transform=native._FRONT,
                          geometry=dict(kind="rectangle", width_mm=40, height_mm=30,
                                        center_mm=dict(x=0, y=0, z=0)))
        for key, value in (("stock_profile", lambda *args: self.stock),
                           ("measure_part_windows", self.measure)):
            patch = mock.patch.object(native, key, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.registry = DocumentRegistry(f.app)
        self.entry = self.registry.register(f.document)
        self.sketch = self.registry.register_sketch(self.entry, f.feature)
        self.diameter = self.registry.register_dimension(self.entry, self.sketch, f.dimension)

    def measure(self, *, document):
        f = self.fixture
        area = 9 * math.pi if self.boss.GetNextFeature else 0
        ratio = -1000 * area / (1200 - area)
        return {"ok": True, "metrics": dict(
            solid_body_count=1, volume_mm3=12000 - 10 * area, surface_area_mm2=3800 + area * 42 / 9,
            centroid_mm=dict(x=f.center.X * ratio, y=f.center.Y * ratio, z=5))}

    def invoke(self, operation, **params):
        response = operations.execute_operation(
            self.fixture.app, operation, dict(sketch_id=self.sketch, **params),
            documents=self.registry, document_id=self.entry.document_id,
            expected_update_stamp=self.fixture.document.GetUpdateStamp)
        validate_operation_result(operation, response)
        return response

    def cut(self):
        created = self.invoke(CREATE, diameter_id=self.diameter)
        self.assertTrue(created["ok"], created)
        self.attach_cut()

    def attach_cut(self):
        f = self.fixture
        f.feature.GetOwnerFeature = f.cut
        self.boss.GetNextFeature = f.cut
        f.cut.GetParents = (f.feature,)
        f.cut.GetID = 4
        f.cut.GetNextFeature = f.cut.GetFirstSubFeature = f.cut.GetNextSubFeature = None
        f.cut.GetDefinition = NS(GetEndCondition=lambda _: 1, ReverseDirection=True,
                                 FromType=0, GetDraftWhileExtruding=lambda _: False,
                                 BothDirections=False, IsThinFeature=False, FeatureScope=False)

    def test_cut_then_two_moves_and_independent_reopen(self):
        f = self.fixture
        self.cut()
        for axis, target in (("x", 8), ("y", 7)):
            moved = self.invoke(MOVE, axis=axis, value_mm=target)
            self.assertTrue(moved["ok"], moved)
            self.assertEqual(moved["geometry_mm"]["center_" + axis], target)
            invalid = deepcopy(moved)
            invalid["metrics"]["centroid_mm"]["x"] *= -1
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(MOVE, invalid)
        self.assertEqual(f.document.EditRebuild3.call_count, 2)
        self.assertFalse(self.invoke(DISCOVER)["ok"])
        f.document.IsOpenedReadOnly = True
        f.document.GetPathName = "plate.SLDPRT"
        f.displays.reverse()
        self.registry = DocumentRegistry(f.app)
        self.entry = self.registry.register(f.document)
        self.sketch = self.registry.register_sketch(self.entry, f.feature)
        observed = self.invoke(DISCOVER)
        self.assertTrue(observed["ok"], observed)
        self.assertEqual(observed["geometry_mm"], dict(diameter=6, center_x=8, center_y=7))
        self.assertFalse(self.entry.circle_positions or self.entry.dimensions)
        self.assertFalse(self.invoke(MOVE, axis="x", value_mm=4)["ok"])
        self.assertEqual(len(f.writes), 2)

    def test_plate_and_bound_dimension_required_before_mutation(self):
        self.stock["geometry"]["width_mm"] = 39
        self.assertFalse(self.invoke(CREATE, diameter_id=self.diameter)["ok"])
        self.stock["geometry"]["width_mm"] = 40
        self.entry.dimensions[self.diameter].sketch_id = self.registry.register_sketch(self.entry, NS(GetID=9))
        with self.assertRaises(operations.UnsupportedDimensionKind):
            self.invoke(CREATE, diameter_id=self.diameter)
        self.fixture.document.AddHorizontalDimension2.assert_not_called()

    def test_partial_creation_does_not_issue_edit_authority(self):
        self.fixture.document.AddVerticalDimension2.side_effect = RuntimeError("lost Y")
        partial = self.invoke(CREATE, diameter_id=self.diameter)
        self.assertEqual(set(partial["created"]), {"center_x"})
        self.assertTrue(partial["modification_may_have_happened"])
        self.assertFalse(self.entry.circle_positions)

    def test_axis_guard_binding_and_lost_rebuild(self):
        f = self.fixture
        self.cut()
        f.cut.GetDefinition.ReverseDirection = False
        self.assertFalse(self.invoke(MOVE, axis="x", value_mm=8)["ok"])
        f.cut.GetDefinition.ReverseDirection = True
        self.assertFalse(self.invoke(MOVE, axis="y", value_mm=12)["ok"])
        self.assertFalse(f.writes)
        f.document.EditRebuild3.return_value = False
        failed = self.invoke(MOVE, axis="x", value_mm=8)
        self.assertFalse(failed["ok"])
        self.assertTrue(failed["modification_may_have_happened"])
        self.assertFalse(self.entry.circle_positions)
        self.assertFalse(self.invoke(MOVE, axis="y", value_mm=7)["ok"])
        self.assertEqual(len(f.writes), 1)

    def test_context_guards(self):
        params = dict(sketch_id=self.sketch, diameter_id=self.diameter)
        with self.assertRaises(operations.DocumentUpdateConflict):
            operations.execute_operation(self.fixture.app, CREATE, params, documents=self.registry,
                                         document_id=self.entry.document_id, expected_update_stamp=12)
        self.registry.acquire_lease(self.entry, session_id="other", ttl_seconds=60)
        with self.assertRaises(DocumentLeaseConflict):
            self.invoke(CREATE, diameter_id=self.diameter)
        self.fixture.edit_call.assert_not_called()

    def test_requests_and_cli(self):
        doc = self.entry.document_id
        for operation, extra, args in (
            (CREATE, {"diameter_id": self.diameter}, ["--diameter-id", self.diameter]),
            (MOVE, dict(axis="x", value_mm=8), ["--axis", "x", "--value-mm", "8"]),
            (DISCOVER, {}, []),
        ):
            values = dict(sketch_id=self.sketch, **extra)
            parsed = build_parser().parse_args([*operation.split("."), self.sketch, *args,
                                                "--document", doc, "--if-update-stamp", "11", "--json"])
            self.assertEqual(_typed_operation(parsed), (operation, values, True, doc, 11, None))
            for target, stamp in ((doc, None), ("active", 11), (doc, True), (None, 11)):
                with self.assertRaises(ValueError):
                    validate_operation_request(operation, values, document_id=target, expected_update_stamp=stamp)
        for axis, amount in (("z", 1), ("y", 0), ("x", -1), ("x", True), ("x", math.nan)):
            with self.assertRaises(ValueError):
                validate_operation_request(MOVE, dict(sketch_id=self.sketch, axis=axis, value_mm=amount),
                                           document_id=doc, expected_update_stamp=11)

    def test_hidden_owned_revision_only(self):
        app = NS(Visible=False, RevisionNumber="33.5.0")
        native.require_position_host(app, owned=True, visible=False)
        for owned, visible, live, version in ((False, False, False, "33.5.0"), (True, True, False, "33.5.0"),
                                              (True, False, True, "33.5.0"), (True, False, False, "33.4.0")):
            app.Visible, app.RevisionNumber = live, version
            with self.assertRaises(RuntimeError):
                native.require_position_host(app, owned=owned, visible=visible)

    def test_public_gate_cli_and_sdk_mcp_transport(self):
        import importlib.util
        from pathlib import Path
        import tempfile
        from swcli.mcp import DaemonBridge
        from swcli.sdk import Client

        gate_path = Path(__file__).resolve().parents[1] / "scripts/ci/gate_support/public_circle.py"
        spec = importlib.util.spec_from_file_location("public_circle", gate_path)
        gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gate)
        parser = build_parser()
        f = self.fixture
        labels = set()

        def dispatch(operation, parameters, *, document_id, expected_update_stamp, **kwargs):
            return operations.execute_operation(
                f.app, operation, parameters, documents=self.registry, session_id="circle",
                document_id=document_id, expected_update_stamp=expected_update_stamp)

        def wire(operation, parameters, **kwargs):
            self.assertEqual(kwargs["session_id"], "circle")
            result = dispatch(operation, parameters, **kwargs)
            validate_operation_result(operation, result)
            return dict(api_version="swcli/v1", success=True, result=result,
                        request_id=kwargs["request_id"], duration_ms=1)

        def cli(label, *argv, expected=0):
            self.assertNotIn(label, labels)
            labels.add(label)
            op, params, _, doc, stamp, lease = _typed_operation(parser.parse_args([*argv, "--json"]))
            validate_operation_request(op, params, document_id=doc, expected_update_stamp=stamp, lease_id=lease)
            if op in (MOVE, CREATE, DISCOVER):
                try:
                    result = dispatch(op, params, document_id=doc, expected_update_stamp=stamp)
                    validate_operation_result(op, result)
                except operations.DocumentUpdateConflict:
                    result = dict(ok=False, error=dict(type="DocumentUpdateConflict"))
                self.assertEqual(expected, int(not result["ok"]))
                return result
            if op == "feature.cut-extrude":
                self.attach_cut()
            if op == "document.save-as":
                f.document.GetPathName = params["output"]
                Path(params["output"]).write_bytes(b"simulated")
            if op == "document.open":
                f.document.IsOpenedReadOnly = True
                self.registry = DocumentRegistry(f.app)
                self.entry = self.registry.register(f.document)
                self.sketch = self.registry.register_sketch(self.entry, f.feature)
            description = self.registry.describe(self.entry)
            return dict(ok=True, document=description, count=0, documents=[],
                        sketch=dict(sketch_id=self.sketch), dimension=dict(dimension_id=self.diameter),
                        end_condition="through-all", rebuilt=True, needs_rebuild_after=0, diagnostics=f.diagnostics,
                        metrics=self.measure(document=f.document)["metrics"], api_saved=True,
                        save_errors=0, save_warnings=0, api_errors=0, api_warnings=0, read_only=True,
                        sketches=[dict(absorbed=True, sketch_id=k) for k in ("s-ab12cd", self.sketch)],
                        segments=[dict(geometry=dict(complete_circle=params.get("sketch_id") == self.sketch))])

        sdk = Client(session_id="circle")
        bridge = DaemonBridge(session_id="circle")

        def sdk_call(label, operation, parameters, **context):
            method = getattr(sdk.dimension, operation.split(".")[1].replace("-", "_"))
            return method(**parameters, **context).require_result()

        def mcp_call(label, operation, parameters, **context):
            response = bridge.call("execute", dict(operation=operation, parameters=parameters, **context))
            self.assertTrue(response["success"], response)
            return response["result"]

        with tempfile.TemporaryDirectory() as directory, mock.patch(
                "swcli.mcp.call_daemon", side_effect=wire), mock.patch(
                "swcli.sdk.client.call_daemon", side_effect=wire):
            report = gate.run(NS(cli=cli, sdk=sdk_call, mcp=mcp_call, session="circle"), Path(directory))
        self.assertEqual(len(f.writes), 2)
        self.assertEqual(len(report["rejections"]), 3)
        self.assertEqual(report["geometry_mm"], dict(diameter=6, center_x=8, center_y=7))

    def worker(self, operation, *, restore_error=False, malformed=False):
        from contextlib import contextmanager
        from swcli.daemon import server
        from swcli.hosts.native_sequence import NativeCommandRestoreFailed

        f = self.fixture
        f.app.Visible, f.app.RevisionNumber, f.app.GetProcessID = False, "33.5.0", 1234
        values = dict(diameter_id=self.diameter) if operation == CREATE else dict(axis="x", value_mm=8)
        request = dict(request_id="circle-worker", operation=operation, document_id=self.entry.document_id,
                       parameters=dict(sketch_id=self.sketch, **values), expected_update_stamp=11)

        @contextmanager
        def sequence(*args, **kwargs):
            yield
            if restore_error:
                raise NativeCommandRestoreFailed(RuntimeError("command restore failed"), None)

        def execute(*args, **kwargs):
            result = operations.execute_operation(*args, **kwargs)
            if malformed:
                result["document"]["type"] = "invalid"
            return result

        responses, lifecycle, client = mock.Mock(), mock.Mock(), mock.Mock()
        with mock.patch.dict("sys.modules", {"pythoncom": mock.Mock(), "win32com": mock.Mock(client=client),
                                             "win32com.client": client}), \
                mock.patch.object(server, "acquire_resident_app", return_value=(f.app, True)), \
                mock.patch.object(server, "wait_windows_host_ready", return_value=0), \
                mock.patch.object(server, "DocumentRegistry", return_value=self.registry), \
                mock.patch.object(server, "_describe_app", return_value={"process_id": 1234}), \
                mock.patch.object(server, "_wait_for_worker_request", side_effect=[request, None]) as wait, \
                mock.patch.object(server, "native_api_sequence", side_effect=sequence), \
                mock.patch.object(server, "execute_operation", side_effect=execute):
            server._worker_main(mock.Mock(), responses, lifecycle, False, 120, False)
        responses.put.assert_called_once()
        reply = responses.put.call_args.args[0]
        self.assertFalse(reply["success"])
        self.assertFalse(reply["result"]["ok"])
        self.assertTrue(reply["result"]["modification_may_have_happened"])
        validate_operation_result(operation, reply["result"])
        self.assertFalse(self.entry.circle_positions)
        retired = lifecycle.put.call_args.args[0].get("event") == "host-disconnected"
        self.assertEqual(wait.call_count, 1 if retired else 2)
        return reply, retired

    def test_prompt_restore_failure_retires_worker_after_preserving_first_error(self):
        f = self.fixture
        toggle = f.app.SetUserPreferenceToggle

        def fail_restore(key, value):
            if value:
                raise RuntimeError("cannot restore prompt")
            return toggle(key, value)

        f.app.SetUserPreferenceToggle = fail_restore
        f.document.AddVerticalDimension2.side_effect = RuntimeError("failed Y")
        reply, retired = self.worker(CREATE)
        self.assertTrue(retired)
        self.assertFalse(f.preference)
        self.assertEqual(reply["result"]["error"]["message"], "failed Y")
        self.assertEqual(reply["result"]["cleanup_errors"][0]["stage"], "restore-prompt")
        self.assertEqual(set(reply["result"]["created"]), {"center_x"})

    def test_command_restore_failure_revokes_successful_create(self):
        reply, retired = self.worker(CREATE, restore_error=True)
        self.assertTrue(retired)
        self.assertEqual(reply["error"]["code"], "NativeCommandRestoreFailed")
        self.assertEqual(set(reply["result"]["created"]), {"center_x", "center_y"})

    def test_move_postflight_preserves_native_rejection_and_late_error(self):
        self.cut()
        self.fixture.displays[1].GetDimension2(0).SetSystemValue3.side_effect = lambda *args: 5
        reply, retired = self.worker(MOVE, restore_error=True)
        self.assertTrue(retired)
        result = reply["result"]
        self.assertEqual(result["native_status"], 5)
        self.assertEqual(result["error"]["type"], "DimensionVerificationFailed")
        self.assertEqual(result["error"]["worker_error"]["type"], "NativeCommandRestoreFailed")
        self.fixture.document.EditRebuild3.assert_not_called()

    def test_invalid_move_descriptor_revokes_binding_without_retry(self):
        self.cut()
        reply, retired = self.worker(MOVE, malformed=True)
        self.assertFalse(retired)
        self.assertEqual(reply["error"]["code"], "OperationResultInvalid")
        self.assertEqual(reply["result"]["native_status"], 0)
        self.assertNotIn("document", reply["result"])
        self.assertFalse(self.invoke(MOVE, axis="y", value_mm=7)["ok"])
        self.assertEqual(self.fixture.writes, [("X", .008, 1)])
