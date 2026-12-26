"""A preflight observes blockers without repairing them or traversing faces."""
from copy import deepcopy
import unittest
from unittest import mock

import test_assembly_mate_operations as fixtures
from swcli import cli, mcp
from swcli.daemon.operations import DocumentUpdateConflict, execute_operation
from swcli.hosts.windows_assembly_target_observation import AssemblyTargetObservationError
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.scan_preflight import OP
from swcli.sdk import Client


class ScanPreflightTests(unittest.TestCase):
    def setUp(self):
        t = self.t = fixtures.MateListTests()
        t.setUp()
        self.addCleanup(t.doCleanups)
        self.assembly = t.asm
        self.body = t.f.source_body
        self.body.GetFaces = mock.Mock(side_effect=AssertionError("unexpected face enumeration"))
        self.assembly.ClearSelection2 = mock.Mock(side_effect=AssertionError("selection cleared"))
        self.assembly.EditRebuild3 = mock.Mock(side_effect=AssertionError("rebuilt"))

    def read(self, **kwargs):
        t = self.t
        result = execute_operation(t.app, OP, {}, documents=t.documents, **dict(t.context, **kwargs))
        validate_operation_result(OP, result)
        return result

    def test_report_simultaneous_blockers_without_modifying_assembly(self):
        a = self.assembly
        a.SelectionManager.GetSelectedObjectCount2 = lambda mark: 1
        a.IsOpenedReadOnly = False
        a.Extension.NeedsRebuild2 = 1
        self.body.GetFaceCount = 2049
        result = self.read()
        self.assertEqual((result["selection_count"], result["needs_rebuild"]), (1, 1))
        self.assertFalse(result["assembly"]["readonly"])
        self.assertEqual(result["face_limit"], 2048)
        self.assertEqual([r["source_face_count"] for r in result["components"]], [2049, 2049])
        self.assertEqual([r["status"] for r in result["components"]], ["over_limit"] * 2)
        self.body.GetFaces.assert_not_called()
        self.t.app.ActivateDoc3.assert_not_called()
        for method in (a.ClearSelection2, a.EditRebuild3, a.Save3):
            method.assert_not_called()

    def test_wrong_configuration_reports_only_loaded_instance_counts(self):
        first, second = self.t.f.components
        first.GetSuppression2 = 1
        first.GetModelDoc2 = mock.Mock(side_effect=AssertionError("resolved component"))
        second.ReferencedConfiguration = "Other"
        self.t.f.bodies[1].GetFaceCount = 2049
        self.t.part.GetBodies2.reset_mock()
        rows = self.read()["components"]
        self.assertEqual([r["status"] for r in rows], ["unresolved", "configuration_mismatch"])
        self.assertFalse(any("source_face_count" in r for r in rows))
        self.t.part.GetBodies2.assert_not_called()
        first.GetBodies3.assert_not_called()
        self.assertEqual(second.GetBodies3.call_count, 2)
        self.assertEqual(rows[1]["component_solid_count"], 1)
        self.assertEqual(rows[1]["component_body_info"], 1)
        self.assertEqual(rows[1]["component_status"], "over_limit")
        self.assertEqual(rows[1]["component_face_count"], 2049)
        self.assertFalse({"solid_count", "sheet_count"} & rows[1].keys())

    def test_unloaded_or_non_part_skips_instance_counts(self):
        first, second = self.t.f.components
        first.GetModelDoc2 = lambda: None
        second.GetModelDoc2 = lambda: self.assembly
        rows = self.read()["components"]
        self.assertEqual([r["status"] for r in rows], ["unloaded", "not_part"])
        first.GetBodies3.assert_not_called()
        second.GetBodies3.assert_not_called()

    def test_same_source_distinct_instance_face_budgets(self):
        self.body.GetFaceCount = 2048
        for body, count in zip(self.t.f.bodies, (2048, 2049)):
            body.GetFaceCount = count
            body.GetFaces = mock.Mock(side_effect=AssertionError("instance faces enumerated"))
        rows = self.read()["components"]
        self.assertEqual([r["status"] for r in rows], ["within_limit"] * 2)
        self.assertEqual([r["component_status"] for r in rows], ["within_limit", "over_limit"])
        self.assertEqual([r["component_face_count"] for r in rows], [2048, 2049])
        for body in self.t.f.bodies:
            body.GetFaces.assert_not_called()

    def machined_instance(self, index, count):
        body = self.t.f.bodies[index]
        body.GetFaceCount = count
        body.GetFaces = mock.Mock(side_effect=AssertionError("machined faces enumerated"))

        def bodies(kind, info):
            self.assertEqual(kind, 0)
            info.value = (0,)
            return (body,)

        self.t.f.components[index].GetBodies3 = bodies

    def test_machined_instance_limits_are_independent_of_source(self):
        self.machined_instance(0, 2048)
        self.machined_instance(1, 2049)
        for count, status in ((2048, "within_limit"), (2049, "over_limit")):
            with self.subTest(source=count):
                self.body.GetFaceCount = count
                rows = self.read()["components"]
                self.assertEqual([(r["source_face_count"], r["status"]) for r in rows], [(count, status)] * 2)
                self.assertEqual([(r["component_solid_count"], r["component_body_info"],
                                   r["component_face_count"], r["component_status"]) for r in rows],
                                 [(1, 0, 2048, "within_limit"), (1, 0, 2049, "over_limit")])
        self.body.GetFaces.assert_not_called()
        for body in self.t.f.bodies:
            body.GetFaces.assert_not_called()

    def test_machined_instance_rejects_invalid_or_changing_count(self):
        for value in (0, -1, False, 1.0, None):
            self.machined_instance(0, value)
            with self.subTest(count=value), self.assertRaisesRegex(AssemblyTargetObservationError, "component face"):
                self.read()
        self.machined_instance(0, mock.Mock(spec=[], side_effect=[2048, 2049]))
        with self.assertRaisesRegex(AssemblyTargetObservationError, "component counts"):
            self.read()

    def test_same_count_cannot_hide_machined_to_normal_flag_change(self):
        flags = iter((0, 1))

        def bodies(kind, info):
            info.value = (next(flags),)
            return (self.t.f.bodies[0],)

        self.t.f.components[0].GetBodies3 = bodies
        with self.assertRaisesRegex(AssemblyTargetObservationError, "component counts"):
            self.read()

    def test_unsupported_component_bodies_keep_source_counts(self):
        first = self.t.f.components[0]
        for flags in ((), (-1,), (2,), (0, 1), (1, 1)):
            def bodies(kind, info):
                self.assertEqual(kind, 0)
                info.value = flags
                return tuple(object() for _ in flags)
            first.GetBodies3 = bodies
            row = self.read()["components"][0]
            self.assertEqual(row["source_face_count"], 2)
            self.assertEqual(row["component_solid_count"], len(flags))
            self.assertEqual(row["component_status"], "unsupported_bodies")
            self.assertNotIn("component_face_count", row)
            if len(flags) == 1:
                self.assertEqual(row["component_body_info"], flags[0])
            else:
                self.assertNotIn("component_body_info", row)

    def test_invalid_component_info_or_count_and_drift(self):
        first = self.t.f.components[0]
        original = first.GetBodies3
        for flags in (None, (), (False,), (True,), (0.0,), (1.0,), (1, 1)):
            def bodies(kind, info):
                info.value = flags
                return (self.t.f.bodies[0],)
            first.GetBodies3 = bodies
            with self.assertRaisesRegex(AssemblyTargetObservationError, "component body info"):
                self.read()
        first.GetBodies3 = original
        for value in (0, True, -1):
            self.t.f.bodies[0].GetFaceCount = value
            with self.assertRaisesRegex(AssemblyTargetObservationError, "component face"):
                self.read()
        self.t.f.bodies[0].GetFaceCount = mock.Mock(spec=[], side_effect=[127, 128])
        with self.assertRaisesRegex(AssemblyTargetObservationError, "component counts"):
            self.read()

    def test_body_scope_and_limit(self):
        for count in (64, 65, 128, 129, 435, 463, 745, 762, 1055, 2048):
            with self.subTest(count=count):
                self.body.GetFaceCount = count
                self.assertEqual(self.read()["components"][0]["status"], "within_limit")
        self.body.GetFaceCount = 2049
        self.assertEqual(self.read()["components"][0]["status"], "over_limit")
        self.t.part.GetBodies2.side_effect = lambda kind, _: (self.body, self.body) if not kind else ()
        for component in self.t.f.components:
            component.GetBodies3.reset_mock()
        rows = self.read()["components"]
        for component, row in zip(self.t.f.components, rows):
            self.assertEqual(row["status"], "unsupported_bodies")
            self.assertEqual(row["solid_count"], 2)
            self.assertNotIn("source_face_count", row)
            self.assertEqual(row["component_status"], "within_limit")
            self.assertEqual(row["component_body_info"], 1)
            self.assertEqual(component.GetBodies3.call_count, 2)

    def test_mismatch_rechecks_raw_instance_flag_even_if_still_unsupported(self):
        first, second = self.t.f.components
        first.ReferencedConfiguration = second.ReferencedConfiguration = "Other"
        self.t.part.GetBodies2.reset_mock()
        values = iter((-1, 2))

        def bodies(kind, info):
            info.value = (next(values),)
            return (object(),)

        first.GetBodies3 = bodies
        with self.assertRaisesRegex(AssemblyTargetObservationError, "component counts"):
            self.read()
        self.t.part.GetBodies2.assert_not_called()

    def test_mismatch_detects_instance_face_count_drift_without_reading_source_bodies(self):
        for component in self.t.f.components:
            component.ReferencedConfiguration = "Other"
        self.t.part.GetBodies2.reset_mock()
        self.t.f.bodies[0].GetFaceCount = mock.Mock(spec=[], side_effect=[435, 436])
        with self.assertRaisesRegex(AssemblyTargetObservationError, "component counts"):
            self.read()
        self.t.part.GetBodies2.assert_not_called()

    def test_validate_independent_instance_evidence_when_source_unavailable(self):
        self.machined_instance(0, 2048)
        self.t.f.components[0].ReferencedConfiguration = "Other"
        self.t.part.GetBodies2.side_effect = lambda kind, _: (self.body, self.body) if not kind else ()
        result = self.read()
        self.assertEqual([row["status"] for row in result["components"]],
                         ["configuration_mismatch", "unsupported_bodies"])
        for index in (0, 1):
            for field in ("component_solid_count", "component_status", "component_face_count", "component_body_info"):
                altered = deepcopy(result)
                del altered["components"][index][field]
                with self.subTest(index=index, missing=field), self.assertRaises(OperationResultInvalid):
                    validate_operation_result(OP, altered)
            for change in (dict(source_face_count=2), dict(component_body_info=2),
                           dict(component_body_info=True), dict(component_body_info=1.0),
                           dict(component_solid_count=2),
                           dict(component_face_count=2049), dict(component_status="unsupported_bodies")):
                altered = deepcopy(result)
                altered["components"][index].update(change)
                with self.subTest(index=index, change=change), self.assertRaises(OperationResultInvalid):
                    validate_operation_result(OP, altered)
            altered = deepcopy(result)
            row = altered["components"][index]
            del row["component_face_count"]
            row["component_status"] = "unsupported_bodies"
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, altered)
            row["component_body_info"] = 2
            validate_operation_result(OP, altered)
            row["component_solid_count"] = 2
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, altered)

    def test_reject_stale_or_background_before_enumerating(self):
        with self.assertRaises(DocumentUpdateConflict):
            self.read(expected_update_stamp=8)
        self.t.app.ActiveDoc = self.t.part
        with self.assertRaises(AssemblyTargetObservationError):
            self.read()
        self.assembly.GetComponents.assert_not_called()

    def test_reject_selection_and_source_drift(self):
        self.assembly.SelectionManager.GetSelectedObjectCount2 = mock.Mock(side_effect=[1, 0])
        with self.assertRaisesRegex(AssemblyTargetObservationError, "assembly state changed"):
            self.read()
        self.assembly.SelectionManager.GetSelectedObjectCount2 = lambda mark: 0
        self.body.GetFaceCount = mock.Mock(spec=[], side_effect=[128, 128, 128, 129])
        with self.assertRaisesRegex(AssemblyTargetObservationError, "source state changed"):
            self.read()

    def test_identical_source_metadata_cannot_hide_replacement(self):
        from copy import copy
        first = self.t.f.components[0]
        first.GetModelDoc2 = mock.Mock(spec=[], side_effect=[self.t.part, copy(self.t.part)])
        with self.assertRaisesRegex(AssemblyTargetObservationError, "source identity changed"):
            self.read()

    def test_validate_component_evidence(self):
        result = self.read()
        for key in ("component_solid_count", "component_status", "component_face_count", "component_body_info"):
            altered = deepcopy(result)
            del altered["components"][0][key]
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, altered)
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, dict(result, face_limit=128))
        for change in (dict(status="over_limit"), dict(source_face_count=2049),
                       dict(component_status="over_limit"), dict(component_solid_count=2),
                       dict(component_face_count=2049), dict(component_status="unsupported_bodies"),
                       dict(name=result["components"][1]["name"]), dict(status="unloaded")):
            altered = deepcopy(result)
            altered["components"][0].update(change)
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, altered)

    def test_input_limit_is_independent_of_interference_face_output(self):
        scan = OPERATION_CATALOG["assembly.scan-solids"]
        preflight = OPERATION_CATALOG[OP]
        self.assertEqual(preflight.result["properties"]["face_limit"]["const"], 2048)
        for spec in (preflight, scan):
            self.assertIn("2048 faces", spec.parameters["description"])
        sample = scan.result["properties"]["samples"]["items"]
        detail = sample["properties"]["interference"]["properties"]
        for side in ("fixed_faces", "moving_faces"):
            self.assertEqual(detail[side]["maxItems"], 128)

    def test_explicit_read_context_and_clients(self):
        ctx = dict(document_id="d-ab12cd", expected_update_stamp=7)
        args = cli.build_parser().parse_args(["assembly", "scan-preflight", "--document", "d-ab12cd",
                                              "--if-update-stamp", "7", "--json"])
        self.assertEqual(cli._typed_operation(args), (OP, {}, True, "d-ab12cd", 7, None))
        for bad in (dict(document_id="active"), dict(expected_update_stamp=None), dict(lease_id="l-ab12cd34ef56")):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, {}, **dict(ctx, **bad))
        response = dict(api_version="swcli/v1", request_id="read", duration_ms=1, success=True, result=self.read())
        ctx["document_id"] = response["result"]["document"]["document_id"]
        with mock.patch("swcli.sdk.client.call_daemon", return_value=response) as sdk, \
             mock.patch("swcli.mcp.call_daemon", return_value=response) as bridge:
            Client(session_id="mates").assembly.scan_preflight(request_id="read", **ctx).require_result()
            mcp.DaemonBridge(session_id="mates").call("execute", dict(operation=OP, parameters={},
                                                                       request_id="read", **ctx))
        for wire in (sdk, bridge):
            self.assertEqual(wire.call_args.args, (OP, {}))
            self.assertEqual(wire.call_args.kwargs["expected_update_stamp"], 7)
