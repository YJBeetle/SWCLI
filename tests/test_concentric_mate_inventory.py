"""Offline controls for private references and the public read-only inventory."""
import contextlib
from copy import copy, deepcopy
import importlib.util
import io
import json
from pathlib import Path
from unittest import TestCase, mock

from swcli import cli, mcp
from swcli.assembly_mate_contracts import CREATE, DELETE, EDIT, OPERATION, SUPPRESS, TARGETS
from swcli.daemon.operations import DocumentUpdateConflict, execute_operation
from swcli.hosts.windows_assembly_target_observation import AssemblyTargetObservationError
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client
import test_assembly_mate_operations as fixture


path = Path(__file__).resolve().parents[1] / "scripts/ci/gate_support/concentric_mate_inventory.py"
spec = importlib.util.spec_from_file_location("concentric_probe", path)
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class ConcentricTests(TestCase):
    def setUp(self):
        self.f = fixture.MateListTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.addCleanup(self.no_mutation)
        self.tree = self.f.features[1]
        self.f.group.GetFirstSubFeature = self.tree
        self.f.all_features = self.f.top + [self.tree]
        self.parts = self.f.f.components
        self.moving = self.parts[1]
        self.configure(True)

    def no_mutation(self):
        self.f.app.ActivateDoc3.assert_not_called()
        self.f.asm.Save3.assert_not_called()
        self.f.asm.CreateMate.assert_not_called()
        self.f.asm.CreateMateData.assert_not_called()

    def configure(self, anti):
        self.tree.GetSpecificFeature2.Alignment = int(anti)
        for component, rows in zip(self.parts, self.f.returned):
            rows[1].Alignment = int(anti)
            component.GetMates.return_value = (rows[1],)
        sign = -1 if anti else 1
        self.moving.Transform2.ArrayData = [sign,0,0,0,1,0,0,0,sign,0,0,.01,1,0,0,0]

    def observe(self, **kw):
        defaults = dict(assembly_path=self.f.asm.GetPathName, source_path=self.f.part.GetPathName,
                        expected_stamp=7, configuration="Default", component_names=self.f.f.names,
                        expected_alignment="anti-aligned")
        return probe.observe(self.f.app, self.f.asm, **{**defaults, **kw})

    def test_anti_aligned_axes_and_private_detached_references(self):
        result, prior = self.observe()
        self.assertEqual(result["signed_dot"], -1)
        self.assertEqual(result["offset_mm"], 0)
        self.assertEqual(result["native_alignment"], 1)
        self.assertEqual(result["assembly_axes"], [[0, 0, 1], [0, 0, -1]])
        self.assertIs(result["write_authorized"], False)
        self.assertIs(result["public_acceptance"], False)
        self.assertIs(result["prior_references_checked"], False)
        json.dumps(result, allow_nan=False)
        self.assertEqual(len(set(prior.faces)), 2)
        for component in self.parts:
            component.GetMates.assert_called_once_with()
        self.f.asm.stamp_reader.return_value = 83
        again, _ = self.observe(expected_stamp=83, previous=prior)
        self.assertIs(again["prior_references_checked"], True)

    def test_aligned_control_and_swapped_face_history(self):
        self.configure(False)
        result, prior = self.observe(expected_alignment="aligned")
        self.assertEqual(result["signed_dot"], 1)
        with self.assertRaisesRegex(AssemblyTargetObservationError, "cylinder identity"):
            self.observe(expected_alignment="aligned", previous=prior._replace(faces=prior.faces[::-1]))

    def test_public_read_matches_checked_endpoints_without_granting_mutation(self):
        proof, _ = self.observe()
        result = self.f.call()
        mate, = result["mates"]
        self.assertEqual((mate["kind"], mate["alignment"]), ("concentric", "anti-aligned"))
        self.assertEqual(mate["endpoints"], [dict(end, surface_kind="cylinder") for end in proof["endpoints"]])
        self.assertIs(result["read_gate"]["write_authorized"], False)
        self.assertNotIn("snapshot_id", result)
        self.assertFalse(self.f.entry.assembly_targets.issued_ids)
        self.assertEqual(self.f.call()["mates"], [mate])
        with self.assertRaises(DocumentUpdateConflict):
            self.f.call(expected_update_stamp=8)

    def test_public_read_checks_signed_axes_in_the_assembly_frame(self):
        # Rotate both cylinders away from Z and translate along their shared X axis.
        self.parts[0].Transform2.ArrayData = [0,0,-1,0,1,0,1,0,0,.02,.03,.04,1,0,0,0]
        self.moving.Transform2.ArrayData = [0,0,1,0,1,0,-1,0,0,.05,.03,.04,1,0,0,0]
        self.assertEqual(self.f.call()["mates"][0]["alignment"], "anti-aligned")
        self.moving.Transform2.ArrayData[11] += .0001
        self.f.expect_native_failure("offset or not opposing")
        self.moving.Transform2.ArrayData = self.parts[0].Transform2.ArrayData
        self.f.expect_native_failure("offset or not opposing")

    def test_public_read_rejects_ambiguous_or_different_source_and_alignment(self):
        other = copy(self.f.part)
        with mock.patch.object(self.moving, "GetModelDoc2", lambda: other):
            self.f.expect_native_failure("two instances of one source")
        with mock.patch.object(self.tree.GetDefinition, "LockRotation", True):
            self.f.expect_native_failure("only unlocked")
        with mock.patch.object(self.f.returned[1][1], "Alignment", 0):
            self.f.expect_native_failure("relationship is unexpected")
        with mock.patch.object(self.f.returned[1][1].refs[0].Reference.GetComponent, "return_value", self.parts[0]):
            self.f.expect_native_failure("endpoint lacks")
        surface = self.f.f.source_faces[0].GetSurface()
        surface.IsPlane = False
        surface.IsCylinder = True
        self.f.expect_native_failure("unambiguous source cylinder")

    def test_public_read_rejects_face_identity_and_pose_drift_inside_census(self):
        original = probe.mates.observe_readonly_active_targets
        for fault in ("identity", "pose"):
            def changed(**kwargs):
                census = original(**kwargs)
                if fault == "identity":
                    from dataclasses import replace
                    other = replace(census.bindings[-1], source=object())
                    return replace(census, bindings=(*census.bindings[:-1], other))
                census.value["components"][1]["transform"][11] += .005
                return census
            with self.subTest(fault=fault), mock.patch.object(probe.mates, "observe_readonly_active_targets", changed):
                self.f.expect_native_failure("same native source cylinder|pose changed")

    def test_public_result_rejects_inconsistent_anti_cylinder_receipt(self):
        result = self.f.call()
        for fault in (
            lambda mate, src: src[1]["document"].update(path="different.SLDPRT"),
            lambda mate, src: src[1]["document"].update(configuration="Other"),
            lambda mate, src: mate["endpoints"][0].update(face_index=0),
            lambda mate, src: mate["endpoints"].reverse(),
            lambda mate, src: mate["endpoints"][0].update(surface_kind="plane"),
            lambda mate, src: mate.update(kind="parallel"),
        ):
            invalid = deepcopy(result)
            fault(invalid["mates"][0], invalid["read_gate"]["sources"])
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OPERATION, invalid)

    def test_public_anti_cylinder_still_refuses_multi_mate_and_all_writes(self):
        self.f.group.GetFirstSubFeature = self.f.features[0]
        self.f.all_features = self.f.top + self.f.features
        self.f.expect_native_failure("only aligned mates")
        self.f.group.GetFirstSubFeature = self.tree
        self.f.all_features = self.f.top + [self.tree]
        self.f.asm.IsOpenedReadOnly = False
        lease = self.f.documents.acquire_lease(self.f.entry, session_id="mates", ttl_seconds=60)
        def call(operation, **kw):
            return execute_operation(self.f.app, operation, kw, documents=self.f.documents,
                                     lease_id=lease["lease_id"], **self.f.context)
        with self.assertRaisesRegex(AssemblyTargetObservationError, "only aligned mates"):
            call(TARGETS)
        for operation, options in (
            (CREATE, dict(kind="concentric", fixed_face_index=1, floating_face_index=1)),
            (EDIT, dict(mate_id="am-"+"1"*64, fixed_face_index=1, floating_face_index=1)),
            (DELETE, dict(mate_id="am-"+"1"*64)),
            (SUPPRESS, dict(mate_id="am-"+"1"*64, configuration_id=1, configuration_name="Peer")),
        ):
            with self.subTest(operation=operation):
                rejected = call(operation, snapshot_id="mc-"+"2"*64, **options)
                self.assertFalse(rejected["ok"])
                self.assertFalse(any(rejected["mutation"].values()))
                self.assertIn("two distinct configurations" if operation == SUPPRESS else "only aligned mates",
                              rejected["error"]["message"])

    def test_anti_cylinder_receipt_routes_across_cli_sdk_and_mcp(self):
        result = self.f.call()
        raw = dict(api_version="swcli/v1", request_id="anti-read", success=True, duration_ms=1, result=result)
        kwargs = dict(document_id=self.f.entry.document_id, expected_update_stamp=7, request_id="anti-read")
        with mock.patch("swcli.sdk.client.call_daemon", return_value=raw):
            self.assertEqual(Client(session_id="mates").assembly.mates.list(**kwargs).require_result(), result)
        with mock.patch.object(mcp, "call_daemon", return_value=raw):
            self.assertEqual(mcp.DaemonBridge(session_id="mates").call("execute", dict(
                operation=OPERATION, parameters={}, **kwargs))["result"], result)
        out = io.StringIO()
        with mock.patch.object(cli, "call_daemon", return_value=raw), contextlib.redirect_stdout(out):
            rc = cli.main(["--session", "mates", "--request-id", "anti-read", "assembly", "mates", "list",
                           "--document", self.f.entry.document_id, "--if-update-stamp", "7", "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out.getvalue()), dict(result, request_id="anti-read"))

    def test_stale_swapped_duplicate_and_config_fail_before_owner_reads(self):
        for change in (dict(expected_stamp=6), dict(expected_stamp=True),
                       dict(configuration="Peer"), dict(component_names=self.f.f.names[::-1]),
                       dict(component_names=["a", "A"])):
            with self.subTest(change=change), self.assertRaises(AssemblyTargetObservationError):
                self.observe(**change)
        self.f.f.assert_no_owner()
        for component in self.parts:
            component.GetMates.assert_not_called()

    def test_reject_background_writable_dirty_unresolved_and_locked(self):
        for obj, member, value in (
            (self.f.app, "ActiveDoc", object()), (self.f.asm, "GetSaveFlag", True),
            (self.f.asm, "IsOpenedReadOnly", False), (self.f.part, "IsOpenedReadOnly", False),
            (self.f.part, "IsOpenedViewOnly", True), (self.moving, "GetSuppression2", 1),
            (self.tree.GetDefinition, "LockRotation", True),
            (self.tree.GetSpecificFeature2, "Alignment", True),
            (self.tree.GetSpecificFeature2, "Type", 0),
        ):
            with self.subTest(member=member), mock.patch.object(obj, member, value):
                with self.assertRaises(AssemblyTargetObservationError):
                    self.observe()

    def test_matching_native_alignment_alone_does_not_prove_geometry(self):
        for pose in ([1,0,0,0,1,0,0,0,1,0,0,0,1,0,0,0],
                     [-1,0,0,0,1,0,0,0,-1,.001,0,0,1,0,0,0],
                     [0,0,1,0,1,0,-1,0,0,0,0,0,1,0,0,0]):
            self.moving.Transform2.ArrayData = pose
            with self.assertRaisesRegex(AssemblyTargetObservationError, "axes disagree"):
                self.observe()

    def test_inconsistent_component_alignment_or_returned_owner(self):
        mate = self.f.returned[1][1]
        mate.Alignment = 0
        with self.assertRaisesRegex(AssemblyTargetObservationError, "component relationship"):
            self.observe()
        mate.Alignment = 1
        mate.refs[0].Reference.GetComponent.return_value = self.parts[0]
        with self.assertRaisesRegex(AssemblyTargetObservationError, "endpoint lacks"):
            self.observe()

    def test_mixed_tree_and_changed_files_do_not_authorize_replay(self):
        _, prior = self.observe()
        Path(self.f.asm.GetPathName).write_bytes(b"changed")
        with self.assertRaisesRegex(AssemblyTargetObservationError, "reopen fixture differs"):
            self.observe(previous=prior)
        self.f.group.GetFirstSubFeature = self.f.features[0]
        self.f.all_features = self.f.top + self.f.features
        with self.assertRaisesRegex(AssemblyTargetObservationError, "one concentric"):
            self.observe()

    def test_compare_controls_requires_prior_identity_and_same_source(self):
        _, prior = self.observe()
        anti, _ = self.observe(previous=prior)
        self.configure(False)
        self.f.asm.GetPathName = str(self.f.f.folder / "control.SLDASM")
        Path(self.f.asm.GetPathName).write_bytes(b"aligned control")
        initial, prior = self.observe(expected_alignment="aligned")
        with self.assertRaisesRegex(AssemblyTargetObservationError, "prior references"):
            probe.compare_controls(initial, anti)
        aligned, _ = self.observe(expected_alignment="aligned", previous=prior)
        self.assertEqual(probe.compare_controls(aligned, anti)["signed_dots"], [1, -1])
        for change in (dict(source_sha256="wrong"), dict(source_configuration="Peer"),
                       dict(assembly_sha256=anti["assembly_sha256"]), dict(source_cylinder={})):
            with self.assertRaises(AssemblyTargetObservationError):
                probe.compare_controls(dict(aligned, **change), anti)

    def test_component_drift_after_getmates_is_not_a_partial_success(self):
        mate = self.f.returned[1][1]
        def drift():
            self.moving.Transform2.ArrayData[11] += .001
            return (mate,)
        self.moving.GetMates.side_effect = drift
        with self.assertRaisesRegex(AssemblyTargetObservationError, "component changed"):
            self.observe()

    def test_ambiguous_cylinder_selection_rejected_before_component_mate_reads(self):
        surface = self.f.f.source_faces[0].GetSurface()
        surface.IsPlane = False
        surface.IsCylinder = True
        with self.assertRaisesRegex(AssemblyTargetObservationError, "unambiguous source cylinder"):
            self.observe()
        for component in self.parts:
            component.GetMates.assert_not_called()
