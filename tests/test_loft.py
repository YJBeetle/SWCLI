"""Portable controls for the bounded public loft."""

import json
import math
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from swcli.cli import _typed_operation, build_parser
from swcli.daemon import operations, server
from swcli.daemon.documents import DocumentLeaseNotFound, SketchNotFound
from swcli.hosts import windows_lofts as native
from swcli.loft_geometry import verify_loft_box, verify_loft_metrics
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client

PARAMETERS = {"sketch_id": "s-circle", "end_sketch_id": "s-offset"}
CONTEXT = {"document_id": "d-target", "expected_update_stamp": 12, "lease_id": "l-abcdefghjkmn"}


class LoftTests(unittest.TestCase):
    def test_public_cli_and_sdk_forward_ordered_sections_and_write_context(self):
        argv = ["feature", "loft", *PARAMETERS.values(), "--document", "d-target",
                "--if-update-stamp", "12", "--lease", CONTEXT["lease_id"], "--json"]
        self.assertEqual(_typed_operation(build_parser().parse_args(argv)),
                         ("feature.loft", PARAMETERS, True, "d-target", 12, CONTEXT["lease_id"]))
        self.assertTrue(OPERATION_CATALOG["feature.loft"].lease_guarded)
        validate_operation_request("feature.loft", PARAMETERS, **CONTEXT)
        for key in CONTEXT:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                validate_operation_request("feature.loft", PARAMETERS,
                                           **{k: v for k, v in CONTEXT.items() if k != key})
        client = Client()
        with patch.object(client, "_execute") as execute:
            client.feature.loft(**PARAMETERS, **CONTEXT)
        execute.assert_called_once_with("feature.loft", PARAMETERS, request_id=None, **CONTEXT)

    def test_measurement_bounds_cover_native_result_and_reject_geometry_drift(self):
        metrics = dict(solid_body_count=1, volume_mm3=2356.108904342432, surface_area_mm2=1099.5182628663545,
                       centroid_mm={"x": 3.929464864e-06, "y": 15.0, "z": -2.591934200e-05})
        verify_loft_metrics(metrics)
        verify_loft_box([-5.096174, -0.096174, -5.096174], [5.096174, 30.096174, 5.096174])
        with self.assertRaisesRegex(ValueError, "volume"):
            verify_loft_metrics(dict(metrics, volume_mm3=750 * math.pi - 1))
        with self.assertRaisesRegex(ValueError, "approximate"):
            verify_loft_box([-5, 0, -5], [5, 30.3, 5])

    def host(self):
        first, end = Mock(), Mock()
        selected = []
        for section in (first, end):
            section.Select2.side_effect = lambda append, mark, item=section: selected.append((mark, item)) or True
        selection = SimpleNamespace(
            GetSelectedObjectCount2=lambda mark: sum(mark in (-1, m) for m, obj in selected),
            GetSelectedObject6=lambda index, mark: selected[index-1][1],
            GetSelectedObjectMark=lambda index: selected[index-1][0],
            GetSelectedObjectType3=lambda index, mark: 22,
        )
        feature = SimpleNamespace(Name="Loft1", GetTypeName2="Blend", _oleobj_=object())
        manager = SimpleNamespace(InsertProtrusionBlend2=Mock(return_value=feature))
        document = SimpleNamespace(
            GetType=1, GetConfigurationCount=1, IsOpenedReadOnly=False, IsOpenedViewOnly=False,
            GetBodies2=Mock(return_value=None), SelectionManager=selection, FeatureManager=manager,
            ClearSelection2=Mock(side_effect=lambda *_: selected.clear()),
        )

        def replace(name, value):
            patcher = patch.object(native, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

        replace("_native_windows", lambda: True)
        replace("_state", lambda app, doc: (
            dict(update_stamp=12, editing=False, configuration="Default"), None, document))
        replace("_same", lambda app, a, b: a is b)
        replace("_is_source", lambda app, a, b: a is b)
        replace("_running_command", lambda app: dict(ui_active=False))
        replace("_unabsorbed_profile", lambda app, doc, section: section)
        replace("inspect_sketch_windows", Mock())
        replace("verify_section", Mock())
        return SimpleNamespace(app=SimpleNamespace(RevisionNumber="33.5.0", IsSame=lambda a, b: int(a is b)), document=document,
                               sections=(first, end), manager=manager, feature=feature, selected=selected)

    def test_second_stamp_check_prevents_mutation_after_activation(self):
        host = self.host()
        result, feature = native.create_loft_windows_with_handle(
            app=host.app, document=host.document, sections=host.sections, expected_update_stamp=11)
        self.assertIsNone(feature)
        self.assertEqual(result["error"]["type"], "DocumentUpdateConflict")
        self.assertFalse(any(result["mutation"].values()))
        host.manager.InsertProtrusionBlend2.assert_not_called()

    def test_ordered_marks_and_first_native_error_retain_exact_feature(self):
        host = self.host()
        def fail(*args):
            host.selected.append((1, object()))
            raise RuntimeError("first native readback")
        with patch.object(native, "read_definition", side_effect=fail):
            result, feature = native.create_loft_windows_with_handle(
                app=host.app, document=host.document, sections=host.sections, expected_update_stamp=12, recheck_context=Mock())
        host.sections[0].Select2.assert_called_once_with(True, 1)
        host.sections[1].Select2.assert_called_once_with(True, 1)
        host.manager.InsertProtrusionBlend2.assert_called_once()
        self.assertIs(feature, host.feature)
        self.assertEqual(result["error"]["message"], "first native readback")
        self.assertTrue(all(result["mutation"].values()))
        self.assertEqual(result["cleanup_errors"][0]["stage"], "verify-restoration")
        host.document.ClearSelection2.assert_called_once_with(True)
        self.assertEqual(len(host.selected), 1)
        validate_operation_result("feature.loft", dict(result, **PARAMETERS))

    def invoke(self, host, recheck=None):
        result, _ = native.create_loft_windows_with_handle(
            app=host.app, document=host.document, sections=host.sections, expected_update_stamp=12,
            recheck_context=recheck or Mock())
        validate_operation_result("feature.loft", dict(result, **PARAMETERS))
        return result

    def test_unowned_selection_after_select_remains_untouched(self):
        for change in ("replace", "append", "remark", "reverse"):
            with self.subTest(change=change):
                host = self.host()
                def changed():
                    if change == "replace":
                        host.selected[0] = (1, object())
                    elif change == "append":
                        host.selected.append((0, object()))
                    elif change == "remark":
                        host.selected[1] = (0, host.sections[1])
                    else:
                        host.selected.reverse()
                    remaining.extend(host.selected)
                remaining = []
                result = self.invoke(host, changed)
                self.assertFalse(result["mutation"]["attempted"])
                self.assertEqual(result["error"]["stage"], "commit-guard")
                self.assertTrue(result["cleanup_errors"])
                self.assertEqual(host.selected, remaining)
                host.document.ClearSelection2.assert_not_called()
                host.manager.InsertProtrusionBlend2.assert_not_called()

    def test_failed_second_selection_clears_only_owned_prefix(self):
        host = self.host()
        host.sections[1].Select2.side_effect = RuntimeError("selection failed")
        result = self.invoke(host)
        self.assertFalse(result["mutation"]["attempted"])
        self.assertEqual(result["error"]["message"], "selection failed")
        self.assertEqual(result["cleanup_errors"], [])
        self.assertEqual(host.selected, [])
        host.document.ClearSelection2.assert_called_once_with(True)

    def test_failed_selection_and_failed_cleanup_preserve_first_error(self):
        host = self.host()
        host.sections[1].Select2.side_effect = RuntimeError("selection failed")
        host.document.ClearSelection2.side_effect = RuntimeError("cleanup failed")
        result = self.invoke(host)
        self.assertEqual(result["error"]["message"], "selection failed")
        self.assertEqual(result["cleanup_errors"][0]["error"], "cleanup failed")
        host.document.ClearSelection2.assert_called_once_with(True)

    def test_post_creation_only_exact_created_feature_can_replace_inputs(self):
        for change in ("own", "foreign", "failed-clear", "empty"):
            with self.subTest(change=change):
                host = self.host()
                def create(*args):
                    item = object() if change == "foreign" else host.feature
                    host.selected[:] = [] if change == "empty" else [(0, item)]
                    return host.feature
                host.manager.InsertProtrusionBlend2.side_effect = create
                if change == "failed-clear":
                    host.document.ClearSelection2.side_effect = RuntimeError("post cleanup failed")
                with patch.object(native, "read_definition", side_effect=RuntimeError("stop at read")) as observe:
                    result = self.invoke(host)
                self.assertTrue(result["mutation"]["creation_returned"])
                if change in ("own", "empty"):
                    observe.assert_called_once()
                    self.assertEqual(host.selected, [])
                    self.assertEqual(result["cleanup_errors"], [])
                else:
                    observe.assert_not_called()
                    self.assertEqual(result["error"]["stage"], "post-selection")
                    self.assertTrue(result["cleanup_errors"])
                    self.assertEqual(len(host.selected), 1)
                self.assertEqual(host.document.ClearSelection2.call_count, int(change in ("own", "failed-clear")))

    def test_cleanup_rechecks_before_clearing(self):
        host = self.host()
        host.sections[1].Select2.side_effect = RuntimeError("selection failed")
        original = native._check_selection
        def check(app, manager, items):
            original(app, manager, items)
            if host.sections[1].Select2.called:
                host.selected[:] = [(1, object())]
        with patch.object(native, "_check_selection", side_effect=check):
            result = self.invoke(host)
        self.assertEqual(result["error"]["message"], "selection failed")
        self.assertTrue(result["cleanup_errors"])
        host.document.ClearSelection2.assert_not_called()

    def test_changed_context_after_second_select_blocks_creation(self):
        for change in ("stamp", "configuration", "active"):
            with self.subTest(change=change):
                host = self.host()
                state = dict(update_stamp=12, editing=False, configuration="Default")
                active = [host.document]
                def select(*args):
                    host.selected.append((1, host.sections[1]))
                    if change == "active":
                        active[0] = object()
                    else:
                        state["update_stamp" if change == "stamp" else "configuration"] = 13 if change == "stamp" else "Other"
                    return True
                host.sections[1].Select2.side_effect = select
                with patch.object(native, "_state", side_effect=lambda *_: (state.copy(), None, active[0])):
                    result, _ = native.create_loft_windows_with_handle(
                        app=host.app, document=host.document, sections=host.sections,
                        expected_update_stamp=12, recheck_context=Mock())
                self.assertEqual(result["error"]["type"], "DocumentUpdateConflict")
                self.assertFalse(result["mutation"]["attempted"])
                host.manager.InsertProtrusionBlend2.assert_not_called()

    def test_daemon_rechecks_lease_and_registered_sections_after_selection(self):
        for change in ("lease", "section", "document"):
            with self.subTest(change=change):
                host = self.host()
                entry = SimpleNamespace(document=host.document, entities=None)
                registry = Mock()
                registry.resolve.return_value = entry
                sections = dict(zip(PARAMETERS.values(), host.sections))
                registry.resolve_sketch.side_effect = lambda _, key: sections[key]
                def select(*args):
                    host.selected.append((1, host.sections[1]))
                    if change == "lease":
                        registry.require_lease.side_effect = DocumentLeaseNotFound("expired")
                    elif change == "section":
                        sections["s-offset"] = object()
                    else:
                        entry.document = object()
                    return True
                host.sections[1].Select2.side_effect = select
                ctx = operations.OperationContext(app=host.app, operation="feature.loft", documents=registry,
                                                  entry=entry, session_id="writer", **CONTEXT)
                result = operations.feature_loft(ctx, PARAMETERS)
                self.assertEqual(result["error"]["stage"], "commit-guard")
                self.assertEqual(result["error"]["type"], "DocumentLeaseNotFound" if change == "lease"
                                 else "DocumentUpdateConflict")
                self.assertFalse(result["mutation"]["attempted"])
                host.manager.InsertProtrusionBlend2.assert_not_called()

    def test_daemon_resolves_end_before_activation_and_honors_lease(self):
        registry = Mock()
        registry.describe.return_value = {"update_stamp": 12}
        registry.resolve_sketch.side_effect = [object(), SketchNotFound("missing end")]
        with self.assertRaisesRegex(SketchNotFound, "missing end"):
            operations.execute_operation(object(), "feature.loft", PARAMETERS, documents=registry, **CONTEXT)
        registry.require_lease.assert_called_once()
        self.assertEqual(registry.resolve_sketch.call_args.args[-1], PARAMETERS["end_sketch_id"])
        registry.temporarily_activate.assert_not_called()

    def test_unsafe_worker_receipt_keeps_loft_mutation_and_first_error(self):
        mutation = {"attempted": True, "creation_returned": True, "may_have_changed": True}
        first = {"type": "NativeLoftFailure", "message": "first failure", "stage": "read-definition"}
        payload = dict(ok=False, action="feature.loft", mutation=mutation, cleanup_errors=[],
                       error=first, metrics={"volume_mm3": math.nan}, **PARAMETERS)
        response = {}
        server._preserve_profile_feature_worker_receipt(
            response, {"operation": "feature.loft", "parameters": PARAMETERS}, payload, RuntimeError("late failure"))
        failed = response["result"]
        self.assertEqual(failed["mutation"], mutation)
        self.assertEqual(failed["error"], first)
        self.assertNotIn("metrics", failed)
        validate_operation_result("feature.loft", failed)


    def test_owned_sections_allow_native_creation_and_clean_readback(self):
        proof = json.loads((Path(__file__).resolve().parents[1] /
                            "docs/evidence/loft-equal-sections-windows-20261201.json").read_text())
        host = self.host()
        host.document.EditRebuild3 = True
        host.document.GetBodies2.side_effect = [None, [object()]]
        guard = Mock()
        metrics = proof["first_native_gate_failure"]["metrics"]
        with patch.object(native, "read_definition", return_value=proof["definition"]), \
                patch.object(native, "_diagnose_features", return_value=dict(healthy=True, truncated=False)), \
                patch.object(native, "measure_part_windows", return_value=dict(ok=True, metrics=metrics)), \
                patch.object(native, "observe_loft_box", return_value=proof["bounding_box"]):
            result, feature = native.create_loft_windows_with_handle(
                app=host.app, document=host.document, sections=host.sections,
                expected_update_stamp=12, recheck_context=guard)
        self.assertTrue(result["ok"], result)
        self.assertIs(feature, host.feature)
        self.assertEqual(result["cleanup_errors"], [])
        self.assertEqual(host.selected, [])
        host.manager.InsertProtrusionBlend2.assert_called_once()
        host.document.ClearSelection2.assert_called_once_with(True)
        guard.assert_called_once()

    def test_success_schema_matches_private_native_measurements(self):
        proof = json.loads((Path(__file__).resolve().parents[1] /
                            "docs/evidence/loft-equal-sections-windows-20261201.json").read_text())
        metrics = proof["first_native_gate_failure"]["metrics"]
        success = dict(
            ok=True, action="feature.loft", **PARAMETERS, mutation=proof["mutation"],
            document=dict(title="Part", path="", type=1, modified=True, update_stamp=14),
            feature=dict(name="Loft1", type="Blend", feature_id="f-native"),
            definition=proof["definition"], bounding_box=proof["bounding_box"], metrics=metrics,
            diagnostics=dict(healthy=True, issues=[], issue_count=0, scanned_feature_count=22,
                             truncated=False, limit=500),
            cleanup_errors=[],
        )
        validate_operation_result("feature.loft", success)
        with self.assertRaisesRegex(OperationResultInvalid, "section IDs must be distinct"):
            validate_operation_result("feature.loft", dict(success, end_sketch_id=PARAMETERS["sketch_id"]))
