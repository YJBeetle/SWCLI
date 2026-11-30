"""Explicit target, lease, and partial native drawing evidence."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from swcli.cli import _typed_operation, build_parser
from swcli.hosts.windows_drawing_details import drawing_detail_windows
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
