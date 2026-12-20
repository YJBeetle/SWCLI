"""A preflight observes blockers without repairing them or traversing faces."""
from copy import deepcopy
import unittest
from unittest import mock

import test_assembly_mate_operations as fixtures
from swcli import cli, mcp
from swcli.daemon.operations import DocumentUpdateConflict, execute_operation
from swcli.hosts.windows_assembly_target_observation import AssemblyTargetObservationError
from swcli.operation_schemas import validate_operation_request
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
        self.body.GetFaceCount = 745
        result = self.read()
        self.assertEqual((result["selection_count"], result["needs_rebuild"]), (1, 1))
        self.assertFalse(result["assembly"]["readonly"])
        self.assertEqual(result["face_limit"], 128)
        self.assertEqual([r["source_face_count"] for r in result["components"]], [745, 745])
        self.assertEqual([r["status"] for r in result["components"]], ["over_limit"] * 2)
        self.body.GetFaces.assert_not_called()
        self.t.app.ActivateDoc3.assert_not_called()
        for method in (a.ClearSelection2, a.EditRebuild3, a.Save3):
            method.assert_not_called()

    def test_no_resolve_or_wrong_configuration_counts(self):
        first, second = self.t.f.components
        first.GetSuppression2 = 1
        first.GetModelDoc2 = mock.Mock(side_effect=AssertionError("resolved component"))
        second.ReferencedConfiguration = "Other"
        self.t.part.GetBodies2.reset_mock()
        rows = self.read()["components"]
        self.assertEqual([r["status"] for r in rows], ["unresolved", "configuration_mismatch"])
        self.assertFalse(any("source_face_count" in r for r in rows))
        self.t.part.GetBodies2.assert_not_called()

    def test_body_scope_and_limit(self):
        self.body.GetFaceCount = 128
        self.assertEqual(self.read()["components"][0]["status"], "within_limit")
        self.body.GetFaceCount = 129
        self.assertEqual(self.read()["components"][0]["status"], "over_limit")
        self.t.part.GetBodies2.side_effect = lambda kind, _: (self.body, self.body) if not kind else ()
        self.assertEqual(self.read()["components"][0]["status"], "unsupported_bodies")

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
        for change in (dict(status="over_limit"), dict(source_face_count=129),
                       dict(name=result["components"][1]["name"]), dict(status="unloaded")):
            altered = deepcopy(result)
            altered["components"][0].update(change)
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, altered)

    def test_explicit_read_context_and_clients(self):
        ctx = dict(document_id="d-ab12cd", expected_update_stamp=7)
        args = cli.build_parser().parse_args(["assembly", "scan-preflight", "--document", "d-ab12cd",
                                              "--if-update-stamp", "7", "--json"])
        self.assertEqual(cli._typed_operation(args), (OP, {}, True, "d-ab12cd", 7, None))
        for bad in (dict(document_id="active"), dict(expected_update_stamp=None), dict(lease_id="l-ab12cd34ef56")):
            with self.assertRaises(ValueError):
                validate_operation_request(OP, {}, **dict(ctx, **bad))
        response = dict(api_version="swcli/v1", request_id="read", duration_ms=1, success=True, result=self.read())
        with mock.patch("swcli.sdk.client.call_daemon", return_value=response) as sdk, \
             mock.patch("swcli.mcp.call_daemon", return_value=response) as bridge:
            Client(session_id="mates").assembly.scan_preflight(request_id="read", **ctx).require_result()
            mcp.DaemonBridge(session_id="mates").call("execute", dict(operation=OP, parameters={},
                                                                       request_id="read", **ctx))
        for wire in (sdk, bridge):
            self.assertEqual(wire.call_args.args, (OP, {}))
            self.assertEqual(wire.call_args.kwargs["expected_update_stamp"], 7)
