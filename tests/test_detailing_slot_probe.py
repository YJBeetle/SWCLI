"""Offline rejection and observation tests for the private slot probe."""

import importlib.util
from pathlib import Path
import unittest
from unittest import mock

from tests import test_document_detailing as fixtures
from swcli.operation_schemas import validate_operation_request

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/ci/detailing_slot_probe.py"
SPEC = importlib.util.spec_from_file_location("detailing_slot_probe", SCRIPT)
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)


class SlotProbeTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.DetailingTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.fx.constants.clear()
        self.fx.constants.update(probe.REFERENCE_CONSTANTS)
        self.options = dict(zip(probe.SNAPSHOT_FIELDS, (True, False, True, False, False, True, False, True)))
        self.fx.native = {self.fx.constants[symbol]: self.options[field]
                          for field, symbol in probe.SNAPSHOT_FIELDS.items()}
        self.fx.extension.GetUserPreferenceToggle.side_effect = lambda pref, opt: self.fx.native[pref]
        self.fx.app.GetProcessID = lambda: 700
        self.fx.app.RevisionNumber = lambda: "33.5.0"

    def read(self, pid=700):
        return probe.observe_slots(app=self.fx.app, document=self.fx.document, owned_pid=pid)

    def test_reads_only_eight_toggles_and_returns_original_fixture_values(self):
        self.assertEqual(self.read(), {"options": self.options, "official_constants": self.fx.constants})
        self.assertEqual(self.fx.extension.GetUserPreferenceToggle.call_args_list, [
            mock.call(self.fx.constants[symbol], 0) for symbol in probe.SNAPSHOT_FIELDS.values()
        ])
        self.fx.assert_untouched()

    def test_rejects_bad_type_library_host_and_context_before_getters(self):
        for obj, attr, replacement in (
            (self.fx.app, "GetProcessID", lambda: 701),
            (self.fx.app, "RevisionNumber", lambda: "33.5.1"),
            (self.fx.app, "ActiveDoc", self.fx.document),
            (self.fx.document, "GetType", lambda: 1),
            (self.fx.document, "GetEditSheet", lambda: False),
            (self.fx.document, "IsOpenedViewOnly", lambda: True),
        ):
            with self.subTest(attr=attr), mock.patch.object(obj, attr, replacement):
                with self.assertRaises((ValueError, RuntimeError)):
                    self.read()
        with mock.patch.object(probe.detailing, "_native_windows", return_value=False):
            with self.assertRaisesRegex(ValueError, "native Windows"):
                self.read()
        with mock.patch.dict(self.fx.constants, {"swDetailingAutoInsertCenterMarksForSlots": 308}):
            with self.assertRaisesRegex(RuntimeError, "enum map differs"):
                self.read()
        with self.assertRaises(ValueError):
            self.read(pid=True)
        self.fx.extension.GetUserPreferenceToggle.assert_not_called()
        self.fx.assert_untouched()

    def test_refuses_non_boolean_values_and_document_drift(self):
        with mock.patch.dict(self.fx.native, {402: 0}):
            with self.assertRaisesRegex(RuntimeError, "unreadable"):
                self.read()

        def drift(pref, opt):
            self.fx.modified = True
            return self.fx.native[pref]

        self.fx.extension.GetUserPreferenceToggle.side_effect = drift
        with self.assertRaisesRegex(RuntimeError, "document state"):
            self.read()
        self.fx.assert_untouched()

    def test_transition_only_changes_part_slot_and_public_setters_still_refuse_it(self):
        field = probe.PART_SLOTS
        plan = probe.expected_slot_snapshot(self.options, field=field, value=True)
        self.assertEqual(plan, {**self.options, field: True})
        self.assertFalse(self.options[field])
        with self.assertRaises(ValueError):
            probe.expected_slot_snapshot(self.options, field="auto_center_marks.assembly_slots", value=True)
        with self.assertRaises(ValueError):
            probe.expected_slot_snapshot(self.options, field=field, value=0)
        with self.assertRaises(ValueError):
            probe.expected_slot_snapshot({field: False}, field=field, value=True)
        for operation, values in (
            ("document.detailing-option-set", {key: self.options[key] for key in self.fx.fields}),
            ("document.detailing-line-option-set",
             {key: self.options[key] for key in probe.DETAILING_LINE_SNAPSHOT_FIELDS}),
        ):
            with self.subTest(operation=operation), self.assertRaises(ValueError):
                validate_operation_request(operation, {"field": field, "value": True, "expected_options": values},
                                           document_id=self.fx.entry.document_id, expected_update_stamp=7,
                                           lease_id=self.fx.lease["lease_id"])
        self.fx.assert_untouched()


if __name__ == "__main__":
    unittest.main()
