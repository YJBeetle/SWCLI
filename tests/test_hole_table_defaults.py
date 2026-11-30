"""Hole-table contracts and calibration checks with independent fake drawings."""

from copy import deepcopy
from functools import partial
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from swcli.cli import _typed_operation, build_parser
from swcli.daemon import operations, server
from swcli.document_tables import HOLE_TABLE_FIELDS, HOLE_TABLE_SNAPSHOT_FIELDS, TABLE_FIELDS
from swcli.hosts import windows_document_tables as adapter
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from tests import test_document_tables as tables

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("hole_table_gate_test", ROOT / "scripts/ci/verify-hole-table-defaults-calibration.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class HoleTableDefaultsTests(unittest.TestCase):
    def drawing(self):
        drawing = tables.DocumentTableTests()
        drawing.setUp()
        self.addCleanup(drawing.doCleanups)
        drawing.drawing()
        for index, field in enumerate({**HOLE_TABLE_FIELDS, **gate.REVISION_FIELDS}.values(), 205):
            drawing.constants[field["symbol"]] = index
            drawing.native[index] = 0
        return drawing

    def execute(self, drawing, operation, parameters=None):
        result = operations.execute_operation(drawing.app, operation, parameters or {}, documents=drawing.documents,
            session_id="writer", document_id=drawing.entry.document_id, expected_update_stamp=drawing.stamp,
            lease_id=drawing.lease if operation == gate.WRITE else None)
        validate_operation_result(operation, result)
        return result

    def test_cli_schema_and_legacy_snapshot_are_independent(self):
        drawing = self.drawing()
        legacy = self.execute(drawing, "document.table-options")["options"]
        full = self.execute(drawing, gate.READ)["options"]
        self.assertEqual(legacy, {key: full[key] for key in TABLE_FIELDS})
        self.assertEqual(set(full), set(HOLE_TABLE_SNAPSHOT_FIELDS))
        self.assertEqual(full["hole.box_border"], {"value": "thin", "native_value": 0})
        args = build_parser().parse_args(["document", "hole-table-option-set", "hole.box_border", "normal",
            "--document", drawing.entry.document_id, "--if-update-stamp", "7", "--lease", drawing.lease,
            "--if-options-json", json.dumps(full), "--json"])
        operation, parameters, as_json, document_id, stamp, lease = _typed_operation(args)
        self.assertTrue(as_json)
        self.assertEqual(operation, gate.WRITE)
        self.assertFalse(OPERATION_CATALOG[operation].temporary_activation)
        context = dict(document_id=document_id, expected_update_stamp=stamp, lease_id=lease)
        self.assertEqual(validate_operation_request(operation, parameters, **context), parameters)
        for invalid in (dict(parameters, expected_options=legacy), dict(parameters, field="general.box_border"),
                        dict(parameters, calibration=True)):
            with self.assertRaises(ValueError):
                validate_operation_request(operation, invalid, **context)
        for invalid in (dict(context, document_id="active"), dict(context, expected_update_stamp=True),
                        dict(context, lease_id="l-malformed")):
            with self.assertRaises(ValueError):
                validate_operation_request(operation, parameters, **invalid)
        for key in context:
            with self.assertRaises(ValueError):
                validate_operation_request(operation, parameters, **{k: v for k, v in context.items() if k != key})

    def test_model_types_and_unproved_public_write_fail_before_a_preference_getter(self):
        drawing = self.drawing()
        full = self.execute(drawing, gate.READ)["options"]
        parameters = dict(field="hole.box_border", value="thick", expected_options=full)
        drawing.extension.GetUserPreferenceInteger.reset_mock()
        drawing.extension.GetUserPreferenceToggle.reset_mock()
        with mock.patch.object(adapter, "_native_windows_runtime", return_value=True):
            denied = self.execute(drawing, gate.WRITE, parameters)
            self.assertEqual(denied["error"]["type"], "DocumentTableCalibrationRequired")
            self.assertEqual(denied["mutation"], gate.IDLE)
            for kind in (1, 2):
                drawing.kind = kind
                drawing.register()
                self.assertEqual(self.execute(drawing, gate.READ)["error"]["type"], "ValueError")
                denied = self.execute(drawing, gate.WRITE, parameters)
                self.assertEqual(denied["error"]["type"], "ValueError")
                self.assertEqual(denied["mutation"], gate.IDLE)
        drawing.extension.GetUserPreferenceInteger.assert_not_called()
        drawing.extension.GetUserPreferenceToggle.assert_not_called()
        drawing.no_setters()

    def test_public_profile_admits_only_two_changed_pairs_and_target_noops(self):
        drawing = self.drawing()
        with mock.patch.object(adapter, "_native_windows_runtime", return_value=True):
            for field in HOLE_TABLE_FIELDS:
                before = self.execute(drawing, gate.READ)["options"]
                initial_noop = self.execute(drawing, gate.WRITE, dict(field=field, value="thin", expected_options=before))
                self.assertEqual(initial_noop["error"]["type"], "DocumentTableCalibrationRequired")
                changed = self.execute(drawing, gate.WRITE, dict(field=field, value="normal", expected_options=before))
                self.assertTrue(changed["ok"], changed)
                self.assertTrue(changed["changed"])
                current = changed["options"]
                noop = self.execute(drawing, gate.WRITE, dict(field=field, value="normal", expected_options=current))
                self.assertTrue(noop["ok"])
                self.assertFalse(noop["changed"])
                for refused in ("thin", "thick"):
                    result = self.execute(drawing, gate.WRITE, dict(field=field, value=refused, expected_options=current))
                    self.assertEqual(result["error"]["type"], "DocumentTableCalibrationRequired")
                    self.assertEqual(result["mutation"], gate.IDLE)
        self.assertEqual(drawing.extension.SetUserPreferenceInteger.call_args_list,
                         [mock.call(205, 0, 1), mock.call(206, 0, 1)])

    def test_declared_wine_refuses_before_starting_or_queueing_a_worker(self):
        for platform in ("macos-wine", "linux-wine"):
            with self.subTest(platform=platform), mock.patch.object(server.WorkerManager, "_start_worker") as start:
                manager = server.WorkerManager(host_platform=platform)
                start.reset_mock()
                with mock.patch.object(manager, "_refresh_worker_state_locked"):
                    response = manager.call(dict(request_id="wine-hole-table", operation=gate.WRITE, timeout_ms=600000,
                        parameters={}, document_id="d-abcdef", expected_update_stamp=7, lease_id="l-abcdefghijkl"))
                self.assertFalse(response["success"])
                self.assertEqual(response["result"]["mutation"], gate.IDLE)
                self.assertEqual(response["error"]["code"], "DocumentTableCalibrationRequired")
                validate_operation_result(gate.WRITE, response["result"])
                start.assert_not_called()
                self.assertIsNone(manager._request_queue)

    def test_candidate_rejects_cross_family_cas_and_surfaces_collateral_mutation(self):
        drawing = self.drawing()
        before = self.execute(drawing, gate.READ)["options"]
        kwargs = dict(app=drawing.app, document=drawing.document, field="hole.grid_border", value="normal",
                      expected_options=before, calibration=True, hole=True)
        with mock.patch.object(adapter, "_native_windows_runtime", return_value=True):
            drawing.native[203] = 0
            conflict = adapter._edit_table_option(**kwargs)
            self.assertEqual(conflict["error"]["type"], "DocumentTableConflict")
            drawing.no_setters()
            drawing.native[203] = 1

            def collateral(preference, option, value):
                drawing.native[203] = 0
                return drawing.apply(preference, option, value)

            drawing.extension.SetUserPreferenceInteger.side_effect = collateral
            changed = adapter._edit_table_option(**kwargs)
        self.assertEqual(changed["mutation"], gate.ENTERED)
        self.assertIn("unrequested field", changed["error"]["message"])
        drawing.extension.SetUserPreferenceInteger.assert_called_once_with(206, 0, 1)
        drawing.document.SetSaveFlag.assert_not_called()
        result = self.execute(drawing, gate.READ)
        result = deepcopy(result)
        result["document"]["type"] = 2
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(gate.READ, result)
        late = server._preserve_table_or_detail_receipt({}, gate.WRITE, changed, RuntimeError("late failure"))
        self.assertEqual(late["result"]["mutation"], gate.ENTERED)
        self.assertEqual(late["result"]["error"]["message"], changed["error"]["message"])

    def run_case(self, output, *, fail=False):
        target, peer, reopened = self.drawing(), self.drawing(), self.drawing()
        app = target.app
        docs = []
        app.GetDocuments = lambda: tuple(docs)
        app.GetDocumentCount = lambda: len(docs)
        app.GetProcessID = lambda: 123
        names = {"hole-source": target, "hole-peer": peer, "hole-edited": reopened}
        for name, fixture in names.items():
            fixture.title = name
            fixture.path = str(output / (name + ".SLDDRW"))

        def prepare(app, folder, constants, plane, reverse, call, record, report, live, *, filename_stem, **_):
            path = Path(names[filename_stem].path)
            contents = filename_stem.encode() * 80
            path.write_bytes(contents)
            record.update(path=str(path), file_sha256=hashlib.sha256(contents).hexdigest())

        def opened(path, *, read_only, **_):
            drawing = names[Path(path).stem]
            drawing.document.IsOpenedReadOnly = lambda: read_only
            docs.append(drawing.document)
            app.ActiveDoc = drawing.document
            return dict(ok=True, api_errors=0, api_warnings=0, read_only=read_only), drawing.document

        def close(title):
            document = next(doc for doc in docs if doc.GetTitle() == title)
            docs.remove(document)
            app.ActiveDoc = docs[-1] if docs else None

        app.CloseDoc = close

        def save(path, **_):
            Path(path).write_bytes(b"saved" * 120)
            reopened.native.update(target.native)
            target.modified = False
            return dict(ok=True, api_saved=True, save_errors=0, save_warnings=0)

        if fail:
            target.extension.SetUserPreferenceInteger.side_effect = RuntimeError("first real hole setter failure")
        case, steps = {}, []

        def call(name, function):
            steps.append(name)
            return function()

        run = partial(gate.calibrate_case, app, output, {}, "front", False, call, case, dict(host={"process_id": 123}),
                      {"document": None}, profile_kind="drawing", drawing_template=output / "baseline.drwdot",
                      swconst=output / "swconst.tlb")
        handler = operations.set_document_hole_table_option_windows
        with mock.patch.object(gate.fixtures, "prepare_case", side_effect=prepare), \
             mock.patch.object(gate.adapter, "_read_constants", return_value=target.constants), \
             mock.patch.object(gate.adapter, "_native_windows_runtime", return_value=True), \
             mock.patch.object(gate, "open_windows_document_with_handle", side_effect=opened), \
             mock.patch.object(gate, "save_as_native_windows", side_effect=save), \
             mock.patch.object(gate, "_diagnose_features", return_value=dict(healthy=True, truncated=False)):
            if fail:
                with self.assertRaisesRegex(RuntimeError, "first real hole setter failure"):
                    run()
            else:
                run()
                self.assertFalse(docs)
        self.assertIs(operations.set_document_hole_table_option_windows, handler)
        return target, peer, case, steps

    def test_gate_two_drawings_preserve_peer_and_reopen_new_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            target, peer, case, steps = self.run_case(Path(directory))
        self.assertTrue(case["success"])
        self.assertEqual(len(case["writes"]), 2)
        self.assertEqual(len(case["peer_observations"]), 4)
        self.assertEqual(case["persisted"]["options"], case["final_options"])
        self.assertNotEqual(case["persisted"]["document"]["document_id"], case["initial"]["document"]["document_id"])
        self.assertEqual(set(case["precondition_refusals"]), {"lease", "stamp"})
        self.assertEqual(target.extension.SetUserPreferenceInteger.call_args_list,
                         [mock.call(205, 0, 1), mock.call(206, 0, 1)])
        target.document.SetSaveFlag.assert_called_once()
        peer.no_setters()

    def test_gate_preserves_first_entered_setter_failure_and_stops(self):
        with tempfile.TemporaryDirectory() as directory:
            target, peer, case, steps = self.run_case(Path(directory), fail=True)
        self.assertFalse(case["success"])
        self.assertEqual(case["writes"][0]["mutation"], gate.ENTERED)
        self.assertEqual(case["writes"][0]["error"]["message"], "first real hole setter failure")
        target.extension.SetUserPreferenceInteger.assert_called_once_with(205, 0, 1)
        target.document.SetSaveFlag.assert_not_called()
        self.assertNotIn("internal-hole-write:hole.grid_border", steps)
        self.assertNotIn("save-hole-defaults-to-new-file", steps)
        peer.no_setters()
