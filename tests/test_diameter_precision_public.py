"""Portable contracts for the public Diameter document default."""
from typing import get_type_hints
import unittest
from unittest import mock

import test_dimension_format as format_tests
from swcli.cli import _typed_operation, build_parser
from swcli.daemon.operations import DocumentUpdateConflict, execute_operation
from swcli.hosts import windows_diameter_precision as adapter
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import validate_operation_result
from swcli.sdk import Client


OP = "document.diameter-precision"


class DiameterPrecisionTests(unittest.TestCase):
    def setUp(self):
        self.fixture = format_tests.DimensionFormatTests()
        self.fixture.setUp()
        self.app = self.fixture.app
        self.app.RevisionNumber = "33.5.0"
        self.document = self.fixture.document
        self.document.IsOpenedReadOnly = lambda: True
        self.getter = self.fixture.extension.GetUserPreferenceInteger
        self.document_id = self.fixture.entry.document_id

    def read(self, **context):
        return execute_operation(self.app, OP, {}, documents=self.fixture.documents,
                                 **{"document_id": self.document_id, **context})

    def test_exact_read_on_background_readonly_part(self):
        for value in (0, 3, 8):
            with self.subTest(value=value), mock.patch.object(adapter, "_native_windows", return_value=True):
                self.getter.reset_mock()
                self.getter.return_value = value
                self.getter.side_effect = None
                result = self.read(expected_update_stamp=7)
                validate_operation_result(OP, result)
                self.assertIs(result["ok"], True, result)
                self.assertEqual(result["primary_precision"], value)
                self.assertIs(result["document"]["active"], False)
                self.getter.assert_called_once_with(24, 204)
        self.fixture.fixture.assert_no_setters()
        self.app.ActivateDoc3.assert_not_called()

    def test_invalid_native_scalar_or_scope_returns_no_value(self):
        self.getter.side_effect = (True, -2, 9, None)
        with mock.patch.object(adapter, "_native_windows", return_value=True):
            for _ in range(4):
                result = self.read()
                self.assertIs(result["ok"], False, result)
                self.assertNotIn("primary_precision", result)
            self.getter.reset_mock()
            self.app.RevisionNumber = "33.4.0"
            self.assertIs(self.read()["ok"], False)
            self.app.RevisionNumber = "33.5.0"
            self.document.GetType = lambda: 2
            self.assertIs(adapter.read_diameter_precision_windows(app=self.app, document=self.document)["ok"], False)
        self.document.GetType = lambda: 1
        with mock.patch.object(adapter, "_native_windows", return_value=False):
            self.assertIs(self.read()["ok"], False)
        self.getter.assert_not_called()

    def test_guard_context_and_missing_write(self):
        with self.assertRaises(DocumentUpdateConflict):
            self.read(expected_update_stamp=6)
        for values, context in (({}, {}), ({"value": 3}, {"document_id": self.document_id}),
                                ({}, {"document_id": self.document_id, "lease_id": "l-deadbeef0000"})):
            with self.subTest(values=values, context=context), self.assertRaises(ValueError):
                validate_operation_request(OP, values, **context)
        self.getter.assert_not_called()
        self.assertNotIn(OP + "-set", OPERATION_CATALOG)
        self.assertFalse(hasattr(Client().document, "diameter_precision_set"))

    def test_cli_and_generated_sdk_send_exact_context(self):
        parser = build_parser()
        args = parser.parse_args(["document", "diameter-precision", "--document", self.document_id,
                                  "--if-update-stamp", "7", "--json"])
        self.assertEqual(_typed_operation(args), (OP, {}, True, self.document_id, 7, None))
        with self.assertRaisesRegex(ValueError, "requires --document"):
            _typed_operation(parser.parse_args(["document", "diameter-precision", "--json"]))
        with mock.patch.object(adapter, "_native_windows", return_value=True):
            self.getter.side_effect = None
            self.getter.return_value = 3
            result = self.read()
        wire = {"api_version": "swcli/v1", "success": True, "request_id": "read-once",
                "duration_ms": 1.0, "result": result}
        method = Client().document.diameter_precision
        self.assertIs(get_type_hints(method)["document_id"], str)
        with mock.patch("swcli.sdk.client.call_daemon", return_value=wire) as call:
            self.assertEqual(method(document_id=self.document_id, expected_update_stamp=7,
                                    request_id="read-once").require_result(), result)
        call.assert_called_once()
        self.assertEqual(call.call_args.args, (OP, {}))
        self.assertEqual(call.call_args.kwargs["document_id"], self.document_id)
        self.assertEqual(call.call_args.kwargs["expected_update_stamp"], 7)
