"""Additive public part-slot contract and portable native/worker controls."""

import json
import unittest
from unittest import mock

from swcli.cli import _typed_operation, build_parser
from swcli.daemon import server
from swcli.daemon.documents import DocumentLeaseConflict
from swcli.daemon.operations import DocumentUpdateConflict, execute_operation
from swcli.document_detailing_part_slot import PART_SLOT_FIELD, PART_SLOT_GUARDS, PART_SLOT_SNAPSHOT_FIELDS
from swcli.hosts import windows_document_detailing_part_slot as adapter
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from tests.test_detailing_slot_runner import load
from tests import test_document_detailing as fixtures
from tests.test_document_detailing_lines import RestoreFaultApp

READ, SET = adapter.READ, adapter.SET
PUBLIC_GATE = load("verify-detailing-part-slot-public.py")


class PartSlotTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.DetailingTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        fx = self.fx
        fx.app.RevisionNumber = lambda: "33.5.0"
        fx.app.GetProcessID = lambda: 1234
        fx.app.CommandInProgress = False
        fx.document.IsDetailingMode = lambda: False
        fx.document.GetViews = lambda: ((fx.view,),)
        fx.sheet.GetProperties2 = lambda: (6.0, 13.0, 1.0, 1.0, 1.0, 0.297, 0.210, 1.0)
        fx.extension.GetUserPreferenceInteger = mock.Mock(return_value=7)
        fx.constants.clear()
        fx.constants.update(adapter._REQUIRED_ENUMS)
        fx.native = {fx.constants[symbol]: ({**PART_SLOT_GUARDS, PART_SLOT_FIELD: False})[field]
                     for field, symbol in PART_SLOT_SNAPSHOT_FIELDS.items()}

    def options(self):
        return {key: self.fx.native[self.fx.constants[symbol]] for key, symbol in PART_SLOT_SNAPSHOT_FIELDS.items()}

    def params(self, value=True, expected=None):
        return dict(field=PART_SLOT_FIELD, value=value, expected_options=self.options() if expected is None else expected)

    def call(self, operation, params=None, **overrides):
        context = dict(documents=self.fx.registry, session_id="writer", document_id=self.fx.entry.document_id,
                       expected_update_stamp=7, lease_id=self.fx.lease["lease_id"] if operation == SET else None)
        context.update(overrides)
        result = execute_operation(self.fx.app, operation, params or {}, **context)
        validate_operation_result(operation, result)
        return result

    def test_public_calls_both_directions_without_changing_released_read_contracts(self):
        before = self.call(READ)
        self.assertEqual(before["options"], self.options())
        self.assertTrue(before["write_enabled"])
        self.assertEqual(len(self.call("document.detailing-options")["options"]), 2)
        self.assertEqual(len(self.call("document.detailing-line-options")["options"]), 4)
        for value in (True, False):
            result = self.call(SET, self.params(value))
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["after_set"], result["after_dirty"])
            self.assertEqual(result["options"], {**PART_SLOT_GUARDS, PART_SLOT_FIELD: value})
            self.assertTrue(result["changed"])
            self.assertTrue(result["native_return"])
            self.assertTrue(result["document"]["modified"])
            self.assertFalse(result["document"]["active"])
            self.assertFalse(result["document"]["current"])
            no_op = self.call(SET, self.params(value))
            self.assertFalse(no_op["changed"])
            self.assertEqual(no_op["mutation"], dict(attempted=False, may_have_changed=False))
            forged = {**result, "after_set": {**result["after_set"], "auto_center_marks.assembly_holes": True}}
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(SET, forged)
        self.assertEqual(self.fx.extension.SetUserPreferenceToggle.call_args_list,
                         [mock.call(402, 0, True), mock.call(402, 0, False)])
        self.fx.document.SetSaveFlag.assert_called_once()
        self.fx.app.ActivateDoc3.assert_not_called()

    def test_stale_full_snapshot_each_value_and_explicit_context_before_mutation(self):
        before = self.options()
        for field in before:
            with self.subTest(field=field):
                result = self.call(SET, self.params(expected={**before, field: not before[field]}))
                self.assertFalse(result["ok"])
                self.assertIn("complete expected_options", result["error"]["message"])
                self.assertFalse(result["mutation"]["attempted"])
        with self.assertRaises(DocumentUpdateConflict):
            self.call(SET, self.params(), expected_update_stamp=6)
        with self.assertRaises(DocumentLeaseConflict):
            self.call(SET, self.params(), lease_id="l-obsolete")
        for args in ({"document_id": "active"}, {"document_id": None},
                     {"expected_update_stamp": None}, {"lease_id": None}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.call(SET, self.params(), **args)
        self.fx.assert_untouched()

    def test_narrow_layout_runtime_and_read_only_reject_without_setter(self):
        fx = self.fx
        for target, name, value in (
            (fx.document, "IsOpenedReadOnly", lambda: True),
            (fx.document, "IsOpenedViewOnly", lambda: True),
            (fx.document, "IsDetailingMode", lambda: True),
            (fx.document, "IsDetailingMode", lambda: 0),
            (fx.app, "ActiveDoc", fx.document),
            (fx.document, "GetEditSheet", lambda: False),
            (fx.document, "GetViews", lambda: ((fx.view, fx.view),)),
            (fx.sheet, "GetProperties2", lambda: (True, 13.0, 1.0, 1.0, 1, .297, .210, 1)),
            (fx.sheet, "GetProperties2", lambda: (6.0, 13.0, 1.0, 1.0, "1", .297, .210, 1)),
            (fx.sheet, "GetProperties2", lambda: (6.0, 13.0, 1.0, 1.0, 0, .297, .210, 1)),
            (fx.sheet, "GetProperties2", lambda: (6.0, 13.0, 1.0, 1.0, 1, .300, .220, 1)),
            (fx.extension, "GetUserPreferenceInteger", lambda *args: 1),
            (fx.app, "RevisionNumber", lambda: "33.5.1"),
            (adapter.detailing, "_native_windows", lambda: False),
        ):
            with self.subTest(name=name), mock.patch.object(target, name, value):
                result = self.call(SET, self.params())
                self.assertFalse(result["ok"])
                self.assertFalse(result["write_enabled"])
                self.assertFalse(result["mutation"]["attempted"])
        with mock.patch.object(fx.document, "IsOpenedReadOnly", return_value=True):
            observed = self.call(READ)
            self.assertTrue(observed["ok"])
            self.assertFalse(observed["write_enabled"])
        for field in PART_SLOT_GUARDS:
            code = fx.constants[PART_SLOT_SNAPSHOT_FIELDS[field]]
            with self.subTest(field=field), mock.patch.dict(fx.native, {code: not fx.native[code]}):
                self.assertFalse(self.call(READ)["write_enabled"])
                self.assertFalse(self.call(SET, self.params())["mutation"]["attempted"])
        fx.assert_untouched()

    def test_cli_catalog_and_failure_boundary(self):
        options = self.options()
        parsed = build_parser().parse_args([
            "document", "detailing-part-slot-option-set", PART_SLOT_FIELD, "true", "--document",
            self.fx.entry.document_id, "--if-update-stamp", "7", "--lease", self.fx.lease["lease_id"],
            "--if-options", json.dumps(options), "--json",
        ])
        action, params, as_json, document_id, stamp, lease = _typed_operation(parsed)
        self.assertEqual(action, SET)
        self.assertTrue(as_json)
        self.assertEqual(params, self.params())
        self.assertEqual(OPERATION_CATALOG[SET].parameters["properties"]["field"]["enum"], [PART_SLOT_FIELD])
        for field in PART_SLOT_GUARDS:
            with self.assertRaises(ValueError):
                validate_operation_request(action, {**params, "field": field}, document_id=document_id,
                                           expected_update_stamp=stamp, lease_id=lease)

    def test_public_gate_requires_native_readonly_not_echo_and_empty_normal_mode(self):
        mode = dict(requested="resolved", actual="unknown", matches_request=None, actual_read_only=True,
                    view_only=False, detailing_mode=False, lightweight_count=0, resolved_count=0, unloaded_count=0)
        path = r"C:\Native\part-slot.SLDDRW"
        opened = dict(api_errors=0, api_warnings=0, read_only=True, open_mode=mode,
                      document=dict(type=3, modified=False, path=path))
        self.assertEqual(PUBLIC_GATE.check_open(opened, path, readonly=True), opened["document"])
        for fields in ({"actual_read_only": False}, {"actual_read_only": None}, {"detailing_mode": True},
                       {"view_only": True}, {"unloaded_count": 1}, {"resolved_count": True}):
            with self.subTest(fields=fields), self.assertRaises(RuntimeError):
                PUBLIC_GATE.check_open({**opened, "open_mode": {**mode, **fields}}, path, readonly=True)

    def test_actual_worker_preserves_first_native_error_after_late_restore_fault(self):
        fx = self.fx
        app = RestoreFaultApp(fx.app)
        def fail(pref, option, value):
            fx.native[pref] = value
            raise RuntimeError("first part-slot COM failure")
        fx.extension.SetUserPreferenceToggle.side_effect = fail
        request = dict(request_id="slot-worker-fault", operation=SET, parameters=self.params(),
                       document_id=fx.entry.document_id, expected_update_stamp=7, lease_id=fx.lease["lease_id"],
                       session_id="writer", timeout_ms=600000)
        responses, lifecycle, com, client = mock.Mock(), mock.Mock(), mock.Mock(), mock.Mock()
        with mock.patch.dict("sys.modules", {"pythoncom": com, "win32com": mock.Mock(client=client), "win32com.client": client}), \
                mock.patch.object(server, "acquire_resident_app", return_value=(app, True)), \
                mock.patch.object(server, "wait_windows_host_ready", return_value=0), \
                mock.patch.object(server, "DocumentRegistry", return_value=fx.registry), \
                mock.patch.object(server, "_describe_app", return_value={}), \
                mock.patch.object(server, "_wait_for_worker_request", side_effect=[request, None]) as receive:
            server._worker_main(mock.Mock(), responses, lifecycle, False, 120, False)
        response = responses.put.call_args.args[0]
        self.assertFalse(response["success"])
        self.assertEqual(response["result"]["error"]["message"], "first part-slot COM failure")
        self.assertIn("worker_error", response["result"]["error"])
        self.assertEqual(response["result"]["mutation"], dict(attempted=True, may_have_changed=True))
        validate_operation_result(SET, response["result"])
        fx.extension.SetUserPreferenceToggle.assert_called_once()
        receive.assert_called_once()
        com.CoUninitialize.assert_called_once()


if __name__ == "__main__":
    unittest.main()
