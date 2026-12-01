"""Portable public Diameter profile, applicability and mutation receipts."""
from copy import deepcopy
import json
import unittest
from unittest import mock

import test_dimension_format as format_tests
from swcli.cli import _typed_operation, build_parser
from swcli.daemon import server
from swcli.daemon.documents import DocumentLeaseConflict
from swcli.daemon.operations import DocumentUpdateConflict, execute_operation
from swcli.document_diameter_precision import BINDINGS, READ_PROFILE, SET_PRECISION
from swcli.hosts import windows_diameter_precision as adapter
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client


class DiameterPrecisionWriteTests(unittest.TestCase):
    def setUp(self):
        self.fixture = format_tests.DimensionFormatTests()
        self.fixture.setUp()
        self.app, self.document, self.extension = self.fixture.app, self.fixture.document, self.fixture.extension
        self.app.RevisionNumber = "33.5.0"
        self.document.Save3 = mock.Mock()
        self.native = {binding: 3 if name == "diameter" else 2 for name, binding in BINDINGS.items()}
        old_read = self.extension.GetUserPreferenceInteger.side_effect
        self.extension.GetUserPreferenceInteger.side_effect = (
            lambda option, scope: self.native[option, scope] if (option, scope) in self.native else old_read(option, scope)
        )
        self.extension.SetUserPreferenceInteger.side_effect = self.set_value
        self.context = dict(documents=self.fixture.documents, session_id="writer",
                            document_id=self.fixture.entry.document_id, expected_update_stamp=7)
        self.lease_id = self.fixture.lease["lease_id"]
        self.profile = self.observe()

    def set_value(self, option, scope, value):
        self.native[option, scope] = value
        return True

    def observe(self):
        with mock.patch.object(adapter, "_native_windows", return_value=True):
            result = execute_operation(self.app, READ_PROFILE, {}, **self.context)
        validate_operation_result(READ_PROFILE, result)
        self.assertTrue(result["ok"], result)
        return result["profile"]

    def write(self, value=7, expected_profile=None, **context):
        with mock.patch.object(adapter, "_native_windows", return_value=True):
            return execute_operation(self.app, SET_PRECISION,
                {"value": value, "expected_profile": self.profile if expected_profile is None else expected_profile},
                **{**self.context, "lease_id": self.lease_id, **context})

    def no_set(self, result, error=None):
        validate_operation_result(SET_PRECISION, result)
        self.assertEqual(result["mutation"], {"attempted": False, "may_have_changed": False})
        if error:
            self.assertFalse(result["ok"], result)
            self.assertEqual(result["error"]["type"], error)
        else:
            self.assertTrue(result["ok"], result)
            self.assertFalse(result["changed"])
        self.fixture.fixture.assert_no_setters()
        self.document.Save3.assert_not_called()

    def test_only_calibrated_change_and_matching_readback(self):
        result = self.write()
        self.assertTrue(result["ok"], result)
        validate_operation_result(SET_PRECISION, result)
        expected = deepcopy(self.profile)
        expected["values"]["diameter"] = 7
        self.assertEqual(result["profile"], expected)
        self.assertEqual(result["before"], self.profile)
        self.extension.SetUserPreferenceInteger.assert_called_once_with(24, 204, 7)
        self.document.SetSaveFlag.assert_called_once()
        self.document.Save3.assert_not_called()
        self.app.ActivateDoc3.assert_not_called()

    def test_same_values_and_unsupported_transitions(self):
        for before in (0, 3, 7, 8):
            self.native[24, 204] = before
            self.no_set(self.write(before, self.observe()))
        for before, after in ((0,7), (8,7), (1,7), (7,3), (1,1), (3,8)):
            with self.subTest(before=before, after=after):
                self.native[24, 204] = before
                self.no_set(self.write(after, self.observe()), "DiameterPrecisionNotCalibrated")

    def test_context_and_full_cas_fail_closed(self):
        with self.assertRaises(DocumentUpdateConflict):
            self.write(expected_update_stamp=6)
        with self.assertRaises(DocumentLeaseConflict):
            self.write(session_id="foreign")
        with self.assertRaisesRegex(ValueError, "exact document ID"):
            self.write(document_id="active")
        with self.assertRaisesRegex(ValueError, "exact writer lease"):
            self.write(lease_id=None)
        for values in (True, 7.0, -1, 9):
            with self.assertRaises(ValueError):
                self.write(values)
        wrong = deepcopy(self.profile)
        wrong["values"]["radius"] += 1
        self.no_set(self.write(expected_profile=wrong), "DiameterPrecisionConflict")
        self.document.IsOpenedReadOnly = lambda: True
        result = self.write()
        self.no_set(result, "ValueError")
        self.assertEqual(result["error"]["message"], "the selected document is not writable")

    def test_raw_daemon_refuses_float_before_document_work(self):
        request = {"api_version": "swcli/v1", "request_id": "float-no-write", "operation": SET_PRECISION,
                   "parameters": {"value": 7.0, "expected_profile": self.profile}, "session_id": "writer",
                   "document_id": self.context["document_id"], "expected_update_stamp": 7, "lease_id": self.lease_id}
        decoded = json.loads(json.dumps(request))
        self.extension.GetUserPreferenceInteger.reset_mock()
        with self.assertRaisesRegex(ValueError, "Diameter precision value must be an integer"):
            server.validate_request(decoded)
        self.extension.GetUserPreferenceInteger.assert_not_called()
        self.fixture.fixture.assert_no_setters()

    def test_partial_and_first_failure_survive_late_observation(self):
        for fail in ("negative", "exception", "protected-drift"):
            with self.subTest(fail=fail):
                self.setUp()
                def setter(pref, option, value):
                    self.set_value(pref, option, value)
                    if fail == "exception":
                        raise RuntimeError("original setter exception")
                    if fail == "protected-drift":
                        self.native[24, 208] += 1
                    return fail != "negative"
                self.extension.SetUserPreferenceInteger.side_effect = setter
                with mock.patch("swcli.daemon.operations._with_document", side_effect=RuntimeError("descriptor")):
                    result = self.write()
                validate_operation_result(SET_PRECISION, result)
                self.assertFalse(result["ok"], result)
                self.assertEqual(result["mutation"], {"attempted":True,"may_have_changed":True})
                self.assertIn("descriptor",result["warnings"][0]["message"])
                self.assertNotEqual(result["error"]["message"],"descriptor")
                worker = server._preserve_option_receipt({}, SET_PRECISION, result, RuntimeError("restore"))["result"]
                self.assertEqual(worker["mutation"], result["mutation"])
                self.assertEqual(worker["error"]["message"], result["error"]["message"])
                self.extension.SetUserPreferenceInteger.assert_called_once_with(24, 204, 7)
                self.document.SetSaveFlag.assert_not_called()
                self.document.Save3.assert_not_called()

    def test_cli_sdk_and_validation_use_the_full_profile(self):
        args = build_parser().parse_args(["document", "diameter-precision-set", "7", "--document",
            self.context["document_id"], "--if-update-stamp", "7", "--lease", self.lease_id, "--if-profile",
            json.dumps(self.profile), "--json"])
        op, params, _, doc, stamp, lease = _typed_operation(args)
        self.assertEqual((op, doc, stamp, lease), (SET_PRECISION, self.context["document_id"], 7, self.lease_id))
        context = dict(document_id=doc, expected_update_stamp=stamp, lease_id=lease)
        self.assertEqual(validate_operation_request(op, params, **context), params)
        self.assertEqual(params, {"value":7,"expected_profile":self.profile})
        result = self.write()
        invalid = deepcopy(result)
        invalid["profile"]["values"]["linear"] += 1
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(SET_PRECISION, invalid)
        response = {"api_version":"swcli/v1","success":True,"request_id":"write-test","duration_ms":1.0,"result":result}
        with mock.patch("swcli.sdk.client.call_daemon", return_value=response) as wire:
            reply = Client().document.diameter_precision_set(**params, **context, request_id="write-test")
        self.assertEqual(reply.require_result(), result)
        self.assertEqual(wire.call_args.args, (SET_PRECISION, params))
        self.assertEqual(wire.call_args.kwargs["lease_id"], self.lease_id)
