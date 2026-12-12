"""Generated-only assembly motion, real daemon handler and mock native objects."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import math
from types import SimpleNamespace
from unittest import TestCase, mock

from swcli import cli, mcp, assembly_pose as pose
from swcli.daemon.assembly_pose_operations import pose_host
from swcli.daemon.operations import execute_operation
from swcli.daemon.pose_generation import advance
from swcli.hosts.windows_assembly_target_observation import AssemblyTargetObservationError
from swcli.operation_schemas import validate_operation_request
from swcli.sdk import Client
from swcli.sdk.runtime import ProtocolError
import test_component_transform as base


class PoseTests(TestCase):
    def setUp(self):
        self.fx = f = base.TransformTests()
        with mock.patch.object(tempfile, "tempdir", str(Path(tempfile.gettempdir()).resolve())):
            f.setUp()
        self.addCleanup(f.doCleanups)
        self.app, self.asm, self.part = f.f.app, f.f.asm, f.f.part
        self.app.GetDocumentCount = 2
        source = f.f.f
        for body, faces in [(source.source_body, source.source_faces), *zip(source.bodies, source.body_faces)]:
            faces.clear()
            for sign in (-1, 0, 1):
                surface = SimpleNamespace(IsPlane=bool(sign), IsCylinder=not sign,
                    CylinderParams=(0, 0, 0, 0, 0, 1, .004), PlaneParams=(0, 0, sign, 0, 0, .005*(1+sign)))
                faces.append(SimpleNamespace(GetSurface=surface, GetBody=body, Normal=(0, 0, sign),
                    GetArea=math.pi*(16 if sign else 80)*1e-6, FaceInSurfaceSense=False))
            body.GetFaceCount = 3
            body.GetFaces = faces
        self.app.Visible = False
        self.asm.IsOpenedReadOnly = False
        self.asm.EditRebuild3 = mock.Mock(spec=lambda: None, side_effect=self.rebuild)
        f.fixed.Transform2.ArrayData[11] = -.005
        f.moving.Transform2.ArrayData[9:12] = [0, 0, .025]
        self.docs = f.f.documents
        self.context = dict(f.f.context)
        lease = self.docs.acquire_lease(f.f.entry, session_id="mates", ttl_seconds=60)
        self.context["lease_id"] = lease["lease_id"]
        self.registry = f.f.entry.assembly_targets
        source = self.docs.register(self.part).document_id
        asm = self.context["document_id"]
        part_path, path = self.part.GetPathName, self.asm.GetPathName
        self.steps = [
            ("document.create", None, dict(type="part"), dict(document=dict(document_id="d-000000", path=""))),
            ("sketch.circle", "d-000000", dict(plane="front", radius_mm=4), dict(sketch=dict(sketch_id="s-123456"))),
            ("feature.extrude", "d-000000", dict(sketch_id="s-123456", depth_mm=10), {}),
            ("document.save-as", "d-000000", dict(output=part_path), self.saved(part_path)),
            ("document.close", "d-000000", {}, {}),
            ("document.open", None, dict(path=part_path, read_only=True, mode="resolved"),
             dict(open_mode=dict(actual="resolved", actual_read_only=True, view_only=False), api_errors=0,
                  document=dict(path=part_path, document_id=source, modified=False, update_stamp=7))),
            ("document.create", None, dict(type="assembly"), dict(document=dict(path="", document_id=asm))),
            *(("assembly.add-component", asm, dict(path=part_path, z_mm=30*i),
               dict(component_count_after=i+1, component=dict(name=item.Name2, path=part_path))) for i,item in enumerate(f.parts)),
            ("document.save-as", asm, dict(output=path), self.saved(path)),
        ]
        self.docs.pose_generation = self.history(self.steps)

    def saved(self, path):
        return dict(document=dict(path=path, modified=False, update_stamp=7), api_saved=True,
                    save_errors=0, save_warnings=0)

    def history(self, steps):
        state = None
        for op, doc, values, result in steps:
            if doc:
                result.setdefault("document", {})["document_id"] = doc
            state = advance(state, dict(operation=op, document_id=doc, parameters=values,
                                        session_id="mates"), dict(ok=True, **result))
        return state

    def rebuild(self):
        self.asm.GetSaveFlag = True
        self.asm.stamp_reader.return_value = 8
        return True

    def call(self, token=None, *, isolated=True, **changes):
        values = dict(target=self.fx.moving.Name2, **changes)
        if token:
            values["snapshot_id"] = token
        with pose_host(self.app, isolated=isolated):
            return execute_operation(self.app, pose.MOVE if token else pose.PREVIEW,
                                     values, documents=self.docs, **self.context)

    def test_single_move_and_no_retry(self):
        token = self.call()["snapshot_id"]
        result = self.call(token)
        self.assertTrue(result["ok"], result)
        self.assertTrue(all(result["mutation"].values()))
        self.assertEqual(result["transform"], list(pose.FINAL))
        self.assertEqual(self.registry.mate_mutation_generation, 1)
        self.context["expected_update_stamp"] = 8
        self.assertFalse(self.call(token)["mutation"]["attempted"])
        self.asm.EditRebuild3.assert_called_once()

    def test_omitted_or_altered_history_never_grants(self):
        for index in range(len(self.steps)):
            self.docs.pose_generation = self.history(self.steps[:index] + self.steps[index+1:])
            with self.subTest(index=index), self.assertRaises(AssemblyTargetObservationError):
                self.call()
        self.steps[1][2]["radius_mm"] = 5
        self.assertIsNone(self.history(self.steps))
        self.asm.EditRebuild3.assert_not_called()

    def test_wrong_source_session_foreground_and_bytes(self):
        with self.assertRaises(AssemblyTargetObservationError):
            self.call(isolated=False)
        self.docs.pose_generation["session"] = "another"
        with self.assertRaises(AssemblyTargetObservationError):
            self.call()
        self.docs.pose_generation["session"] = "mates"
        token = self.call()["snapshot_id"]
        Path(self.part.GetPathName).write_bytes(b"replaced")
        self.assertFalse(self.call(token)["mutation"]["attempted"])

    def test_mated_fixed_drift_mirror_scaled_and_component_identity(self):
        f = self.fx
        for obj, field, value in (
            (f.moving, "IsFixed", True), (f.moving, "IsSpeedPak", True),
            (f.moving, "GetMates", lambda: [object()]), (f.moving, "persist", b"\x02changed"),
            (f.moving.Transform2, "ArrayData", [-1, *f.moving.Transform2.ArrayData[1:]]),
            (f.moving.Transform2, "ArrayData", [*f.moving.Transform2.ArrayData[:12], 2, 0, 0, 0]),
            (f.fixed.Transform2, "ArrayData", [*f.fixed.Transform2.ArrayData[:11], 0, 1, 0, 0, 0]),
        ):
            token = self.call()["snapshot_id"]
            with mock.patch.object(obj, field, value):
                self.assertFalse(self.call(token)["mutation"]["attempted"])
        self.asm.EditRebuild3.assert_not_called()

    def test_stale_ticket_does_not_consume_latest_preview(self):
        old = self.call()["snapshot_id"]
        current = self.call()["snapshot_id"]
        self.assertFalse(self.call(old)["mutation"]["attempted"])
        self.assertTrue(self.call(current)["ok"])
        self.assertFalse(self.call(current)["mutation"]["attempted"])
        self.asm.EditRebuild3.assert_called_once()

    def test_configuration_name_is_bound_even_without_stamp_change(self):
        token = self.call()["snapshot_id"]
        self.asm.GetConfigurationNames = ["Changed"]
        self.asm.ConfigurationManager.ActiveConfiguration.Name = "Changed"
        result = self.call(token)
        self.assertFalse(result["mutation"]["attempted"])
        self.asm.EditRebuild3.assert_not_called()

    def test_rebuild_configuration_drift_preserves_attempt(self):
        token = self.call()["snapshot_id"]

        def change_configuration():
            self.asm.GetConfigurationNames = ["Changed"]
            self.asm.ConfigurationManager.ActiveConfiguration.Name = "Changed"
            return self.rebuild()

        self.asm.EditRebuild3.side_effect = change_configuration
        result = self.call(token)
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.assertFalse(result["mutation"]["native_succeeded"])

    def test_late_source_change_before_commit_rejects_without_setting(self):
        from swcli.hosts import windows_assembly_pose as host
        token = self.call()["snapshot_id"]
        original = host.observe
        initial = list(self.fx.moving.Transform2.ArrayData)

        def swap(*args, **kwargs):
            value = original(*args, **kwargs)
            if kwargs.get("capture") is not None:
                Path(self.part.GetPathName).write_bytes(b"late source change")
            return value

        with mock.patch.object(host, "observe", side_effect=swap):
            result = self.call(token)
        self.assertFalse(result["mutation"]["attempted"])
        self.assertEqual(self.fx.moving.Transform2.ArrayData, initial)
        self.asm.EditRebuild3.assert_not_called()

    def test_file_drift_after_rebuild_cannot_publish_verified_pose(self):
        token = self.call()["snapshot_id"]

        def change_baseline():
            Path(self.asm.GetPathName).write_bytes(b"other assembly")
            return self.rebuild()

        self.asm.EditRebuild3.side_effect = change_baseline
        result = self.call(token)
        self.assertFalse(result["ok"])
        self.assertNotIn("transform", result)
        self.assertTrue(all(result["mutation"].values()))
        self.asm.EditRebuild3.assert_called_once()

    def test_superseded_and_expired(self):
        old = self.call()["snapshot_id"]
        self.call()
        self.assertFalse(self.call(old)["mutation"]["attempted"])
        token = self.call()["snapshot_id"]
        with mock.patch("swcli.daemon.assembly_pose_operations.time.monotonic", return_value=10**12):
            self.assertFalse(self.call(token)["mutation"]["attempted"])
        self.asm.EditRebuild3.assert_not_called()

    def test_failed_rebuild_consumes_and_preserves_boundary(self):
        token = self.call()["snapshot_id"]
        self.asm.EditRebuild3.side_effect = RuntimeError("broken")
        receipt = self.call(token)
        self.assertFalse(receipt["ok"])
        self.assertTrue(receipt["mutation"]["may_have_changed"])
        self.assertFalse(receipt["mutation"]["native_succeeded"])
        self.assertFalse(self.call(token)["mutation"]["attempted"])
        self.asm.EditRebuild3.assert_called_once()

    def test_no_arbitrary_matrix_or_fake_provenance(self):
        ctx = {k:v for k,v in self.context.items() if k != "session_id"}
        for extra in (dict(transform=list(pose.FINAL)), dict(source_sha256="0"*64), dict(translation_mm=[1,2,3])):
            with self.assertRaises(ValueError):
                validate_operation_request(pose.PREVIEW, dict(target="floating", **extra), **ctx)
        for key, value in (("lease_id", None), ("document_id", "active"), ("expected_update_stamp", True)):
            with self.assertRaises(ValueError):
                validate_operation_request(pose.PREVIEW, dict(target="floating"), **{**ctx, key:value})

    def test_cli_sdk_and_mcp(self):
        ctx = {k:v for k,v in self.context.items() if k != "session_id"}
        values = dict(target=self.fx.moving.Name2)
        for name in pose.OPERATIONS:
            verb = name.split(".")[-1]
            flags = ["--snapshot-id", values["snapshot_id"]] if name == pose.MOVE else []
            args = cli.build_parser().parse_args(["assembly","pose",verb,"--target",values["target"],
                "--document",ctx["document_id"],"--if-update-stamp","7","--lease",ctx["lease_id"],"--json",*flags])
            self.assertEqual(cli._typed_operation(args), (name, values, True, ctx["document_id"],7,ctx["lease_id"]))
            result = self.call(values.get("snapshot_id"))
            self.assertTrue(result["ok"], result)
            reply = dict(api_version="swcli/v1", request_id=verb, success=True, duration_ms=1, result=result)
            with mock.patch("swcli.sdk.client.call_daemon", return_value=reply) as wire:
                self.assertTrue(getattr(Client(session_id="mates").assembly.pose, verb)(
                    **values, **ctx, request_id=verb).success)
                self.assertEqual(wire.call_args.args, (name, values))
            with mock.patch.object(mcp, "call_daemon", return_value=reply) as wire:
                self.assertTrue(mcp.DaemonBridge(session_id="mates").call(
                    "execute", dict(operation=name, parameters=values, request_id=verb, **ctx))["success"])
                self.assertEqual(wire.call_args.args, (name, values))
            values["snapshot_id"] = result["snapshot_id"]

    def check_frontends(self, name, result, *, ticket=None, valid=False):
        ctx = dict(self.context, request_id="pose-reply")
        session = ctx.pop("session_id")
        reply = dict(api_version="swcli/v1", request_id=ctx["request_id"], success=result["ok"],
                     duration_ms=1, result=result)
        if not result["ok"]:
            fault = result["error"]
            reply["error"] = dict(code=fault["type"], message=fault["message"])
        params = dict(target=self.fx.moving.Name2)
        verb = name.split(".")[-1]
        flags = []
        if ticket:
            params["snapshot_id"] = ticket
            flags = ["--snapshot-id", ticket]
        with mock.patch.object(cli, "call_daemon", return_value=reply) as wire, redirect_stdout(StringIO()) as out:
            rc = cli.main(["--session", session, "--request-id", ctx["request_id"], "assembly", "pose", verb,
                           "--target", params["target"], "--document", ctx["document_id"],
                           "--if-update-stamp", "7", "--lease", ctx["lease_id"], "--json", *flags])
        wire.assert_called_once()
        command = json.loads(out.getvalue())
        self.assertEqual(rc, 0 if valid and result["ok"] else 1)
        with mock.patch.object(mcp, "call_daemon", return_value=reply) as wire:
            bridge = mcp.DaemonBridge(session_id=session)
            tool = bridge.call("execute", dict(operation=name, parameters=params, **ctx))
        wire.assert_called_once()
        with mock.patch("swcli.sdk.client.call_daemon", return_value=reply) as wire:
            method = getattr(Client(session_id=session).assembly.pose, verb)
            if valid:
                self.assertEqual(method(**ctx, **params).result, result)
                self.assertEqual(command, dict(result, request_id=ctx["request_id"]))
                self.assertEqual(tool, reply)
            else:
                with self.assertRaises(ProtocolError) as error:
                    method(**ctx, **params)
                self.assertTrue(error.exception.outcome_unknown)
                self.assertFalse(command["ok"])
                self.assertFalse(tool["success"])
                for payload in (command, tool):
                    self.assertTrue(payload["outcome_unknown"])
                    self.assertNotIn("snapshot_id", payload)
                    self.assertNotIn("result", payload)
        wire.assert_called_once()

    def test_frontends_bind_preview_and_move_replies_to_request(self):
        preview = self.call()
        token = preview["snapshot_id"]
        moved = self.call(token)
        self.check_frontends(pose.PREVIEW, preview, valid=True)
        self.check_frontends(pose.MOVE, moved, ticket=token, valid=True)
        self.check_frontends(pose.MOVE, preview, ticket=token)
        self.check_frontends(pose.PREVIEW, moved)
        for changes in (dict(target="other"), dict(session_id="other"), dict(snapshot_id="pm-"+"0"*64),
                        dict(document=dict(moved["document"], document_id="d-999999")),
                        dict(update_stamp=7, document=dict(moved["document"], update_stamp=7))):
            with self.subTest(changes=changes):
                self.check_frontends(pose.MOVE, dict(moved, **changes), ticket=token)
        self.check_frontends(pose.PREVIEW, dict(preview, update_stamp=8,
            document=dict(preview["document"], update_stamp=8)))

    def test_frontends_preserve_real_partial_move_and_reject_swapped_failure(self):
        token = self.call()["snapshot_id"]
        self.asm.EditRebuild3.side_effect = RuntimeError("broken")
        failed = self.call(token)
        self.assertTrue(failed["mutation"]["may_have_changed"])
        self.check_frontends(pose.MOVE, failed, ticket=token, valid=True)
        self.check_frontends(pose.PREVIEW, failed)
        self.check_frontends(pose.MOVE, dict(failed, action=pose.PREVIEW), ticket=token)

    def test_mutated_cylinder_and_lease_loss_during_staging(self):
        token = self.call()["snapshot_id"]
        surface = self.fx.f.f.source_faces[1].GetSurface
        with mock.patch.object(surface, "CylinderParams", (0,0,0,0,0,1,.005)):
            self.assertFalse(self.call(token)["mutation"]["attempted"])
        token = self.call()["snapshot_id"]
        original = self.fx.math.CreateTransform.side_effect

        def lose_lease(*args):
            self.docs.release_lease(self.context["lease_id"], session_id="mates")
            return original(*args)
        self.fx.math.CreateTransform.side_effect = lose_lease
        self.assertFalse(self.call(token)["mutation"]["attempted"])
        self.asm.EditRebuild3.assert_not_called()

    def test_lease_reacquire_and_mate_mutation_retire_ticket(self):
        token = self.call()["snapshot_id"]
        self.docs.release_lease(self.context["lease_id"], session_id="mates")
        self.context["lease_id"] = self.docs.acquire_lease(
            self.fx.f.entry, session_id="mates", ttl_seconds=60)["lease_id"]
        self.assertFalse(self.call(token)["mutation"]["attempted"])
        token = self.call()["snapshot_id"]
        self.registry.consume_mate_mutation_snapshot()
        self.assertFalse(self.call(token)["mutation"]["attempted"])
        with self.assertRaises(AssemblyTargetObservationError):
            self.call()

    def test_stale_stamp_and_fixed_instance(self):
        with self.assertRaises(AssemblyTargetObservationError):
            with pose_host(self.app, isolated=True):
                execute_operation(self.app, pose.PREVIEW, {"target": self.fx.fixed.Name2},
                                  documents=self.docs, **self.context)
        token = self.call()["snapshot_id"]
        self.context["expected_update_stamp"] += 1
        self.assertFalse(self.call(token)["mutation"]["attempted"])
        self.asm.EditRebuild3.assert_not_called()

    def test_swapped_input_before_open_and_unapproved_session(self):
        from swcli.daemon.pose_generation import pending
        state = self.history(self.steps[:5])
        args = dict(operation="document.open", parameters=self.steps[5][2])
        self.assertIs(pending(state, args), state)
        Path(self.part.GetPathName).write_bytes(b"changed before native open")
        self.assertIsNone(pending(state, args))
        self.assertIsNone(advance(state, dict(operation="document.list", session_id="someone", parameters={}),
                                  dict(ok=True)))

    def test_public_control_cli_matches_entire_typed_failure(self):
        from gate_support import assembly_pose_public as trial
        for label, code in zip(trial.NEGATIVE, ("DocumentUpdateConflict", "AssemblyTargetStale",
                                                "AssemblyTargetsUnavailable", "AssemblyTargetStale")):
            rid = "request-" + label
            op = trial.PREVIEW if label == "pose-fixed" else trial.MOVE
            wire = dict(success=False, request_id=rid, error=dict(code=code, message="refused"))
            if op == trial.MOVE:
                wire["result"] = dict(ok=False, action=op, error=dict(type=code, message="refused"),
                                      mutation=dict(attempted=False, may_have_changed=False, native_succeeded=False),
                                      cleanup_errors=[])
            value = cli._typed_payload(op, wire)
            trial._check_refusal(label, rid, wire, value, code)
            mutated = dict(attempted=False, may_have_changed=True, native_succeeded=True)
            for change in (dict(ok=True), dict(ok=0), dict(request_id="other"), dict(mutation=mutated),
                           dict(action=trial.MOVE if op == trial.PREVIEW else trial.PREVIEW),
                           dict(error=dict(type=code, message="different")), dict(extra=True)):
                with self.subTest(label=label, change=change), self.assertRaises(RuntimeError):
                    trial._check_refusal(label, rid, wire, dict(value, **change), code)
            if op == trial.MOVE:
                # Even a matching CLI and daemon must not report mutation on these controls.
                both = dict(wire, result=dict(wire["result"], mutation=mutated))
                with self.assertRaises(RuntimeError):
                    trial._check_refusal(label, rid, both, cli._typed_payload(op, both), code)

    def test_mcp_pose_preview_checks_text_and_structured_content(self):
        import json
        from gate_support import assembly_pose_public as trial
        wire = dict(success=True, request_id="preview")
        block = dict(type="text", text=json.dumps(wire))
        shown = dict(structuredContent=wire, content=[block], isError=False)
        trial._check_mcp(shown, wire)
        for bad in ([], [block, block], [dict(block, type="image")], [dict(block, text="not json")],
                    [dict(block, text='{"success":false}')], [dict(block, text=json.dumps(dict(wire, success=1)))]):
            with self.subTest(content=bad), self.assertRaises(RuntimeError):
                trial._check_mcp(dict(shown, content=bad), wire)
        with self.assertRaises(RuntimeError):
            trial._check_mcp(dict(shown, structuredContent={}), wire)

    def test_native_trace_extra_setter_and_wrong_reopen_pose_reject(self):
        import json
        from gate_support import assembly_pose_public as trial
        root = self.fx.f.f.folder
        trace = root/"daemon.stderr"
        save, setter, rebuild = "IModelDocExtension.SaveAs3", "IComponent2.Transform2.set", "EditRebuild3"
        report = dict(requests={"host-identity": "host-id", "daemon-stop": "stop-id"})
        rows = []

        def operation(label, op, spans):
            rid = report["requests"][label] = "request-" + label
            wire = root/"wire"/rid
            wire.mkdir(parents=True)
            (root/label).mkdir()
            intent = dict(request_id=rid, operation=op, session_id="assembly-mate-public")
            trial.durable(root/label/"intent.json", intent)
            trial.durable(wire/"request.bin", intent)
            trial.durable(wire/"response.bin", dict(request_id=rid))
            trial.durable(wire/"receipt.json", dict(**intent, forward_attempts=1,
                          request_sha256=trial.digest(wire/"request.bin"),
                          response_sha256=trial.digest(wire/"response.bin")))

            def emit(seq, stage, call, phase):
                rows.append(dict(event="swcli.native-call", worker_pid=7120, request_id=report["requests"][label], operation=op,
                                 sequence=seq, stage=stage, call=call, phase=phase))
            emit(0, "operation", op, "begin")
            for span in spans:
                emit(*span)
            emit(0, "operation", op, "end")

        def pair(seq, stage, call):
            return [(seq, stage, call, phase) for phase in ("begin", "end")]

        operation("extrude", "feature.extrude", pair(1, "read", rebuild))
        for label in ("part-save", "baseline-save"):
            operation(label, "document.save-as", pair(1, "native-save-as", save))
        operation("preview", trial.PREVIEW, pair(1, "read", "Transform2"))
        outer = pair(3, "assembly-mates", rebuild)
        operation("move", trial.MOVE, [*pair(1, "component-pose", setter), *pair(2, "read", "Transform2"),
                                       outer[0], *pair(4, "read", rebuild), outer[1]])
        operation("moved-save", "document.save-as", pair(1, "native-save-as", save))

        def check(events):
            trace.write_text("\n".join(map(json.dumps, events)))
            return trial.audit_trace(root, report)

        self.assertEqual(check(rows), dict(setters=1, saves=3))
        # Replacing an entire operation preserves its nesting and sequences.
        swapped = [dict(row, operation=trial.MOVE,
                        call=trial.MOVE if row["sequence"] == 0 else row["call"])
                   if row["request_id"] == "request-preview" else row for row in rows]
        with self.assertRaisesRegex(RuntimeError, "native operation differs from wire"):
            check(swapped)
        index = next(i for i, r in enumerate(rows) if r["stage"] == "assembly-mates")
        for field, wrong in (("worker_pid", 7121), ("request_id", "request-extrude"), ("operation", "assembly.pose.preview"),
                             ("sequence", 3), ("stage", "assembly-mates"), ("phase", "error")):
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                check(rows[:index+1]+[dict(rows[index+1], **{field:wrong})]+rows[index+2:])
        for malformed in (rows[:index+1]+rows[index+3:], rows[:index]+rows[index+1:],
                          rows[:index+2]+[rows[index+3],rows[index+2]]+rows[index+4:],
                          rows[:index]+rows[index-4:index-2]+rows[index:], rows[:-1]):
            with self.assertRaises(RuntimeError):
                check(malformed)
        # Well-paired extra native reads must also fail despite correct sequencing.
        for call in (setter, rebuild):
            with self.subTest(extra=call), self.assertRaises(RuntimeError):
                check(rows[:index+4]+[dict(row, sequence=5, call=call) for row in rows[index+1:index+3]]
                      +rows[index+4:])
        census = dict(assembly=dict(readonly=True, modified=False), face_count=6, components=[
            dict(fixed=True, name="cylinder-1", transform=trial.ANCHOR, source_state=dict(readonly=True)),
            dict(fixed=False, name=trial.TARGET, transform=trial.FINAL, source_state=dict(readonly=True))])
        trial.check_final(census, dict(mates=[]))
        census["components"][1]["transform"] = trial.ANCHOR
        with self.assertRaises(RuntimeError):
            trial.check_final(census, dict(mates=[]))

    def test_public_runner_cli_arguments_and_single_dispatch(self):
        from gate_support import assembly_pose_public as trial
        parser = cli.build_parser()
        root = self.fx.f.f.folder.resolve()
        parent = root/"parent"
        parent.mkdir()
        calls = []
        doc = dict(document_id="d-aaaaaa", active=True, update_stamp=7)
        new_id = dict(document_id="d-bbbbbb")
        lease = "l-123456789abc"

        def route(label, argv, *, operation, expected=0, wire=None):
            if wire is not None:
                self.assertEqual(cli._typed_operation(parser.parse_args([*argv, "--json"])),
                    (operation, wire["parameters"], True, wire["document_id"], wire["expected_update_stamp"],
                     wire["lease_id"]))
            if operation == "document.save-as":
                Path(wire["parameters"]["output"]).write_text(label)
            calls.append((label, expected))
            return dict(document=dict(doc,modified=True), sketch=dict(sketch_id="s-000000"),
                        api_saved=True, save_errors=0,save_warnings=0,component=dict(name="cylinder-1" if
                            label == "insert-0" else trial.TARGET),lease=dict(lease_id=lease),
                        documents=[doc] if label == "active" else [], count=0, transform=trial.FINAL,
                        update_stamp=8, snapshot_id="pm-"+"b"*64,census={})

        runner = SimpleNamespace(output=parent, args=SimpleNamespace(output=root),cli=route,
                                 catalog=mock.Mock(),close=mock.Mock(),open=mock.Mock(return_value={
                                     **new_id, "update_stamp":8}), list_mates=mock.Mock())
        with mock.patch.object(trial,"_preview",return_value="pm-"+"a"*64), mock.patch.object(trial,"check_final"):
            trial.run(runner)
        self.assertEqual(calls.count(("move",0)), 1)
        self.assertEqual({label for label, expected in calls if expected}, set(trial.NEGATIVE))
