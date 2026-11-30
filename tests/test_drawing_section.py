"""Portable checks for the bounded straight drawing section candidate."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from swcli.cli import _typed_operation, build_parser
from swcli.daemon.server import _preserve_table_or_detail_receipt
from swcli.hosts.windows_drawing_details import _create_section, _section
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import validate_operation_result


class DrawingSectionTests(unittest.TestCase):
    def test_cli_requires_exact_context_and_bounded_vertical_cut(self):
        args = build_parser().parse_args([
            "drawing", "section-create", "--sheet", "Sheet1", "--parent-view", "Front",
            "--source-path", r"C:\box.SLDPRT", "--configuration", "Default", "--label", "A",
            "--parent-sketch-line-y-mm", "-20", "20", "--position-mm", "220", "150",
            "--document", "d-abc123", "--lease", "l-abcdefgh1234", "--if-update-stamp", "4",
        ])
        operation, values, _, document, stamp, lease = _typed_operation(args)
        self.assertEqual(operation, "drawing.section-create")
        self.assertEqual(values["parent_sketch_line_y_mm"], [-20, 20])
        context = dict(document_id=document, expected_update_stamp=stamp, lease_id=lease)
        validate_operation_request(operation, values, **context)
        for change in ({"label": "B"}, {"parent_sketch_line_y_mm": [20, -20]},
                       {"parent_sketch_line_y_mm": [0, 10]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_operation_request(operation, dict(values, **change), **context)
        with self.assertRaises(ValueError):
            validate_operation_request(operation, values, **dict(context, lease_id=None))

    def test_native_section_attempt_uses_exact_line_and_one_full_cut_call(self):
        app = SimpleNamespace(IsSame=lambda first, second: int(first is second))
        line = SimpleNamespace(Select4=Mock(return_value=True), GetStartPoint2=SimpleNamespace(X=0, Y=-.02, Z=0),
                               GetEndPoint2=SimpleNamespace(X=0, Y=.02, Z=0))
        manager = SimpleNamespace(CreateLine=Mock(return_value=line))
        child = object()
        selection = SimpleNamespace(CreateSelectData=object(), GetSelectedObjectCount2=lambda mark: 1,
                                    GetSelectedObject6=lambda index, mark: line)
        document = SimpleNamespace(CreateSectionViewAt5=Mock(return_value=child), SelectionManager=selection)
        self.assertIs(_create_section(app, document, manager, [-.02, .02], (.22, .15), "A"), child)
        manager.CreateLine.assert_called_once_with(0., -.02, 0., 0., .02, 0.)
        document.CreateSectionViewAt5.assert_called_once_with(.22, .15, 0., "A", 1, None, 0.)
        line.Select4.assert_called_once_with(False, selection.CreateSelectData)
        document.CreateSectionViewAt5.reset_mock()
        selection.GetSelectedObject6 = lambda index, mark: object()
        with self.assertRaisesRegex(RuntimeError, "selection must contain only"):
            _create_section(app, document, manager, [-.02, .02], (.22, .15), "A")
        line.GetEndPoint2.X = .01
        with self.assertRaisesRegex(RuntimeError, "native input line differs"):
            _create_section(app, document, manager, [-.02, .02], (.22, .15), "A")
        document.CreateSectionViewAt5.assert_not_called()

    def test_read_requires_native_reverse_binding_and_one_straight_line(self):
        app = SimpleNamespace(IsSame=lambda first, second: int(first is second))
        parent = SimpleNamespace(Type=7, GetName2="Front",
                                 GetSectionLineInfo2=(1., 0., 1., 0., 0., -.02, 0., 0., .02, 0.))
        section = SimpleNamespace(GetView=parent, GetLabel="A", GetPartialSection=False, GetLineInfo=(0., -.02, 0., 0., .02, 0.))
        child = SimpleNamespace(Type=2, GetSection=section)
        section.GetSectionView = child
        path = r"C:\box.SLDPRT"
        record = dict(name="Section A-A", path=path, configuration="Default")
        result = {"views": [{}, record]}
        _section(app, [parent, child], parent, result, "A", path, "Default")
        self.assertEqual(result["section"]["native_line_vertices"], [0., -.02, 0., 0., .02, 0.])
        original_info = parent.GetSectionLineInfo2
        parent.GetSectionLineInfo2 = (*original_info[:2], 2., *original_info[3:])
        with self.assertRaisesRegex(RuntimeError, "expected one native section line and segment"):
            _section(app, [parent, child], parent, result, "A", path, "Default")
        parent.GetSectionLineInfo2 = original_info
        section.GetSectionView = parent
        with self.assertRaisesRegex(RuntimeError, "reverse binding"):
            _section(app, [parent, child], parent, result, "A", path, "Default")

    def test_late_worker_failure_keeps_section_mutation_and_first_error(self):
        operation = "drawing.section-create"
        mutation = dict(attempted=True, may_have_changed=True)
        first = dict(type="RuntimeError", message="first native error")
        original = dict(action=operation, ok=False, mutation=mutation, verified=True,
                        error=first, document={"malformed": object()})
        receipt = _preserve_table_or_detail_receipt({}, operation, original, RuntimeError("worker error"))["result"]
        self.assertEqual(receipt, dict(ok=False, action=operation, mutation=mutation,
                                      error=dict(first, worker_error=dict(type="RuntimeError", message="worker error"))))
        validate_operation_result(operation, receipt)
