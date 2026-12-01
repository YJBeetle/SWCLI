"""Strict native-stage and public-route controls for the two standard mate writes."""
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

from swcli import cli, mcp
from swcli.assembly_mate_contracts import CREATE, TARGETS
from swcli.daemon import assembly_mate_operations as operations, server
from swcli.daemon.operations import execute_operation
from swcli.sdk import Client

import test_assembly_mate_operations as mate_fixture
import test_native_sequence as worker_fixture


class Draft:
    @property
    def EntitiesToMate(self):
        return self.faces

    @EntitiesToMate.setter
    def EntitiesToMate(self, value):
        self.faces = tuple(value.value)


class AssemblyMateCreationTests(unittest.TestCase):
    def setUp(self):
        self.mates = mate_fixture.MateListTests()
        self.mates.setUp()
        self.addCleanup(self.mates.doCleanups)
        self.doc = self.mates.asm
        self.app = self.mates.app
        self.doc.IsOpenedReadOnly = False
        self.mates.all_features = list(self.mates.top)
        self.mates.group.GetFirstSubFeature = None
        self.mates.group.GetErrorCode2 = lambda _: 0
        self.mates.group.GetNextFeature = None
        self.doc.FirstFeature = self.mates.group
        for component in self.mates.f.components:
            component.GetMates.return_value = None
        self.mates.f.binder.bind_dispatch = mock.Mock(side_effect=lambda obj, _: obj)
        pythoncom_client = SimpleNamespace(client=sys.modules["win32com.client"])
        win32com_patch = mock.patch.dict("sys.modules", win32com=pythoncom_client)
        win32com_patch.start()
        self.addCleanup(win32com_patch.stop)
        pythoncom = __import__("pythoncom")
        pythoncom.VT_DISPATCH, pythoncom.VT_BSTR, pythoncom.VT_I4 = 9, 8, 3
        def idle(command, title, active):
            command.value = -3
            active.value = False
        self.app.GetRunningCommandInfo = mock.Mock(side_effect=idle)
        self.doc.CreateMateData = mock.Mock(side_effect=self.make_draft)
        self.doc.CreateMate = mock.Mock(side_effect=self.create_native)
        self.doc.EditRebuild3 = mock.Mock(spec=lambda: None, return_value=True)
        self.context = dict(self.mates.context)
        self.documents = self.mates.documents
        lease = self.documents.acquire_lease(self.mates.entry, session_id="mates", ttl_seconds=60)
        self.context["lease_id"] = lease["lease_id"]

    def make_draft(self, code):
        draft = Draft()
        draft.code = code
        return draft

    def create_native(self, draft):
        feature = self.mates.features[draft.code]
        feature.GetNextSubFeature = None
        existing = self.mates.group.GetFirstSubFeature
        if existing is None:
            self.mates.group.GetFirstSubFeature = feature
        else:
            existing.GetNextSubFeature = feature
        self.mates.all_features.append(feature)
        for component, rows in zip(self.mates.f.components, self.mates.returned):
            component.GetMates.return_value = (*tuple(component.GetMates.return_value or ()), rows[draft.code])
        self.doc.GetSaveFlag = True
        self.doc.stamp_reader.return_value += 1
        self.mates.f.components[1].Transform2 = self.mates.f.components[0].Transform2
        return feature

    def call(self, operation, parameters, **context):
        return execute_operation(self.app, operation, parameters, documents=self.documents,
                                 **{**self.context, **context})

    def values(self, kind="coincident", index=0):
        targets = self.call(TARGETS, {})
        self.assertIs(targets["census"]["assembly"]["readonly"], False)
        return dict(kind=kind, snapshot_id=targets["snapshot_id"],
                    fixed_face_index=index, floating_face_index=index)

    def test_aligned_parallel_planes_can_have_nonzero_separation(self):
        feature = self.mates.features[0]
        feature.GetTypeName2 = "MateParallel"
        feature.GetSpecificFeature2.Type = 3
        for rows in self.mates.returned:
            rows[0].Type = 3

        def create_parallel(draft):
            self.assertEqual(draft.code, 3)
            self.assertEqual(draft.MateAlignment, 0)
            draft.code = 0
            created = self.create_native(draft)
            fixed, floating = self.mates.f.components
            pose = list(fixed.Transform2.ArrayData)
            pose[11] += 0.02
            floating.Transform2 = SimpleNamespace(ArrayData=pose)
            return created

        self.doc.CreateMate.side_effect = create_parallel
        result = self.call(CREATE, self.values(kind="parallel"))
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["mate"]["kind"], "parallel")
        self.assertEqual(result["mate"]["alignment"], "aligned")
        self.assertEqual([endpoint["face_index"] for endpoint in result["mate"]["endpoints"]], [0, 0])
        self.doc.Save3.assert_not_called()

    def test_one_aligned_plane_mate_then_one_unlocked_concentric_after_explicit_save(self):
        result = self.call(CREATE, self.values())
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["update_stamp"], 8)
        self.assertEqual(result["mate"]["kind"], "coincident")
        self.assertTrue(all(result["mutation"].values()))
        self.doc.Save3.assert_not_called()
        self.doc.GetSaveFlag = False
        self.context["expected_update_stamp"] = 8
        result = self.call(CREATE, self.values("concentric", 1))
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["update_stamp"], 9)
        self.assertEqual(result["mate"]["kind"], "concentric")
        self.assertEqual(self.doc.CreateMate.call_count, 2)
        self.assertEqual(self.doc.EditRebuild3.call_count, 2)
        self.assertIs(self.doc.CreateMate.call_args.args[0].LockRotation, False)
        self.doc.Save3.assert_not_called()
        self.app.ActivateDoc3.assert_not_called()

    def test_stale_snapshot_wrong_surface_and_late_lease_stop_before_create(self):
        values = self.values()
        stale = self.call(CREATE, dict(values, snapshot_id="mc-" + "a"*64))
        self.assertEqual(stale["error"]["type"], "AssemblyMateStale")
        self.assertFalse(stale["mutation"]["attempted"])
        wrong = self.call(CREATE, dict(values, fixed_face_index=1))
        self.assertEqual(wrong["error"]["type"], "MateTargetMismatch")
        self.doc.CreateMateData.assert_not_called()
        draft = self.make_draft(0)
        def expire(_):
            self.documents.release_lease(self.context["lease_id"], session_id="mates")
            return draft
        self.doc.CreateMateData.side_effect = expire
        expired = self.call(CREATE, values)
        self.assertEqual(expired["error"]["type"], "DocumentLeaseNotFound")
        self.assertFalse(expired["mutation"]["may_have_changed"])
        self.doc.CreateMate.assert_not_called()

    def test_snapshot_with_trailing_newline_rejects_before_native_dispatch(self):
        values = self.values()
        with mock.patch.object(operations, "prepare_request") as dispatch:
            with self.assertRaisesRegex(ValueError, "snapshot_id"):
                self.call(CREATE, dict(values, snapshot_id=values["snapshot_id"] + "\n"))
        dispatch.assert_not_called()

    def test_command_starting_during_staging_and_writable_source_refuse(self):
        values = self.values()
        initial = self.app.GetRunningCommandInfo.side_effect

        def starts(command, title, active):
            command.value = 84
            title.value = "Plane"
            active.value = True

        def command_info(*args):
            if self.app.GetRunningCommandInfo.call_count == 1:
                initial(*args)
            else:
                starts(*args)
        self.app.GetRunningCommandInfo.side_effect = command_info
        refused = self.call(CREATE, values)
        self.assertEqual(refused["error"]["type"], "CommandInProgress")
        self.assertEqual(refused["mutation"], operations.new_mutation())
        self.doc.CreateMateData.assert_called_once()
        self.doc.CreateMate.assert_not_called()
        self.app.GetRunningCommandInfo.side_effect = initial
        self.mates.part.IsOpenedReadOnly = False
        refused = self.call(CREATE, values)
        self.assertEqual(refused["error"]["type"], "UnsupportedAssemblyTargetScope")
        self.assertEqual(refused["mutation"], operations.new_mutation())
        self.doc.CreateMateData.assert_called_once()

    def test_native_null_and_rebuild_failure_preserve_distinct_mutation_boundary(self):
        values = self.values()
        self.doc.CreateMate.side_effect = None
        self.doc.CreateMate.return_value = None
        failed = self.call(CREATE, values)
        self.assertEqual(failed["error"]["type"], "MateCreationFailed")
        self.assertEqual(failed["mutation"], dict(attempted=True, creation_returned=False, may_have_changed=True))
        self.doc.CreateMate.assert_called_once()
        self.doc.EditRebuild3.assert_not_called()
        stale = self.call(CREATE, values)
        self.assertEqual(stale["error"]["type"], "AssemblyMateStale")
        self.assertFalse(stale["mutation"]["attempted"])
        self.doc.CreateMate.assert_called_once()
        fresh = self.values()
        self.assertNotEqual(fresh["snapshot_id"], values["snapshot_id"])
        self.doc.CreateMate.side_effect = self.create_native
        self.doc.EditRebuild3.return_value = False
        failed = self.call(CREATE, fresh)
        self.assertEqual(failed["error"]["type"], "MateSolveFailed")
        self.assertTrue(all(failed["mutation"].values()))
        self.assertNotIn("mate", failed)
        self.doc.Save3.assert_not_called()

    def test_worker_background_refusal_does_not_start_command_or_mutate(self):
        values = self.values()
        self.app.ActiveDoc = self.mates.part
        request = dict(operation=CREATE, parameters=values, request_id="bg-mate", **self.context)
        with mock.patch.object(server, "DocumentRegistry", return_value=self.documents), \
             mock.patch.object(server, "native_api_sequence") as sequence:
            responses, _, _ = worker_fixture.NativeSequenceTests().run_worker(
                self.app, True, execute_operation, [request, None])
        response = responses.put.call_args.args[0]
        self.assertEqual(response["error"]["code"], "AssemblyNotActive")
        self.assertEqual(response["result"]["mutation"], operations.new_mutation())
        self.assertIs(self.app.ActiveDoc, self.mates.part)
        sequence.assert_not_called()
        self.app.ActivateDoc3.assert_not_called()
        self.doc.CreateMateData.assert_not_called()

    def test_late_worker_failure_preserves_actual_mutation_and_first_error(self):
        values = self.values()
        self.doc.CreateMate.side_effect = None
        self.doc.CreateMate.return_value = None
        result = self.call(CREATE, values)
        response = server._error_response("late", "NativeCommandRestoreFailed", "restore failed")
        server._preserve_mate_mutation_receipt(response, CREATE, result, RuntimeError("restore failed"))
        self.assertEqual(response["error"]["code"], "NativeCommandRestoreFailed")
        self.assertEqual(cli._typed_payload(CREATE, response)["error"]["type"], "MateCreationFailed")
        self.assertEqual(response["result"]["mutation"], result["mutation"])
        self.assertEqual(response["result"]["error"]["worker_error"], {
            "type": "NativeCommandRestoreFailed", "message": "restore failed",
        })

    def test_cli_sdk_and_mcp_forward_same_lease_and_snapshot(self):
        values = self.values()
        args = cli.build_parser().parse_args([
            "assembly", "mates", "create", "coincident", "--snapshot-id", values["snapshot_id"],
            "--fixed-face-index", "0", "--floating-face-index", "0", "--document", self.context["document_id"],
            "--if-update-stamp", "7", "--lease", self.context["lease_id"], "--json",
        ])
        self.assertEqual(cli._typed_operation(args), (CREATE, values, True, self.context["document_id"],
                                                       7, self.context["lease_id"]))
        result = self.call(CREATE, values)
        self.assertTrue(result["ok"], result)
        reply = dict(api_version="swcli/v1", request_id="create", success=True, duration_ms=1, result=result)
        context = dict(self.context, request_id="create")
        context.pop("session_id")
        with mock.patch("swcli.sdk.client.call_daemon", return_value=reply) as wire:
            self.assertTrue(Client(session_id="mates").assembly.mates.create(**values, **context).success)
            self.assertEqual(wire.call_args.args, (CREATE, values))
            self.assertEqual(wire.call_args.kwargs["lease_id"], self.context["lease_id"])
        with mock.patch.object(mcp, "call_daemon", return_value=reply) as wire:
            bridge = mcp.DaemonBridge(session_id="mates")
            self.assertTrue(bridge.call("execute", {"operation":CREATE, "parameters":values, **context})["success"])
            self.assertEqual(wire.call_args.args, (CREATE, values))
