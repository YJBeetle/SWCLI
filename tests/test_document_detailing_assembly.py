"""Public assembly center-mark contract and native write boundaries."""

from copy import deepcopy
import json
import unittest
from unittest import mock

from swcli.cli import _typed_operation, build_parser
from swcli.daemon import server
from swcli.daemon.documents import DocumentLeaseConflict
from swcli.daemon.operations import DocumentUpdateConflict
from swcli.document_detailing_assembly import ASSEMBLY_CENTER_MARK_FIELDS, assembly_center_mark_guards
from swcli.document_detailing_part_slot import PART_SLOT_FIELD, PART_SLOT_SNAPSHOT_FIELDS
from swcli.hosts import windows_document_detailing_part_slot as adapter
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from tests import test_document_detailing_part_slot as part
from tests.test_detailing_slot_runner import load

SET, READ = adapter.ASSEMBLY_SET, adapter.READ
GATE = load("verify-detailing-assembly-public.py")


class AssemblyDetailingTests(unittest.TestCase):
    def setUp(self):
        self.fixture = part.PartSlotTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.fx = self.fixture.fx
        self.first = ASSEMBLY_CENTER_MARK_FIELDS[0]
        self.context = dict(document_id=self.fx.entry.document_id, expected_update_stamp=7,
                            lease_id=self.fx.lease["lease_id"])

    def options(self):
        return self.fixture.options()

    def params(self, field=None, value=True, expected=None):
        return dict(field=self.first if field is None else field, value=value,
                    expected_options=self.options() if expected is None else expected)

    def call(self, field=None, value=True, expected=None, **context):
        return self.fixture.call(SET, self.params(field, value, expected), **{**self.context, **context})

    def test_all_six_mutations_and_bounded_readback_preserve_existing_reads(self):
        start = self.fixture.call(READ)
        for field, enum in zip(ASSEMBLY_CENTER_MARK_FIELDS, (447, 448, 449)):
            for value in (True, False):
                with self.subTest(field=field, value=value):
                    before = self.options()
                    result = self.call(field, value)
                    self.assertTrue(result["ok"], result)
                    self.assertEqual(result["before"], before)
                    expected = {**before, field: value}
                    self.assertEqual(result["after_set"], expected)
                    self.assertEqual(result["after_dirty"], expected)
                    self.assertEqual(result["options"], expected)
                    self.assertEqual(len(assembly_center_mark_guards(field)), 7)
                    self.fx.extension.SetUserPreferenceToggle.assert_called_with(enum, 0, value)
                    observed = self.fixture.call(READ)
                    self.assertEqual(observed["options"], expected)
                    self.assertIs(observed["write_enabled"], not value)
                    self.assertFalse(self.call(field, value)["changed"])
                    for name, width in (("document.detailing-options", 2), ("document.detailing-line-options", 4)):
                        self.assertEqual(len(self.fixture.call(name)["options"]), width)
                    forged = deepcopy(result)
                    forged["options"][PART_SLOT_FIELD] = True
                    with self.assertRaises(OperationResultInvalid):
                        validate_operation_result(SET, forged)
        self.assertEqual(self.options(), start["options"])
        self.assertEqual(self.fx.extension.SetUserPreferenceToggle.call_count, 6)
        self.fx.app.ActivateDoc3.assert_not_called()

    def test_strict_cas_layout_readonly_and_context_refuse_before_setter(self):
        baseline = self.options()
        for sentinel in baseline:
            wrong = {**baseline, sentinel: not baseline[sentinel]}
            with self.subTest(stale=sentinel):
                result = self.call(expected=wrong)
                self.assertFalse(result["mutation"]["attempted"])
                self.assertIn("complete expected_options", result["error"]["message"])
        for field in ASSEMBLY_CENTER_MARK_FIELDS:
            for sentinel, value in assembly_center_mark_guards(field).items():
                enum = self.fx.constants[PART_SLOT_SNAPSHOT_FIELDS[sentinel]]
                with self.subTest(field=field, sentinel=sentinel), mock.patch.dict(self.fx.native, {enum: not value}):
                    self.assertFalse(self.call(field)["mutation"]["attempted"])
        for obj, key, value in (
            (self.fx.document, "IsOpenedReadOnly", lambda: True),
            (self.fx.document, "IsOpenedViewOnly", lambda: True),
            (self.fx.document, "IsDetailingMode", lambda: True),
            (self.fx.document, "GetViews", lambda: ((self.fx.view, self.fx.view),)),
            (self.fx.extension, "GetUserPreferenceInteger", lambda *_: 1),
            (self.fx.app, "RevisionNumber", lambda: "33.5.1"),
            (adapter.detailing, "_native_windows", lambda: False),
        ):
            with self.subTest(key=key), mock.patch.object(obj, key, value):
                self.assertFalse(self.call()["mutation"]["attempted"])
        with self.assertRaises(DocumentLeaseConflict):
            self.call(lease_id="l-retired")
        with self.assertRaises(DocumentUpdateConflict):
            self.call(expected_update_stamp=6)
        self.fx.assert_untouched()

    def test_cli_and_operation_context_keep_the_assembly_and_part_targets_separate(self):
        for field in ASSEMBLY_CENTER_MARK_FIELDS:
            options = json.dumps(self.options())
            with self.subTest(field=field):
                parsed = build_parser().parse_args([
                    "document", "detailing-assembly-option-set", field, "false", "--document",
                    self.context["document_id"], "--if-update-stamp", "7", "--lease",
                    self.context["lease_id"], "--if-options", options, "--json",
                ])
                action, params, as_json, document, stamp, lease = _typed_operation(parsed)
                self.assertEqual((action, params, as_json, document, stamp, lease),
                                 (SET, self.params(field, False), True, *self.context.values()))
                validate_operation_request(SET, params, **self.context)
                with self.assertRaises(ValueError):
                    validate_operation_request(part.SET, params, **self.context)
        spec = OPERATION_CATALOG[SET]
        self.assertEqual(spec.parameters["properties"]["field"]["enum"], list(ASSEMBLY_CENTER_MARK_FIELDS))
        for invalid in (self.params(PART_SLOT_FIELD), self.params(value=1), self.params(expected={}),
                        self.params(expected={**self.options(), "unexpected": False})):
            with self.assertRaises(ValueError):
                validate_operation_request(SET, invalid, **self.context)
        for context in ({"document_id": "active"}, {"document_id": None},
                        {"expected_update_stamp": None}, {"lease_id": None}):
            with self.assertRaises(ValueError):
                validate_operation_request(SET, self.params(), **{**self.context, **context})

    def test_native_first_error_survives_the_actual_worker_late_restore_failure(self):
        fx = self.fx

        def fail(enum, option, value):
            fx.native[enum] = value
            raise RuntimeError("assembly setter first failure")

        fx.extension.SetUserPreferenceToggle.side_effect = fail
        request = dict(request_id="assembly-detailing-fault", operation=SET, parameters=self.params(),
                       **self.context, session_id="writer", timeout_ms=600000)
        responses, lifecycle, com, client = mock.Mock(), mock.Mock(), mock.Mock(), mock.Mock()
        with mock.patch.dict("sys.modules", {"pythoncom": com, "win32com": mock.Mock(client=client), "win32com.client": client}), \
                mock.patch.object(server, "acquire_resident_app", return_value=(part.RestoreFaultApp(fx.app), True)), \
                mock.patch.object(server, "wait_windows_host_ready", return_value=0), \
                mock.patch.object(server, "DocumentRegistry", return_value=fx.registry), \
                mock.patch.object(server, "_describe_app", return_value={}), \
                mock.patch.object(server, "_wait_for_worker_request", side_effect=[request, None]) as receive:
            server._worker_main(mock.Mock(), responses, lifecycle, False, 120, False)
        response = responses.put.call_args.args[0]
        self.assertFalse(response["success"])
        result = response["result"]
        self.assertEqual(result["error"]["message"], "assembly setter first failure")
        self.assertIn("worker_error", result["error"])
        self.assertEqual(result["mutation"], dict(attempted=True, may_have_changed=True))
        validate_operation_result(SET, result)
        fx.extension.SetUserPreferenceToggle.assert_called_once_with(447, 0, True)
        receive.assert_called_once()

    def test_public_gate_rejects_a_forged_reopened_guard_value(self):
        before = self.fixture.call(READ)
        setter = self.call()
        same = self.call()
        after = self.fixture.call(READ)
        with mock.patch.object(self.fx.document, "IsOpenedReadOnly", return_value=True):
            readonly = self.call(value=False)
        guards = before["options"]
        conflict = self.call(value=False, expected={**guards, self.first: True, PART_SLOT_FIELD: True})
        row = dict(before=before, write=setter, after_write=after, readonly_read=after,
                   readonly_refusal=readonly, same=same, snapshot_refusal=conflict)
        GATE.verify_case_options(row, self.first, True)
        row["readonly_read"] = {**after, "options": {**after["options"], PART_SLOT_FIELD: True}}
        with self.assertRaisesRegex(RuntimeError, "exact eight-value transition"):
            GATE.verify_case_options(row, self.first, True)


if __name__ == "__main__":
    unittest.main()
