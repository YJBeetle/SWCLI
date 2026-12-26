"""Public read-only mate enumeration across the CLI, worker, SDK and MCP contracts."""
from copy import deepcopy
import contextlib
import io
import json
from types import SimpleNamespace as NS
import unittest
from unittest import mock

from swcli import cli, mcp
from swcli.assembly_mate_contracts import CONFIGURATIONS, OPERATION, SUPPRESS, SUPPRESSION_TARGETS
from swcli.daemon import assembly_mate_operations as gate, server
from swcli.daemon.documents import DocumentRegistry
from swcli.daemon.operations import DocumentUpdateConflict, execute_operation
from swcli.hosts.windows_assembly_target_observation import AssemblyTargetObservationError
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client

import test_active_assembly_target_observation as target_fixture
import test_native_sequence as worker_fixture


class ComError(Exception):
    def __init__(self, hresult):
        self.hresult = hresult
        super().__init__(f"COM error {hresult}")


class MateListTests(unittest.TestCase):
    def setUp(self):
        self.f = target_fixture.ActiveAssemblyTargetsTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.app, self.asm, self.part = self.f.app, self.f.assembly, self.f.source
        self.app.GetProcessID = lambda: 100
        self.app.GetDocuments = lambda: (self.asm, self.part)
        self.app.CommandInProgress = False
        self.asm.GetTitle, self.part.GetTitle = "assembly", "source"
        self.asm.SelectionManager = NS(GetSelectedObjectCount2=lambda _: 0)
        self.f.extension.NeedsRebuild2 = 0
        self.asm.Save3 = mock.Mock(side_effect=AssertionError("unexpected save"))
        self.asm.CreateMateData = mock.Mock(side_effect=AssertionError("unexpected mate write"))
        self.documents = DocumentRegistry(self.app)
        self.entry = self.documents.register(self.asm)
        self.context = dict(document_id=self.entry.document_id, expected_update_stamp=7, session_id="mates")
        self.patch(gate, "require_native_windows", return_value=None)
        self.patch(gate.native, "OfficialInterfaces", return_value=self.f.binder)
        self.f.binder.info = lambda name: NS(GetTypeAttr=lambda: NS(iid=name))
        import pythoncom
        pythoncom.VT_EMPTY, pythoncom.VT_BOOL = 0, 11
        patches = mock.patch.dict("sys.modules", {"pywintypes": NS(com_error=ComError)})
        patches.start()
        self.addCleanup(patches.stop)

        self.features, self.returned, self.owners = [], [[], []], []
        for kind, native_type in (("MateCoincident", 0), ("MateConcentric", 1)):
            refs = [NS(ReferenceComponent=c, Reference=self.f.resolved[i*2+native_type])
                    for i, c in enumerate(self.f.components)]
            tree_mate = NS(Type=native_type, Alignment=0, GetMateEntityCount=2, MateEntity=lambda i, r=refs:r[i])
            feature = NS(GetTypeName2=kind, Name="Example " + kind,
                         IsSuppressed2=lambda option, names:(False,), GetErrorCode2=lambda warning:0,
                         GetDefinition=NS(LockRotation=False), GetSpecificFeature2=tree_mate,
                         persist=f"feature-{native_type}".encode())
            self.features.append(feature)
            for rows in self.returned:
                actual = []
                for i, component in reversed(list(enumerate(self.f.components))):
                    receiver = mock.Mock(spec=lambda:None, return_value=component)
                    self.owners.append(receiver)
                    actual.append(NS(ReferenceComponent=component,
                                     Reference=NS(native_token=(i, native_type), GetComponent=receiver)))
                def query(*_):
                    raise ComError(-2147467262)
                rows.append(NS(Type=native_type, Alignment=0, GetMateEntityCount=2, refs=actual,
                               MateEntity=mock.Mock(side_effect=lambda i, r=actual:r[i]),
                               _oleobj_=NS(QueryInterface=query)))
        self.features[0].GetNextSubFeature = lambda: self.features[1]
        self.features[1].GetNextSubFeature = None
        self.group = NS(GetTypeName2="MateGroup", GetFirstSubFeature=lambda: self.features[0])
        self.top = [NS(GetTypeName2="RefPlane"), self.group]
        self.all_features = self.top + self.features
        self.asm.FeatureManager = NS(GetFeatureCount=lambda top:len(self.top if top else self.all_features),
                                     GetFeatures=lambda top:tuple(self.top if top else self.all_features))
        for component, rows in zip(self.f.components, self.returned):
            component.GetMates = mock.Mock(spec=lambda:None, return_value=tuple(rows))
        extension = self.f.extension
        raw, resolve = extension.GetPersistReference3.side_effect, extension.GetObjectByPersistReference3.side_effect
        extension.GetPersistReference3.side_effect = lambda item: item.persist if hasattr(item, "persist") else raw(item)
        extension.GetObjectByPersistReference3.side_effect = (
            lambda ref, status: (next(f for f in self.features if f.persist == ref.value), 0)
            if ref.value.startswith(b"feature-") else resolve(ref, status)
        )

    def patch(self, module, name, **kwargs):
        patch = mock.patch.object(module, name, **kwargs)
        value = patch.start()
        self.addCleanup(patch.stop)
        return value

    def call(self, **context):
        return execute_operation(self.app, OPERATION, {}, documents=self.documents, **{**self.context, **context})

    def expect_native_failure(self, message):
        with self.assertRaisesRegex(AssemblyTargetObservationError, message):
            self.call()
        self.app.ActivateDoc3.assert_not_called()
        self.asm.Save3.assert_not_called()
        self.asm.CreateMateData.assert_not_called()

    def _single_anti_coincident(self):
        self.features[0].GetNextSubFeature = None
        self.all_features = self.top + self.features[:1]
        self.features[0].GetSpecificFeature2.Alignment = 1
        moving = self.f.components[1]
        moving.Transform2.ArrayData = [-1, 0, 0, 0, 1, 0, 0, 0, -1, 0, 0, 0, 1, 0, 0, 0]
        for component, rows in zip(self.f.components, self.returned):
            rows[0].Alignment = 1
            component.GetMates.return_value = (rows[0],)

    def test_single_anti_coincident_read_requires_same_relationship_and_opposing_normals(self):
        self._single_anti_coincident()
        result = self.call()
        self.assertEqual(result["mates"][0]["alignment"], "anti-aligned")
        self.assertIs(result["read_gate"]["write_authorized"], False)
        validate_operation_result(OPERATION, result)
        wrong_kind = deepcopy(result)
        wrong_kind["mates"][0]["kind"] = "concentric"
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OPERATION, wrong_kind)
        wrong_count = deepcopy(result)
        wrong_count["mates"].append(dict(result["mates"][0], alignment="aligned", mate_id="am-"+"9"*64))
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OPERATION, wrong_count)
        self.returned[1][0].Alignment = 0
        self.expect_native_failure("relationship is unexpected")
        self.returned[1][0].Alignment = 1
        self.f.components[1].Transform2.ArrayData = self.f.components[0].Transform2.ArrayData
        self.expect_native_failure("opposing outward normals")

    def test_anti_alignment_still_refuses_multi_mate_and_writable_inventory(self):
        self.features[0].GetSpecificFeature2.Alignment = 1
        self.expect_native_failure("only aligned mates")
        self._single_anti_coincident()
        self.asm.IsOpenedReadOnly = False
        with self.assertRaisesRegex(AssemblyTargetObservationError, "only aligned mates"):
            gate.native.observe(self.app, self.asm, document_id=self.entry.document_id,
                                expected_update_stamp=7, writable=True)
        self.asm.CreateMate.assert_not_called()
        self.asm.Save3.assert_not_called()

    def test_two_endpoint_sources_can_reorder_without_redefining_authoritative_identity(self):
        self.f.components[1].GetMates.return_value = tuple(reversed(self.returned[1]))
        result = self.call()
        validate_operation_result(OPERATION, result)
        self.assertEqual([mate["kind"] for mate in result["mates"]], ["coincident", "concentric"])
        self.assertEqual(len({m["mate_id"] for m in result["mates"]}), 2)
        self.assertEqual([row["component_name"] for row in result["read_gate"]["sources"]], self.f.names)
        for state in [result["read_gate"]["assembly"], *(row["document"] for row in result["read_gate"]["sources"])]:
            self.assertIs(state["readonly"], True)
            self.assertIs(state["modified"], False)
            self.assertIs(state["view_only"], False)
        self.assertEqual(result["update_stamp"], self.context["expected_update_stamp"])
        for component in self.f.components:
            component.GetMates.assert_called_once_with()
        for receiver in self.f.owners + self.owners:
            receiver.assert_called_once_with()
        self.assertFalse(self.entry.assembly_targets.issued_ids)
        self.assertEqual([m["mate_id"] for m in self.call()["mates"]], [m["mate_id"] for m in result["mates"]])
        self.app.ActivateDoc3.assert_not_called()
        self.asm.Save3.assert_not_called()
        changed = deepcopy(result)
        changed["mates"][1]["mate_id"] = changed["mates"][0]["mate_id"]
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OPERATION, changed)

    def configured_parallel(self, peer_suppressed):
        import pythoncom

        pythoncom.VT_ARRAY, pythoncom.VT_BSTR = 8192, 8
        names = ("Original", "Peer")
        configs = {name: NS(Name=name, GetID=index, GetParent=None) for index, name in enumerate(names)}
        self.asm.GetConfigurationNames = lambda: names
        self.asm.GetConfigurationCount = 2
        self.asm.ConfigurationManager.ActiveConfiguration = configs[names[0]]
        self.asm.GetConfigurationByName = configs.get
        feature = self.features[0]
        feature.GetTypeName2 = "MateParallel"
        feature.GetNextSubFeature = None
        feature.GetSpecificFeature2.Type = 3
        feature.peer_suppressed = peer_suppressed
        feature.IsSuppressed2 = mock.Mock(side_effect=lambda option, target: (
            (False,) if option == 1 else (target.value == ("Peer",) and feature.peer_suppressed,)
        ))
        self.all_features = self.top + [feature]
        for component, rows in zip(self.f.components, self.returned):
            rows[0].Type = 3
            component.GetMates.return_value = (rows[0],)

        return feature

    def test_two_configuration_parallel_suppression_is_queried_by_name_without_writes(self):
        feature = self.configured_parallel(True)
        result = execute_operation(self.app, CONFIGURATIONS, {}, documents=self.documents, **self.context)
        self.assertEqual(result["configurations"], [
            {"name": "Original", "configuration_id": 0, "suppressed": False},
            {"name": "Peer", "configuration_id": 1, "suppressed": True},
        ])
        self.assertEqual([row.args[1].value for row in feature.IsSuppressed2.call_args_list if row.args[0] == 3],
                         [("Original",), ("Peer",)])
        self.assertEqual(result["mates"][0]["kind"], "parallel")
        self.app.ActivateDoc3.assert_not_called()
        self.asm.Save3.assert_not_called()
        with self.assertRaises(AssemblyTargetObservationError):
            self.call()

    def suppression_fixture(self, suppressed=False):
        feature = self.configured_parallel(suppressed)
        self.asm.IsOpenedReadOnly = False
        lease = self.documents.acquire_lease(self.entry, session_id="mates", ttl_seconds=60)["lease_id"]
        context = dict(self.context, lease_id=lease)
        self.asm.EditRebuild3 = mock.Mock(spec=lambda: None, return_value=True)

        def write(action, scope, names):
            self.assertEqual((action, scope, names.value), (0, 3, ("Peer",)))
            feature.peer_suppressed = True
            self.asm.GetSaveFlag = True
            self.asm.stamp_reader.return_value += 1
            return True

        feature.SetSuppression2 = mock.Mock(side_effect=write)
        self.patch(gate.changes, "_idle", return_value=None)
        self.patch(gate.creation, "_running_command", return_value={"ui_active": False})

        def call(operation, values, **overrides):
            return execute_operation(self.app, operation, values, documents=self.documents,
                                     **dict(context, **overrides))

        targets = call(SUPPRESSION_TARGETS, {})
        self.assertFalse(targets["document"]["modified"])
        params = dict(snapshot_id=targets["snapshot_id"], mate_id=targets["mate"]["mate_id"],
                      configuration_name="Peer", configuration_id=1)
        return feature, call, params

    def test_configured_suppression_writes_only_the_named_peer_and_invalidates_snapshot(self):
        feature, call, params = self.suppression_fixture()
        generation = self.entry.assembly_targets.mate_mutation_generation
        result = call(SUPPRESS, params)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["changed"])
        self.assertEqual(result["update_stamp"], 8)
        self.assertEqual([row["suppressed"] for row in result["configurations"]], [False, True])
        self.assertTrue(all(result["mutation"].values()))
        feature.SetSuppression2.assert_called_once()
        self.assertEqual(self.entry.assembly_targets.mate_mutation_generation, generation + 1)
        self.asm.Save3.assert_not_called()

    def test_configured_suppression_noop_preserves_clean_stamp_and_snapshot(self):
        feature, call, params = self.suppression_fixture(True)
        result = call(SUPPRESS, params)
        self.assertTrue(result["ok"], result)
        self.assertFalse(result["changed"])
        self.assertFalse(any(result["mutation"].values()))
        self.assertEqual(result["update_stamp"], 7)
        self.assertEqual(call(SUPPRESSION_TARGETS, {})["snapshot_id"], params["snapshot_id"])
        feature.SetSuppression2.assert_not_called()
        self.asm.EditRebuild3.assert_not_called()

    def test_configured_suppression_rejects_stale_and_mismatched_targets(self):
        feature, call, params = self.suppression_fixture()
        cases = (
            (dict(params, snapshot_id="mc-" + "0" * 64), {}, "AssemblyMateStale"),
            (dict(params, mate_id="am-" + "0" * 64), {}, "AssemblyMateNotFound"),
            (dict(params, configuration_id=0), {}, "AssemblyMateTargetMismatch"),
            (dict(params, configuration_name="Original", configuration_id=0), {}, "AssemblyMateTargetMismatch"),
            (params, {"expected_update_stamp": 8}, "DocumentUpdateConflict"),
            (params, {"lease_id": "l-000000000000"}, "DocumentLeaseConflict"),
        )
        for values, context, code in cases:
            with self.subTest(code=code, values=values):
                rejected = call(SUPPRESS, values, **context)
                self.assertFalse(rejected["ok"], rejected)
                self.assertEqual(rejected["error"]["type"], code)
                self.assertFalse(any(rejected["mutation"].values()))
        feature.SetSuppression2.assert_not_called()
        self.asm.EditRebuild3.assert_not_called()

    def test_suppression_failure_preserves_possible_change_and_omits_verified_matrix(self):
        feature, call, params = self.suppression_fixture()
        feature.SetSuppression2.side_effect = None
        feature.SetSuppression2.return_value = False
        rejected = call(SUPPRESS, params)
        self.assertFalse(rejected["ok"], rejected)
        self.assertEqual(rejected["error"]["type"], "MateSuppressionFailed")
        self.assertEqual(rejected["mutation"], dict(attempted=True, may_have_changed=True, native_succeeded=False))
        self.assertNotIn("configurations", rejected)
        self.asm.EditRebuild3.assert_not_called()

    def check_suppression_drift(self, change, error):
        feature, call, params = self.suppression_fixture()
        write = feature.SetSuppression2.side_effect

        def changed(*args):
            applied = write(*args)
            change()
            return applied

        feature.SetSuppression2.side_effect = changed
        result = call(SUPPRESS, params)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["type"], error)
        self.assertTrue(all(result["mutation"].values()))
        self.asm.EditRebuild3.assert_not_called()
        self.app.ActivateDoc3.assert_not_called()

    def test_suppression_focus_lost_stops_before_rebuild(self):
        self.check_suppression_drift(lambda: setattr(self.app, "ActiveDoc", self.part), "AssemblyNotActive")

    def test_suppression_configuration_switch_stops_before_rebuild(self):
        def switch():
            self.asm.ConfigurationManager.ActiveConfiguration = self.asm.GetConfigurationByName("Peer")
        self.check_suppression_drift(switch, "AssemblyMateStale")

    def test_suppression_readback_failure_keeps_native_success_receipt(self):
        feature, call, params = self.suppression_fixture()
        write = feature.SetSuppression2.side_effect

        def mutate_without_target_readback(*args):
            applied = write(*args)
            feature.peer_suppressed = False
            return applied

        feature.SetSuppression2.side_effect = mutate_without_target_readback
        rejected = call(SUPPRESS, params)
        self.assertFalse(rejected["ok"], rejected)
        self.assertEqual(rejected["error"]["type"], "MateVerificationFailed")
        self.assertTrue(all(rejected["mutation"].values()))
        self.assertNotIn("mate", rejected)

    def test_independent_empty_one_part_accepts_native_null_without_face_probing(self):
        self.asm.GetComponents.side_effect = lambda _: (self.f.components[0],)
        self.asm.GetComponentCount = lambda _: 1
        self.all_features = self.top
        self.group.GetFirstSubFeature = None
        self.f.components[0].GetMates.return_value = None
        result = self.call()
        self.assertEqual(result["mates"], [])
        self.assertEqual(len(result["read_gate"]["sources"]), 1)
        self.f.components[0].GetMates.assert_called_once_with()
        self.f.components[1].GetMates.assert_not_called()
        for owner in self.f.owners + self.owners:
            owner.assert_not_called()
        self.f.components[0].GetMates.return_value = (self.returned[0][0],)
        self.expect_native_failure("count differs")

    def test_selection_and_rebuild_refusals_report_both_native_values(self):
        for selected, rebuild in ((1, 0), (0, 1), (2, 1)):
            with self.subTest(selected=selected, rebuild=rebuild):
                self.asm.SelectionManager.GetSelectedObjectCount2 = lambda _: selected
                self.f.extension.NeedsRebuild2 = rebuild
                with self.assertRaises(AssemblyTargetObservationError) as error:
                    self.call()
                message = str(error.exception)
                self.assertIn(f"selection_count={selected}, needs_rebuild={rebuild}", message)
                self.assertEqual("empty selection required" in message, bool(selected))
                self.assertEqual("fully rebuilt assembly required" in message, bool(rebuild))
                self.asm.Save3.assert_not_called()
                self.asm.CreateMateData.assert_not_called()

    def test_false_readonly_and_unknown_tree_reject_before_component_reads(self):
        self.asm.IsOpenedReadOnly = False
        self.expect_native_failure("requires clean readonly")
        self.asm.IsOpenedReadOnly = True
        self.features[0].GetTypeName2 = "MateUnknown"
        self.expect_native_failure("unsupported mate feature")
        for component in self.f.components:
            component.GetMates.assert_not_called()
        for owner in self.f.owners + self.owners:
            owner.assert_not_called()

    def test_nonunique_tree_readback_fails_before_component_relationships(self):
        original = self.f.extension.GetObjectByPersistReference3.side_effect
        self.f.extension.GetObjectByPersistReference3.side_effect = (
            lambda ref, seed:(self.features[1], 0) if ref.value.startswith(b"feature-") else original(ref, seed)
        )
        self.expect_native_failure("returned a different MateGroup feature")
        for component in self.f.components:
            component.GetMates.assert_not_called()

    def test_feature_health_uses_original_dispatch_and_stops_on_native_error(self):
        original, second = self.features
        original.native_token = "first mate"
        typed_health = mock.Mock(side_effect=TypeError("int() cannot convert VARIANT"))
        typed = NS(**{**vars(original), "GetErrorCode2": typed_health})

        def raw_health(warning):
            self.assertEqual(warning.varianttype, 16384 | 11)
            self.assertIs(warning.value, True)
            return 0

        original.GetErrorCode2 = mock.Mock(side_effect=raw_health)
        second.GetErrorCode2 = mock.Mock(return_value=0)
        self.f.binder.bind.side_effect = (
            lambda obj, interface: typed if obj is original and interface == "IFeature" else obj
        )

        self.assertEqual(len(self.call()["mates"]), 2)
        original.GetErrorCode2.assert_called_once()
        typed_health.assert_not_called()
        self.assertTrue(any(call.args[0] is typed
                            for call in self.f.extension.GetPersistReference3.call_args_list))

        for component in self.f.components:
            component.GetMates.reset_mock()
        for code, message in ((1, "native error or warning"), (True, "mate feature error code")):
            with self.subTest(code=code):
                original.GetErrorCode2.reset_mock(side_effect=True)
                original.GetErrorCode2.return_value = code
                second.GetErrorCode2.reset_mock()
                self.expect_native_failure(message)
                original.GetErrorCode2.assert_called_once()
                typed_health.assert_not_called()
                second.GetErrorCode2.assert_not_called()
                for component in self.f.components:
                    component.GetMates.assert_not_called()

    def test_first_endpoint_failure_and_multiplicity_stop_before_second_instance(self):
        first, second = self.returned[0]
        original = first.refs[0].Reference.GetComponent.return_value
        first.refs[0].Reference.GetComponent.return_value = None
        self.expect_native_failure("exact assembly-context owner")
        second.MateEntity.assert_not_called()
        self.f.components[1].GetMates.assert_not_called()
        first.refs[0].Reference.GetComponent.return_value = original
        self.f.components[0].GetMates.return_value = (first, first)
        self.expect_native_failure("unexpected or repeated")
        self.f.components[1].GetMates.assert_not_called()

    def test_component_context_drift_prevents_next_inventory_and_wrong_stamp_fails_early(self):
        with self.assertRaises(DocumentUpdateConflict):
            self.call(expected_update_stamp=8)
        self.f.components[0].GetMates.assert_not_called()
        def drift():
            self.f.components[0].GetSuppression2 = 1
            return tuple(self.returned[0])
        self.f.components[0].GetMates.side_effect = drift
        self.expect_native_failure("resolved nonvirtual")
        self.f.components[1].GetMates.assert_not_called()

    def test_cli_to_real_worker_rejects_background_without_activating_or_drifting(self):
        old = self.call()
        self.app.ActiveDoc = self.part
        issued = set(self.entry.assembly_targets.issued_ids)
        self.asm.FeatureManager.GetFeatures = mock.Mock(side_effect=AssertionError("background traversal"))

        def wire(operation, parameters, **context):
            request = dict(operation=operation, parameters=parameters,
                           **{key:context[key] for key in ("request_id", "session_id", "document_id", "expected_update_stamp")})
            with mock.patch.object(server, "DocumentRegistry", return_value=self.documents), \
                 mock.patch.object(server, "native_api_sequence") as sequence:
                responses, _, _ = worker_fixture.NativeSequenceTests().run_worker(self.app, True, execute_operation, [request, None])
            sequence.assert_not_called()
            return responses.put.call_args.args[0]

        out = io.StringIO()
        with mock.patch.object(cli, "call_daemon", side_effect=wire) as send, contextlib.redirect_stdout(out):
            code = cli.main(["--session", "mates", "--request-id", "background", "assembly", "mates", "list",
                             "--document", self.entry.document_id, "--if-update-stamp", "7", "--json"])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out.getvalue())["error"]["type"], "AssemblyNotActive")
        self.assertIs(self.app.ActiveDoc, self.part)
        self.assertFalse(self.app.CommandInProgress)
        self.assertEqual(self.entry.assembly_targets.issued_ids, issued)
        self.assertEqual(self.entry.document_id, old["document"]["document_id"])
        self.app.ActivateDoc3.assert_not_called()
        self.asm.FeatureManager.GetFeatures.assert_not_called()
        send.assert_called_once()

    def test_sdk_and_mcp_route_single_strict_complete_read(self):
        result = self.call()
        reply = dict(api_version="swcli/v1", request_id="mates-pub", success=True, duration_ms=1, result=result)
        context = dict(document_id=self.entry.document_id, expected_update_stamp=7, request_id="mates-pub")
        with mock.patch("swcli.sdk.client.call_daemon", return_value=reply) as wire:
            self.assertTrue(Client(session_id="mates").assembly.mates.list(**context).success)
            self.assertEqual(wire.call_args.args, (OPERATION, {}))
        with mock.patch.object(mcp, "call_daemon", return_value=reply) as wire:
            bridge = mcp.DaemonBridge(session_id="mates")
            response = bridge.call("execute", dict(operation=OPERATION, parameters={}, **context))
            self.assertTrue(response["success"])
            self.assertEqual(wire.call_args.args, (OPERATION, {}))
            self.assertEqual(wire.call_args.kwargs["expected_update_stamp"], 7)


if __name__ == "__main__":
    unittest.main()
