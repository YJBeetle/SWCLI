"""Late descriptor faults must not erase a native write or its first error."""
import sys
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import test_document_properties as properties
import test_document_units as units
from swcli.daemon import operations
from swcli.hosts import windows_documents as files
from swcli.result_schemas import validate_operation_result
from tests.save_as_fixture import Variant


class DocumentWriteFinalizationTests(TestCase):
    def setUp(self):
        self.fx = properties.DocumentPropertiesTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def execute(self, action, **params):
        fx = self.fx
        return operations.execute_operation(
            fx.app, action, params, documents=fx.documents, session_id="writer",
            document_id=fx.entry.document_id, expected_update_stamp=7,
            lease_id=fx.documents.active_lease(fx.entry)["lease_id"],
        )

    def check_failed_descriptor(self, action, result):
        validate_operation_result(action, result)
        self.assertFalse(result["ok"])
        self.assertEqual(result["session_id"], "writer")
        self.assertEqual(result["warnings"][-1]["code"], "document-descriptor-unavailable")
        self.assertIn("descriptor unavailable", result["warnings"][-1]["message"])
        if action != "document.save":
            self.assertEqual(result["mutation"], dict(attempted=True, may_have_changed=True))

    def test_set2_before_descriptor_loss_preserves_first_failure_or_completed_write(self):
        for code in (2, 0):
            fx = self.fx
            fx.manager.Set2 = Mock(return_value=code)
            fx.document.GetSaveFlag = lambda: fx.manager.Set2.called
            def title():
                if fx.manager.Set2.called:
                    raise RuntimeError("descriptor unavailable")
                return "Part"
            fx.document.GetTitle = title
            with self.subTest(code=code), patch.object(properties.adapter, "_get_value", side_effect=[
                    (2, "old", "old", True, False), (2, "new", "new", True, False)]):
                result = self.execute("document.property-set", name="Drawing No", value="new", expected_value="old")
                self.check_failed_descriptor("document.property-set", result)
                fx.manager.Set2.assert_called_once_with("Drawing No", "new")
                self.assertEqual(result["before"]["raw_value"], "old")
                if code:
                    self.assertEqual(result["error"]["message"], "native Set2 returned 2")
                else:
                    self.assertTrue(result["changed"])
                    self.assertEqual(result["property"]["raw_value"], "new")
                    self.assertEqual(result["error"]["message"], "descriptor unavailable")

    def test_precondition_failure_remains_zero_write(self):
        fx = self.fx
        fx.manager.Set2 = Mock()
        with patch.object(properties.adapter, "_get_value", return_value=(2, "changed", "changed", True, False)):
            result = self.execute("document.property-set", name="Drawing No", value="new", expected_value="old")
        validate_operation_result("document.property-set", result)
        self.assertIn("no longer matches", result["error"]["message"])
        self.assertFalse(any(result["mutation"].values()))
        self.assertNotIn("warnings", result)
        fx.manager.Set2.assert_not_called()

    def test_completed_units_and_summary_preserve_readback(self):
        for action, params, expected in (
            ("document.units-set", dict(length_unit="inch"), "inch"),
            ("document.summary-set", dict(field="author", value="new"), "new"),
        ):
            fx = units.DocumentUnitsTests()
            fx.setUp()
            self.addCleanup(fx.doCleanups)
            invoke = Mock(side_effect=["old", None, "new"])
            fx.document._oleobj_ = SimpleNamespace(GetIDsOfNames=lambda name: 40, Invoke=invoke)
            old = fx.documents.describe
            def describe(*args, **kwargs):
                if kwargs.get("stamp_only"):
                    return old(*args, **kwargs)
                raise RuntimeError("descriptor unavailable")
            with self.subTest(action=action), patch.object(fx.documents, "describe", side_effect=describe), \
                    patch.dict(sys.modules, {"pythoncom": SimpleNamespace(DISPATCH_PROPERTYGET=2, DISPATCH_PROPERTYPUT=4)}):
                result = fx.operation(action, params, lease=fx.lease["lease_id"])
                self.check_failed_descriptor(action, result)
                self.assertTrue(result["changed"])
                if action == "document.units-set":
                    fx.document.SetUnits.assert_called_once()
                    self.assertEqual(result["units"]["length_unit"], expected)
                else:
                    self.assertEqual(invoke.call_count, 3)
                    self.assertEqual(result["value"], expected)

    def save(self, callback, *, readback_fault):
        fx = self.fx
        fx.document.Save3 = Mock(side_effect=callback)
        before = dict(title="Part", path="Part.SLDPRT", type=1, modified=True, update_stamp=7)
        after = RuntimeError("readback failed") if readback_fault else dict(before, modified=False)
        client = SimpleNamespace(VARIANT=Variant)
        modules = {"win32com.client": client, "win32com": SimpleNamespace(client=client),
                   "pythoncom": SimpleNamespace(VT_BYREF=0x4000, VT_I4=3)}
        with patch.dict(sys.modules, modules), patch.object(sys, "platform", "win32"), \
                patch.object(files, "_describe_document", side_effect=[before, after]), \
                patch.object(fx.documents, "describe", side_effect=[dict(update_stamp=7), RuntimeError("descriptor unavailable")]):
            result = self.execute("document.save")
        self.check_failed_descriptor("document.save", result)
        fx.document.Save3.assert_called_once()
        self.assertEqual(result["document"], before)
        return result

    def test_save_failure_and_success_with_late_faults(self):
        for saved in (True, False):
            def save(_options, errors, warnings):
                errors.value = 0 if saved else 1
                warnings.value = 2048
                return saved
            for fault in (True, False):
                with self.subTest(saved=saved, fault=fault):
                    result = self.save(save, readback_fault=fault)
                    self.assertIs(result["api_saved"], saved)
                    self.assertTrue(result["error"]["save_attempted"])
                    self.assertTrue(result["error"]["may_have_changed"])
                    self.assertEqual(result["save_errors"], 0 if saved else 1)
                    self.assertEqual(result["save_warnings"], 2048)
                    self.assertEqual(result["save_warning_names"], ["xml-invalid"])
                    self.assertEqual("document_after" in result, not fault)
                    if not saved:
                        self.assertEqual(result["error"]["type"], "SaveFailed")
                        if fault:
                            self.assertEqual(result["warnings"][0]["code"], "save-postcheck-failed")
                    else:
                        self.assertEqual(result["error"]["message"], "readback failed" if fault else "descriptor unavailable")

    def test_save_exception_does_not_claim_no_write_or_a_known_return(self):
        result = self.save(RuntimeError("lost Save3 response"), readback_fault=False)
        self.assertEqual(result["error"]["message"], "lost Save3 response")
        self.assertTrue(result["error"]["save_attempted"])
        self.assertTrue(result["error"]["may_have_changed"])
        self.assertNotIn("api_saved", result)
        self.assertNotIn("save_errors", result)
