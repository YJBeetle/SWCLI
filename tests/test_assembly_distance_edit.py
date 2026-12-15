"""J23 product-path doubles, not native SOLIDWORKS or persistence evidence."""
from copy import deepcopy
from types import SimpleNamespace as NS
import unittest
from unittest import mock

from swcli import cli, mcp
from swcli.assembly_mate_contracts import EDIT, TARGETS
from swcli import assembly_distance_edit_contracts as contract
from swcli.daemon import assembly_mate_operations as dispatch, server
from swcli.hosts import windows_assembly_distance_edit as native
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import validate_operation_result, OperationResultInvalid
from swcli.sdk import Client
import test_assembly_distance_mate as fixture


class TrackedDefinition:
    def __init__(self, original):
        self.__dict__.update(vars(original))
        self.distance = original.Distance
        self.setter = mock.Mock()

    @property
    def EntitiesToMate(self):
        return self.faces

    @property
    def Distance(self):
        return self.distance

    @Distance.setter
    def Distance(self, value):
        self.setter(value)
        self.distance = value


class DistanceEditTests(unittest.TestCase):
    def setUp(self):
        self.base = fixture.DistanceMateTests()
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)
        self.fx = self.base.fx
        self.app, self.doc = self.fx.app, self.fx.doc
        created = self.fx.call("assembly.mates.create", self.base.values)
        self.assertTrue(created["ok"], created)
        self.doc.GetSaveFlag = False
        self.fx.context["expected_update_stamp"] = created["update_stamp"]
        self.feature = self.fx.mates.features[0]
        self.data = TrackedDefinition(self.feature.GetDefinition)
        def healthy(warning):
            warning.value = False
            return 0
        for feature in self.fx.mates.all_features:
            feature.GetErrorCode2 = healthy
        self.feature.GetDefinition = self.data
        self.feature.ModifyDefinition = mock.Mock(side_effect=self.solve)
        self.fixed, self.floating = self.fx.mates.f.components
        extension = self.doc.Extension
        old_raw, old_resolve = extension.GetPersistReference3.side_effect, extension.GetObjectByPersistReference3.side_effect
        self.component_refs = {b"occurrence-fixed": self.fixed, b"occurrence-floating": self.floating}
        extension.GetPersistReference3.side_effect = lambda obj: next(
            (ref for ref, component in self.component_refs.items() if obj is component), None) or old_raw(obj)
        extension.GetObjectByPersistReference3.side_effect = lambda ref, status: (
            (self.component_refs[ref.value], 0) if ref.value in self.component_refs else old_resolve(ref, status))
        self.targets = self.fx.call(TARGETS, {})
        self.values = dict(snapshot_id=self.targets["snapshot_id"], mate_id=self.targets["mates"][0]["mate_id"], distance_mm=10)
        self.doc.CreateMate.reset_mock()
        self.doc.CreateMateData.reset_mock()
        self.doc.EditRebuild3.reset_mock()

    def solve(self, data, document, component):
        self.assertIs(data, self.data)
        self.assertIs(document, self.doc)
        self.assertIsNone(component.value)
        self.assertEqual(data.Distance, .010)
        pose = list(self.floating.Transform2.ArrayData)
        pose[9] = .010
        self.floating.Transform2 = NS(ArrayData=pose)
        self.doc.GetSaveFlag = True
        self.doc.stamp_reader.return_value += 1
        return True

    def call(self, **changes):
        return self.fx.call(EDIT, {**self.values, **changes})

    def no_write(self, result):
        self.assertFalse(result["ok"], result)
        self.assertEqual(result["mutation"], dispatch.new_mutation(EDIT))
        self.data.setter.assert_not_called()
        self.feature.ModifyDefinition.assert_not_called()
        self.doc.EditRebuild3.assert_not_called()
        self.doc.CreateMate.assert_not_called()
        self.doc.CreateMateData.assert_not_called()
        self.doc.Save3.assert_not_called()
        self.app.ActivateDoc3.assert_not_called()

    def test_positive_one_set_modify_rebuild_and_original_identity_no_save(self):
        result = self.call()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["scope"], contract.SCOPE)
        self.assertEqual(result["distance_edit"], contract.evidence(7.5, 10))
        self.assertEqual(result["mate"]["endpoints"], result["previous_mate"]["endpoints"])
        self.assertNotEqual(result["mate"]["mate_id"], result["previous_mate"]["mate_id"])
        self.assertTrue(all(result["mutation"].values()))
        self.data.setter.assert_called_once_with(.010)
        self.feature.ModifyDefinition.assert_called_once()
        self.doc.EditRebuild3.assert_called_once()
        self.doc.CreateMate.assert_not_called()
        self.doc.Save3.assert_not_called()
        self.app.ActivateDoc3.assert_not_called()
        validate_operation_result(EDIT, result)

    def test_negative_side_is_allowed_but_must_be_preserved(self):
        self.floating.Transform2.ArrayData[9] = -.0075
        target = self.fx.call(TARGETS, {})
        self.values["snapshot_id"] = target["snapshot_id"]
        old_solve = self.solve
        def negative(*args):
            result = old_solve(*args)
            self.floating.Transform2.ArrayData[9] = -.010
            return result
        self.feature.ModifyDefinition.side_effect = negative
        result = self.call()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["distance_edit"], contract.evidence(-7.5, -10))

    def test_reversed_definition_order_is_preserved_not_reset(self):
        self.data.faces = tuple(reversed(self.data.faces))
        original = self.data.faces
        result = self.call()
        self.assertTrue(result["ok"], result)
        self.assertIs(self.data.faces, original)

    def test_schema_rejects_unsupported_numbers_mixed_and_missing_modes(self):
        context = {key: value for key, value in self.fx.context.items() if key != "session_id"}
        invalid = [{**self.values, "distance_mm": x} for x in (True, 0, 7.5, 9, 10.01, float("nan"), float("inf"), None, "10")]
        invalid += [{**self.values, field: 0} for field in ("fixed_face_index", "floating_face_index")]
        base = {key: value for key, value in self.values.items() if key != "distance_mm"}
        invalid += [base, dict(base, fixed_face_index=0), dict(base, floating_face_index=0)]
        for values in invalid:
            with self.subTest(values=values), mock.patch.object(dispatch, "prepare_request") as prepare:
                with self.assertRaises(ValueError):
                    self.fx.call(EDIT, values)
                prepare.assert_not_called()
        validate_operation_request(EDIT, self.values, **context)
        validate_operation_request(EDIT, dict(base, fixed_face_index=0, floating_face_index=1), **context)
        self.data.setter.assert_not_called()

    def test_old_stamp_wrong_mate_snapshot_document_and_lease_reject_before_setter(self):
        self.no_write(self.call(snapshot_id="mc-" + "a"*64))
        self.no_write(self.call(mate_id="am-" + "a"*64))
        self.no_write(self.fx.call(EDIT, self.values, expected_update_stamp=7))
        self.no_write(self.fx.call(EDIT, self.values, document_id="d-aaaaaa"))
        self.fx.documents.release_lease(self.fx.context["lease_id"], session_id="mates")
        self.no_write(self.call())

    def test_flip_advanced_alignment_and_revision_are_closed(self):
        for field, bad, original in (("FlipDimension", True, False), ("IsAdvancedMate", True, False), ("MateAlignment", 1, 0)):
            with self.subTest(field=field):
                setattr(self.data, field, bad)
                self.no_write(self.call())
                setattr(self.data, field, original)
        self.app.RevisionNumber = "33.4.0"
        self.no_write(self.call())

    def test_aliased_definition_faces_and_wrong_owner_refuse(self):
        original = self.data.faces
        self.data.faces = (original[0], original[0])
        self.no_write(self.call())
        self.data.faces = original
        self.fx.mates.f.owners[2].return_value = self.fixed
        self.no_write(self.call())

    def test_unwritten_boolean_null_and_wrong_original_reference_status_refuse(self):
        resolver = self.doc.Extension.GetObjectByPersistReference3
        original = resolver.side_effect
        for result in ((self.fixed, True), (self.fixed, 0.0), (None, 0), (self.floating, 0), (self.fixed, 1)):
            with self.subTest(result=result):
                resolver.side_effect = lambda ref, status, result=result: result if ref.value == b"occurrence-fixed" else original(ref, status)
                self.no_write(self.call())
        resolver.side_effect = original

    def test_late_lease_expiry_before_setter_refuses(self):
        resolve = native._resolve_anchors
        calls = []
        def expire(*args):
            resolve(*args)
            calls.append(1)
            if len(calls) == 2:
                self.fx.documents.release_lease(self.fx.context["lease_id"], session_id="mates")
        with mock.patch.object(native, "_resolve_anchors", side_effect=expire):
            self.no_write(self.call())

    def test_strict_feature_health_refuses_bool_code_unwritten_or_true_warning(self):
        plane = self.fx.mates.top[0]
        for code, warn in ((True, False), (0.0, False), (0, True), (0, None)):
            def unhealthy(output, code=code, warn=warn):
                if warn is not None:
                    output.value = warn
                return code
            plane.GetErrorCode2 = unhealthy
            with self.subTest(code=code, warning=warn):
                self.no_write(self.call())

    def test_setter_changing_another_definition_field_stops_before_modify(self):
        self.data.setter.side_effect = lambda value: setattr(self.data, "FlipDimension", True)
        result = self.call()
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.feature.ModifyDefinition.assert_not_called()
        self.doc.Save3.assert_not_called()

    def test_unrelated_feature_substitution_after_modify_is_rejected(self):
        def substitute(*args):
            self.solve(*args)
            old = self.fx.mates.top[0]
            replacement = NS(**vars(old))
            self.fx.mates.top[0] = replacement
            self.fx.mates.all_features[0] = replacement
            return True
        self.feature.ModifyDefinition.side_effect = substitute
        result = self.call()
        self.assertFalse(result["ok"])
        self.assertIn("unrelated native feature", result["error"]["message"])
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.doc.Save3.assert_not_called()

    def test_original_reference_changed_only_after_solve_is_rejected(self):
        def substitute(*args):
            self.solve(*args)
            self.component_refs[b"occurrence-fixed"] = self.floating
            return True
        self.feature.ModifyDefinition.side_effect = substitute
        result = self.call()
        self.assertFalse(result["ok"])
        self.assertIn("anchor", result["error"]["message"])
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.doc.Save3.assert_not_called()

    def test_wrong_configuration_background_and_reflected_transform_refuse(self):
        self.app.ActiveDoc = self.fx.mates.part
        self.no_write(self.call())
        self.app.ActiveDoc = self.doc
        self.doc.ConfigurationManager.ActiveConfiguration.Name = "Other"
        self.no_write(self.call())
        self.doc.ConfigurationManager.ActiveConfiguration.Name = "Default"
        self.floating.Transform2.ArrayData[0] = -1
        self.no_write(self.call())

    def test_distinct_same_shape_source_document_is_not_same_source_identity(self):
        from dataclasses import replace
        inventory = dispatch.native.observe(self.app, self.doc, document_id=self.fx.context["document_id"],
                                             expected_update_stamp=8, writable=True)
        floating = replace(inventory.components[1], source=object())
        foreign = replace(inventory, components=(inventory.components[0], floating))
        with self.assertRaisesRegex(Exception, "same source part"):
            native._profile(self.app, foreign, self.values["mate_id"], 7.5)
        self.data.setter.assert_not_called()

    def test_setter_failure_is_possible_write_and_consumes_snapshot(self):
        self.data.setter.side_effect = RuntimeError("first setter error")
        result = self.call()
        self.assertEqual(result["error"]["message"], "first setter error")
        self.assertEqual(result["mutation"], dict(attempted=True, native_succeeded=False, may_have_changed=True))
        self.feature.ModifyDefinition.assert_not_called()
        self.doc.EditRebuild3.assert_not_called()
        second = self.call()
        self.assertEqual(second["error"]["type"], "AssemblyMateStale")
        self.assertFalse(second["mutation"]["attempted"])
        self.data.setter.assert_called_once()
        self.doc.Save3.assert_not_called()
        response = server._error_response("j23", "NativeCommandRestoreFailed", "cleanup")
        server._preserve_mate_mutation_receipt(response, EDIT, result, RuntimeError("cleanup"))
        self.assertEqual(response["result"]["error"]["message"], "first setter error")
        self.assertTrue(response["result"]["mutation"]["may_have_changed"])

    def test_lease_lost_during_setter_prevents_modify_and_preserves_possible_write(self):
        self.data.setter.side_effect = lambda value: self.fx.documents.release_lease(
            self.fx.context["lease_id"], session_id="mates")
        result = self.call()
        self.assertEqual(result["error"]["type"], "DocumentLeaseNotFound")
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.feature.ModifyDefinition.assert_not_called()
        self.doc.Save3.assert_not_called()

    def test_setter_mutating_live_stamp_prevents_modify(self):
        self.data.setter.side_effect = lambda value: setattr(self.doc.stamp_reader, "return_value", 99)
        result = self.call()
        self.assertFalse(result["ok"])
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.feature.ModifyDefinition.assert_not_called()
        self.doc.Save3.assert_not_called()

    def test_modify_false_has_no_retry_rebuild_or_save(self):
        self.feature.ModifyDefinition.side_effect = None
        self.feature.ModifyDefinition.return_value = False
        result = self.call()
        self.assertEqual(result["error"]["type"], "MateEditFailed")
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.assertFalse(result["mutation"]["native_succeeded"])
        self.feature.ModifyDefinition.assert_called_once()
        self.doc.EditRebuild3.assert_not_called()
        self.doc.Save3.assert_not_called()

    def test_true_but_unsolved_geometry_is_not_success(self):
        def unsolved(*args):
            self.doc.GetSaveFlag = True
            self.doc.stamp_reader.return_value += 1
            return True
        self.feature.ModifyDefinition.side_effect = unsolved
        result = self.call()
        self.assertFalse(result["ok"])
        self.assertTrue(all(result["mutation"].values()))
        self.assertNotIn("mate", result)
        self.assertNotIn("distance_edit", result)
        self.doc.Save3.assert_not_called()

    def test_equal_unsigned_gap_on_opposite_side_is_rejected(self):
        def flip(*args):
            self.solve(*args)
            self.floating.Transform2.ArrayData[9] = -.010
            return True
        self.feature.ModifyDefinition.side_effect = flip
        result = self.call()
        self.assertEqual(result["error"]["type"], "MateVerificationFailed")
        self.assertIn("signed side", result["error"]["message"])
        self.assertTrue(all(result["mutation"].values()))
        self.doc.Save3.assert_not_called()

    def test_correct_distance_cannot_hide_tangential_drift_or_in_plane_rotation(self):
        for pose in ([1, 0, 0, 0, 1, 0, 0, 0, 1, .010, .001, 0, 1, 0, 0, 0],
                     [1, 0, 0, 0, 0, 1, 0, -1, 0, .010, 0, 0, 1, 0, 0, 0]):
            probe = DistanceEditTests()
            probe.setUp()
            try:
                def drift(*args):
                    probe.solve(*args)
                    probe.floating.Transform2.ArrayData = pose
                    return True
                probe.feature.ModifyDefinition.side_effect = drift
                result = probe.call()
                self.assertFalse(result["ok"], result)
                self.assertIn("normal translation", result["error"]["message"])
                self.assertTrue(result["mutation"]["may_have_changed"])
                probe.doc.Save3.assert_not_called()
            finally:
                probe.doCleanups()

    def test_rebuild_failure_preserves_mutation(self):
        self.doc.EditRebuild3.return_value = False
        result = self.call()
        self.assertEqual(result["error"]["type"], "MateSolveFailed")
        self.assertTrue(all(result["mutation"].values()))
        self.feature.ModifyDefinition.assert_called_once()
        self.doc.Save3.assert_not_called()

    def test_old_snapshot_and_fresh_snapshot_on_edited_product_both_reject(self):
        result = self.call()
        self.assertTrue(result["ok"], result)
        self.doc.GetSaveFlag = False  # Simulate explicit save; this is NOT native save evidence.
        self.fx.context["expected_update_stamp"] = result["update_stamp"]
        old = self.call()
        self.assertFalse(old["mutation"]["attempted"])
        fresh = self.fx.call(TARGETS, {})
        repeated = self.call(snapshot_id=fresh["snapshot_id"], mate_id=fresh["mates"][0]["mate_id"])
        self.assertEqual(repeated["error"]["type"], "UnsupportedAssemblyMateScope")
        self.assertFalse(repeated["mutation"]["attempted"])
        self.data.setter.assert_called_once()

    def test_result_refuses_forged_distance_side_endpoints_and_native_claim(self):
        result = self.call()
        self.assertTrue(result["ok"], result)
        mutations = [
            lambda r: r["mate"].update(solved_distance_mm=7.5),
            lambda r: r["mate"]["endpoints"][1].update(face_index=1),
            lambda r: r["mate"].update(kind="coincident"),
            lambda r: r["distance_edit"].update(after_signed_gap_mm=-10),
            lambda r: r["distance_edit"].update(native_acceptance_proven=True),
            lambda r: r["distance_edit"].update(dof_verified=True),
            lambda r: r.pop("distance_edit"),
            lambda r: r.update(scope="active-assembly-standard-mate-edit-delete-v1"),
        ]
        for mutate in mutations:
            broken = deepcopy(result)
            mutate(broken)
            with self.subTest(mutate=mutate), self.assertRaises(OperationResultInvalid):
                validate_operation_result(EDIT, broken)

    def test_cli_sdk_mcp_forward_exact_same_distance_context(self):
        context = {key: value for key, value in self.fx.context.items() if key != "session_id"}
        tokens = ["assembly", "mates", "edit", self.values["mate_id"], "--snapshot-id", self.values["snapshot_id"],
                  "--distance-mm", "10", "--document", context["document_id"], "--if-update-stamp", "8",
                  "--lease", context["lease_id"], "--json"]
        parsed = cli._typed_operation(cli.build_parser().parse_args(tokens))
        self.assertEqual(parsed, (EDIT, self.values, True, context["document_id"], 8, context["lease_id"]))
        result = self.call()
        self.assertTrue(result["ok"], result)
        reply = dict(api_version="swcli/v1", request_id="j23", success=True, duration_ms=1, result=result)
        context["request_id"] = "j23"
        with mock.patch("swcli.sdk.client.call_daemon", return_value=reply) as wire:
            Client(session_id="mates").assembly.mates.edit(**self.values, **context)
            self.assertEqual(wire.call_args.args, (EDIT, self.values))
        with mock.patch.object(mcp, "call_daemon", return_value=reply) as wire:
            mcp.DaemonBridge(session_id="mates").call("execute", dict(operation=EDIT, parameters=self.values, **context))
            self.assertEqual(wire.call_args.args, (EDIT, self.values))
        with mock.patch("swcli.sdk.client.call_daemon") as wire:
            with self.assertRaises(ValueError):
                Client(session_id="mates").assembly.mates.edit(**dict(self.values, fixed_face_index=0), **context)
            wire.assert_not_called()
        # MCP forwards to the shared daemon validator rather than duplicating it.
        def daemon_refusal(operation, parameters, **wire_context):
            validate_operation_request(operation, parameters, **{key: wire_context[key] for key in
                ("document_id", "expected_update_stamp", "lease_id")})
            raise AssertionError("invalid MCP request passed the daemon validator")
        with mock.patch.object(mcp, "call_daemon", side_effect=daemon_refusal) as wire:
            rejected = mcp.DaemonBridge(session_id="mates").call("execute", dict(operation=EDIT,
                parameters=dict(self.values, fixed_face_index=0), **context))
            self.assertFalse(rejected["success"], rejected)
            wire.assert_called_once()
