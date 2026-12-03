"""Public drawing instance routing and mutation/printing admission regressions."""

from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from swcli import drawing_table_instances as operations
from swcli.cli import _typed_operation, build_parser
from swcli.daemon.documents import DocumentLeaseConflict
from swcli.daemon.operations import DocumentUpdateConflict, execute_operation
from swcli.hosts import windows_revision_virtual_print as printing
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import validate_operation_result

DOCUMENT = "d-abc123"
SOURCE = "d-ab1234"
LEASE = "l-ab12cd34ef56"


class DrawingTableInstancesPublicTests(unittest.TestCase):
    def test_cli_and_discovery_offer_each_instance_command(self):
        cases = (
            ("hole-table", "inspect", [SOURCE, "--parent-view", "front", "--configuration", "Default"]),
            ("hole-table", "insert", [SOURCE, "--parent-view", "front", "--configuration", "Default"]),
            ("revision-table", "inspect", []),
            ("revision-table", "insert", ["--template", r"C:\table.sldrevtbt"]),
            ("revision-table", "edit", ["--expected-text", "", "--replacement", "checked"]),
            ("revision-table", "print-pdf", ["--output", r"C:\drawing.pdf"]),
        )
        for name, action, arguments in cases:
            with self.subTest(name=name, action=action):
                command = f"drawing.{name}.{action}"
                writes = command in operations.WRITE_OPERATIONS
                context = ["--document", DOCUMENT, "--if-update-stamp", "4"]
                if writes:
                    context += ["--lease", LEASE]
                route = _typed_operation(build_parser().parse_args(
                    ["drawing", name, action, "--sheet", "Sheet1", *arguments, *context]))
                self.assertEqual(route[0], command)
                self.assertEqual(route[1], validate_operation_request(
                    command, route[1], document_id=route[3], expected_update_stamp=route[4], lease_id=route[5]))
                spec = OPERATION_CATALOG[command]
                self.assertEqual(spec.temporary_activation, writes)
                self.assertTrue(spec.lease_guarded)

    def test_stale_stamp_and_invalid_lease_cannot_reach_native_insert(self):
        docs = Mock()
        docs.resolve.return_value = SimpleNamespace(document=object())
        docs.describe.return_value = {"update_stamp": 4}
        docs.temporarily_activate.return_value = nullcontext()
        docs.require_lease.side_effect = DocumentLeaseConflict("wrong lease")
        native = "swcli.hosts.windows_drawing_table_instances.revision_table_windows"
        with patch(native) as insert:
            for stamp, error in ((3, DocumentUpdateConflict), (4, DocumentLeaseConflict)):
                with self.subTest(stamp=stamp), self.assertRaises(error):
                    execute_operation(object(), operations.REVISION_INSERT, {"sheet": "Sheet1", "template": "table.sldrevtbt"},
                                      documents=docs, document_id=DOCUMENT, expected_update_stamp=stamp, lease_id=LEASE)
            insert.assert_not_called()
            docs.temporarily_activate.assert_not_called()

    def test_conflicting_pdf_path_refuses_before_native_snapshot_or_queue(self):
        with TemporaryDirectory() as workspace:
            artifact = Path(workspace) / "existing.pdf"
            artifact.write_bytes(b"unchanged")
            with patch.object(printing, "require_table_runtime"), patch.object(printing, "_queue") as queue, \
                    patch.object(printing, "_snapshot") as snapshot:
                result = printing.print_revision_pdf_windows(
                    app=object(), document=object(), sheet="Sheet1", output=str(artifact))
            self.assertFalse(result["ok"])
            self.assertFalse(result["print_attempted"])
            queue.assert_not_called()
            snapshot.assert_not_called()
            self.assertEqual(artifact.read_bytes(), b"unchanged")
            validate_operation_result(operations.REVISION_PRINT, {"action": operations.REVISION_PRINT, **result})

    def test_printer_pdf_must_contain_a_pdf_header_and_complete_end_marker(self):
        with TemporaryDirectory() as workspace:
            artifact = Path(workspace) / "revision.pdf"
            for invalid in (b"anything\n%%EOF", b"%PDF-1.7\nincomplete"):
                artifact.write_bytes(invalid)
                self.assertIsNone(printing._pdf_receipt(artifact))
            pdf = b"%PDF-1.7\nbody\n%%EOF\r\n"
            artifact.write_bytes(pdf)
            self.assertEqual(printing._pdf_receipt(artifact)["size_bytes"], len(pdf))


if __name__ == "__main__":
    unittest.main()
