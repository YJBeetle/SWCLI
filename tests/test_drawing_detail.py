"""Explicit target, lease, and partial native drawing evidence."""
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from swcli.cli import _typed_operation, build_parser
from swcli.daemon import server
from swcli.hosts.windows_drawing_details import (
    _require_sheet_sketch, _target, drawing_detail_label_set_windows, drawing_detail_windows,
)
from swcli.hosts.windows_open_modes import open_explicit_document
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import validate_operation_result


TARGET = dict(sheet="Sheet1", parent_view="Drawing View1", source_path=r"C:\fixture.SLDPRT",
              configuration="Default", label="A")
GEOMETRY = dict(parent_sketch_circle_mm=[20, 15, 5], position_mm=[200, 150])
CONTEXT = dict(document_id="d-abc123", expected_update_stamp=4, lease_id="l-abcdefgh1234")


class DrawingDetailTests(unittest.TestCase):
    def test_cli_schema_and_explicit_write_context(self):
        args = build_parser().parse_args([
            "drawing", "detail-create", "--sheet", TARGET["sheet"],
            "--parent-view", TARGET["parent_view"], "--source-path", TARGET["source_path"],
            "--configuration", TARGET["configuration"], "--label", "A",
            "--parent-sketch-circle-mm", "20", "15", "5", "--position-mm", "200", "150",
            "--document", CONTEXT["document_id"], "--if-update-stamp", "4",
            "--lease", CONTEXT["lease_id"],
        ])
        operation, values, _, document, stamp, lease = _typed_operation(args)
        self.assertEqual((operation, values), ("drawing.detail-create", {**TARGET, **GEOMETRY}))
        validate_operation_request(operation, values, document_id=document,
                                   expected_update_stamp=stamp, lease_id=lease)
        self.assertTrue(OPERATION_CATALOG[operation].lease_guarded)
        self.assertFalse(OPERATION_CATALOG["drawing.detail"].temporary_activation)
        for invalid in (dict(document_id="active"), dict(expected_update_stamp=None),
                        dict(lease_id=None)):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate_operation_request(operation, values, **{**CONTEXT, **invalid})
        for invalid in (dict(source_path="fixture.SLDPRT"), dict(label="A\n"),
                        dict(parent_sketch_circle_mm=[20, 15, float("nan")]),
                        dict(position_mm=[200, 150, 1])):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate_operation_request(operation, {**values, **invalid}, **CONTEXT)

    def test_label_set_rebinds_the_same_view_and_skips_noop(self):
        parent = SimpleNamespace(GetName2=TARGET["parent_view"], Type=7)
        center = SimpleNamespace(X=.02, Y=.015, Z=0)
        segment = SimpleNamespace(GetCenterPoint2=center, GetRadius=.005)
        circle = SimpleNamespace(GetView=parent, GetLabel="A", GetDisplay=1, GetProfileItems=[segment])
        view = SimpleNamespace(Type=3, GetDetail=circle)
        circle.GetDetailView = view
        circle.SetLabel = Mock(side_effect=lambda label: setattr(circle, "GetLabel", label))
        document = SimpleNamespace(IsOpenedReadOnly=False, IsOpenedViewOnly=False, GetEditSheet=True,
                                   ActiveDrawingView=None, EditRebuild3=True, GetSaveFlag=True)
        app = SimpleNamespace(ActiveDoc=document, IsSame=lambda a, b: int(a is b))
        host = "swcli.hosts.windows_drawing_details."

        def target(_, result, **kwargs):
            result["views"] = [dict(name=TARGET["parent_view"]), dict(
                name="Drawing View4", path=TARGET["source_path"], configuration="Default",
                position=[.2, .15], scale=[1, 1], transform=[1] * 16)]
            return [parent, view], parent, result["views"][0]

        with (patch(host + "_target", side_effect=target), patch(host + "_healthy"),
              patch(host + "_dispatch", side_effect=lambda obj: obj)):
            noop = drawing_detail_label_set_windows(app=app, document=document, **TARGET, replacement="A")
            self.assertTrue(noop["verified"], noop)
            self.assertFalse(noop["mutation"]["attempted"])
            circle.SetLabel.assert_not_called()
            edited = drawing_detail_label_set_windows(app=app, document=document, **TARGET, replacement="B")
            self.assertTrue(edited["verified"], edited)
            self.assertEqual((edited["previous_label"], edited["detail"]["label"]), ("A", "B"))
            circle.SetLabel.assert_called_once_with("B")

    def test_gate_reopens_through_explicit_resolved_read_only_native_path(self):
        script = Path(__file__).resolve().parents[1] / "scripts/ci/verify-drawing-detail.py"
        spec = importlib.util.spec_from_file_location("drawing_detail_gate", script)
        gate = importlib.util.module_from_spec(spec)
        with patch.object(sys, "path", [str(script.parent), *sys.path]):
            spec.loader.exec_module(gate)

        path = r"C:\test\detail.SLDDRW"
        native_spec = SimpleNamespace(Error=0, Warning=0)
        view = SimpleNamespace(IsLightweight=False, IsModelLoaded=True, _oleobj_=object())
        native = SimpleNamespace(IsOpenedReadOnly=True, IsOpenedViewOnly=False,
                                 IsDetailingMode=False, GetViews=[(None, view)])
        app = SimpleNamespace(GetOpenDocumentByName=Mock(return_value=None),
                              GetOpenDocSpec=Mock(return_value=native_spec),
                              OpenDoc7=Mock(return_value=native))
        parser = build_parser()

        def command(*arguments):
            operation, values, *_ = _typed_operation(parser.parse_args(arguments))
            self.assertEqual(operation, "document.open")
            result = {"document": {"document_id": "reopened", "modified": False}}
            open_explicit_document(app, values["path"], 3, values["mode"], {},
                                   values["read_only"], values["configuration"], result)
            return result

        smoke = gate.DetailSmoke(directory=script.parent, host_directory=r"C:\test",
                                 endpoint="127.0.0.1:18495")
        smoke.command = Mock(side_effect=command)
        self.assertEqual(smoke.reopen_resolved_read_only("detail.SLDDRW", "original")["document_id"],
                         "reopened")
        smoke.command.assert_called_once_with("document", "open", path,
                                              "--mode", "resolved", "--read-only")
        app.OpenDoc7.assert_called_once_with(native_spec)
        self.assertIs(native_spec.ReadOnly, True)
        self.assertIs(native_spec.LightWeight, False)
        self.assertIs(native_spec.DetailingMode, False)

        native.IsOpenedReadOnly = False
        with self.assertRaisesRegex(Exception, "fresh, clean, resolved"):
            smoke.reopen_resolved_read_only("detail.SLDDRW", "original")
        native.IsOpenedReadOnly = True
        smoke.command.side_effect = None
        smoke.command.return_value = {
            "document": {"document_id": "reopened", "modified": True},
            "open_mode": dict(requested="resolved", actual="resolved", matches_request=True,
                              actual_read_only=True, view_only=False),
        }
        with self.assertRaisesRegex(Exception, "fresh, clean, resolved"):
            smoke.reopen_resolved_read_only("detail.SLDDRW", "original")

    def test_parent_preflight_accepts_named_root_with_matching_front_and_records_type(self):
        document = SimpleNamespace(GetType=3)
        selectors = {key: value for key, value in TARGET.items() if key != "label"}
        front = dict(name=TARGET["parent_view"], path=TARGET["source_path"],
                     configuration=TARGET["configuration"], transform=[1, 0, 0, 0, 1, 0, 0, 0, 1])
        parent = SimpleNamespace(Type=7, GetBaseView=None)

        def observe(doc, receipt):
            receipt.update(sheet={"name": TARGET["sheet"]}, views=[front])
            return [parent]

        with patch("swcli.hosts.windows_drawing_details._observe", side_effect=observe):
            for native_type in (6, 7):
                parent.Type = native_type
                result = {}
                self.assertIs(_target(document, result, **selectors)[1], parent)
                self.assertEqual(result["parent_native_type"], native_type)
            parent.Type = 4
            result = {}
            with self.assertRaisesRegex(RuntimeError, "IView.Type=4"):
                _target(document, result, **selectors)
            self.assertEqual(result["parent_native_type"], 4)
            parent.Type = 7
            parent.GetBaseView = object()
            with self.assertRaisesRegex(RuntimeError, "must not be derived"):
                _target(document, {}, **selectors)
            parent.GetBaseView = None
            front["transform"][0] = -1
            with self.assertRaisesRegex(RuntimeError, "standard front orientation"):
                _target(document, {}, **selectors)

    def test_drawing_accepts_only_the_active_sheet_sketch(self):
        sheet_sketch = object()
        document = SimpleNamespace(GetFirstView=SimpleNamespace(Type=1, GetSketch=sheet_sketch))
        manager = SimpleNamespace(ActiveSketch=sheet_sketch)
        app = SimpleNamespace(IsSame=lambda first, second: int(first is second))
        _require_sheet_sketch(app, document, manager)
        manager.ActiveSketch = object()
        with self.assertRaisesRegex(RuntimeError, "does not match"):
            _require_sheet_sketch(app, document, manager)

    def test_worker_preserves_detail_mutation_after_late_result_validation_fails(self):
        operation = "drawing.detail-create"
        request = dict(request_id="detail-late-validation", operation=operation,
                       parameters={**TARGET, **GEOMETRY}, **CONTEXT)
        mutation = dict(attempted=True, may_have_changed=True)
        native_error = dict(type="NativeDetailFailure", message="first native failure")
        good = dict(ok=True, action=operation, mutation=mutation, verified=True)
        damaged = dict(good, ok=False, error=native_error, document={"invalid": object()})
        wrong_action = dict(good, action="drawing.detail")
        wrong_flag = dict(good, mutation=dict(mutation, attempted=1))
        app = SimpleNamespace(RevisionNumber="33.5.0", GetProcessID=1234, CommandInProgress=False)
        com, client = Mock(), Mock()

        def late_validator(name, receipt):
            if receipt is original:
                raise RuntimeError("late result validator failure")
            return validate_operation_result(name, receipt)

        for original in (good, damaged, wrong_action, wrong_flag):
            with self.subTest(original=original):
                responses = Mock()
                with (patch.dict(sys.modules, {"pythoncom": com, "win32com": Mock(client=client),
                                               "win32com.client": client}),
                      patch.object(server, "acquire_resident_app", return_value=(app, True)),
                      patch.object(server, "wait_windows_host_ready", return_value=0),
                      patch.object(server, "DocumentRegistry"),
                      patch.object(server, "_describe_app", return_value={}),
                      patch.object(server, "_wait_for_worker_request", side_effect=[request, None]),
                      patch.object(server, "execute_operation", return_value=original) as execute,
                      patch.object(server, "validate_operation_result", side_effect=late_validator)):
                    server._worker_main(Mock(), responses, Mock(), False, 120, False)
                execute.assert_called_once()
                responses.put.assert_called_once()
                response = responses.put.call_args.args[0]
                self.assertFalse(response["success"])
                self.assertEqual(response["error"]["message"], "late result validator failure")
                if original is wrong_action or original is wrong_flag:
                    self.assertNotIn("result", response)
                    continue
                receipt = response["result"]
                self.assertFalse(receipt["ok"])
                self.assertEqual(receipt["mutation"], mutation)
                self.assertIs(original["verified"], True)
                validate_operation_result(operation, receipt)
                if original is good:
                    self.assertIs(receipt["verified"], False)
                    self.assertEqual(receipt["error"]["message"], "late result validator failure")
                else:
                    self.assertEqual(set(receipt), {"ok", "action", "mutation", "error"})
                    self.assertEqual(receipt["error"], dict(native_error, worker_error={
                        "type": "RuntimeError", "message": "late result validator failure",
                    }))

    def test_circle_failure_preserves_partial_receipt_and_first_error(self):
        source = object()
        parent = SimpleNamespace(ReferencedDocument=source)
        manager = SimpleNamespace(ActiveSketch=None, CreateCircle=Mock(side_effect=RuntimeError("circle failed")))
        sheet = Mock(side_effect=RuntimeError("restore failed"))
        document = SimpleNamespace(IsOpenedReadOnly=False, IsOpenedViewOnly=False, GetEditSheet=True,
                                   ActiveDrawingView=None, SketchManager=manager,
                                   SelectionManager=SimpleNamespace(GetSelectedObjectCount2=lambda mark: 0),
                                   ActivateSheet=sheet, ClearSelection2=Mock())
        app = SimpleNamespace(IsSame=lambda a, b: int(a is b))

        def activate(name):
            document.ActiveDrawingView = parent
            return True

        document.ActivateView = activate

        def target(doc, result, **kwargs):
            result["sheet"] = dict(name="Sheet1", properties=[6, 0, 1, 1, 0, .297, .210, 0],
                                   projection="third-angle", format_path="", format_available=False)
            result["views"] = []
            return [parent], parent, {"name": TARGET["parent_view"]}

        host = "swcli.hosts.windows_drawing_details."
        with (patch(host + "_target", side_effect=target),
              patch(host + "_active"), patch(host + "standard_layout"), patch(host + "_observe"),
              patch(host + "_source", return_value=dict(path=TARGET["source_path"],
                    configuration="Default", modified=False, needs_rebuild=0))):
            result = drawing_detail_windows(app=app, document=document, **TARGET, **GEOMETRY)
        validate_operation_result("drawing.detail-create", result)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["message"], "circle failed")
        self.assertEqual(result["mutation"], dict(attempted=True, may_have_changed=True))
        self.assertEqual(result["cleanup_errors"], [{"stage": "ActivateSheet", "error": "restore failed"}])
        manager.CreateCircle.assert_called_once()
