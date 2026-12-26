"""S14 portable product tests. All COM successes below are explicit mock evidence."""
from copy import deepcopy
from itertools import product
import math
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swcli import PROTOCOL_VERSION
from swcli import sweep_cut as contract
from swcli.hosts import windows_sweep_cuts as native
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result

PARAMETERS = dict(sketch_id="s-circle", path_sketch_id="s-tangen")
CONTEXT = dict(document_id="d-target", expected_update_stamp=7, lease_id="l-abcdefghjkmn")
# Synthetic enums only. Never an approved installation contract or native observation.
MOCK_CONTRACT = dict(sweep_cut_id=77, profile_option=1,
                     setters=dict(CircularProfile=False, ThinFeature=False, Direction=0),
                     readback=dict(Direction=-1, AdvancedSmoothing=True, MaintainTangency=False, TwistControlType=0, PathAlignmentType=0,
                                   FeatureScope=True, AutoSelect=False))


def xyz(x, y, z=0):
    return dict(x=x, y=y, z=z)


def geometry():
    profile = dict(ok=True, model_to_sketch_transform=[1, 0, 0, 0, 0, 1, 0, -1, 0, 0, 0, 0, 1, 0, 0, 0],
                   segments=[dict(construction=False, geometry=dict(kind="arc", complete_circle=True,
                       radius_mm=3, center_mm=xyz(0, 0)))])
    path = dict(ok=True, model_to_sketch_transform=[1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0],
                segments=[dict(construction=False, geometry=dict(kind="line", start_mm=xyz(0, 0), end_mm=xyz(0, 20))),
                          dict(construction=False, geometry=dict(kind="arc", complete_circle=False, radius_mm=30,
                              start_mm=xyz(0, 20), center_mm=xyz(30, 20), end_mm=xyz(30, 50)))])
    return profile, path, [20, 15 * math.pi]


def blocked():
    result, _ = native.create_sweep_cut_windows_with_handle(
        app=object(), document=object(), profile=object(), path=object(), expected_update_stamp=7,
        recheck_context=lambda: None)
    return dict(result, **PARAMETERS)


class SourceTests(unittest.TestCase):
    def test_exact_geometry_and_order_independent_census(self):
        profile, path, lengths = geometry()
        self.assertAlmostEqual(contract.verify_sources(profile, path, lengths)["path_length_mm"], contract.PATH_LENGTH)
        path["segments"].reverse()
        self.assertEqual(contract.verify_sources(profile, path, list(reversed(lengths)))["fixture"], contract.FIXTURE)

    def test_geometry_rejects_nonfinite_bool_huge_and_non_numeric(self):
        for invalid in (True, False, None, "3", math.nan, math.inf, 10**1000):
            with self.subTest(value=str(invalid)[:30]):
                profile, path, lengths = geometry()
                profile["segments"][0]["geometry"]["radius_mm"] = invalid
                with self.assertRaises(contract.SweepCutRejected):
                    contract.verify_sources(profile, path, lengths)

    def test_frame_and_extra_segments(self):
        for role in (0, 1):
            for mutation in ("extra", "short-transform", "scaled", "construction", "failed"):
                with self.subTest(role=role, mutation=mutation):
                    observations = list(geometry())
                    item = observations[role]
                    if mutation == "extra":
                        item["segments"].append(deepcopy(item["segments"][0]))
                    elif mutation == "short-transform":
                        item["model_to_sketch_transform"].pop()
                    elif mutation == "scaled":
                        item["model_to_sketch_transform"][12] = 2
                    elif mutation == "construction":
                        item["segments"][0]["construction"] = True
                    else:
                        item["ok"] = False
                    with self.assertRaises(contract.SweepCutRejected):
                        contract.verify_sources(*observations)

    def test_directed_chain_negative_controls(self):
        mutations = (
            ("gap", 1, "start_mm", xyz(0, 20.01)),
            ("kink", 0, "start_mm", xyz(-1, 0)),
            ("reverse-line", 0, "start_mm", xyz(0, 40)),
            ("reverse-arc", 1, "end_mm", xyz(30, -10)),
            ("other-plane", 1, "end_mm", xyz(30, 50, 1)),
            ("zero-line", 0, "end_mm", xyz(0, 0)),
            ("bad-radius", 1, "radius_mm", 3),
            ("circle", 1, "complete_circle", True),
            ("duplicate-line", 1, "kind", "line"),
        )
        for name, index, key, value in mutations:
            with self.subTest(name=name):
                profile, path, lengths = geometry()
                path["segments"][index]["geometry"][key] = value
                with self.assertRaises(contract.SweepCutRejected):
                    contract.verify_sources(profile, path, lengths)
        for factor in (0, 3, 5, -1):
            with self.subTest(arc_length_factor=factor):
                profile, path, lengths = geometry()
                lengths[1] *= factor
                with self.assertRaises(contract.SweepCutRejected):
                    contract.verify_sources(profile, path, lengths)

    def test_absolute_volumes_and_delta(self):
        self.assertAlmostEqual(contract.verify_volumes(48000, contract.AFTER_VOLUME),
                               180 * math.pi + 135 * math.pi**2)
        for before, after in ((48100, contract.AFTER_VOLUME + 100), (48000, 48000),
                              (48000, 49897), (48, 46), (True, contract.AFTER_VOLUME),
                              (48000, math.nan), (48000, math.inf)):
            with self.subTest(before=before, after=after), self.assertRaises(contract.SweepCutRejected):
                contract.verify_volumes(before, after)


class NativeTests(unittest.TestCase):
    def mock(self, name, *args, **kwargs):
        p = patch.object(native, name, *args, **kwargs)
        value = p.start()
        self.addCleanup(p.stop)
        return value

    def host(self):
        profile, path, base = [NS(GetTypeName2="ProfileFeature", GetID=lambda i=i: i + 1, Select2=Mock(return_value=True),
                                 GetSpecificFeature2=object()) for i in range(3)]
        feature = NS(GetID=lambda: 4, GetTypeName2=lambda: "SweepCut", Name="Tangent cut")
        selected = {1: profile, 4: path}
        selection = NS(GetSelectedObjectCount2=Mock(side_effect=lambda mark: 1 if mark != -1 else 0),
                       GetSelectedObject6=lambda i, mark: selected[mark])
        release = Mock()
        data = NS(AccessSelections=Mock(return_value=True), ReleaseSelectionAccess=lambda: release(), release=release,
                  Profile=profile, Path=path, IsBossFeature=False, CircularProfile=False, ThinFeature=False,
                  GetCutSweepOption=1, GetGuideCurvesCount=0, **MOCK_CONTRACT["readback"])
        feature.GetDefinition = lambda: data
        manager = NS(CreateDefinition=Mock(return_value=NS()), CreateFeature=Mock(return_value=feature))
        rebuild = Mock(return_value=True)
        document = NS(GetPathName="stock.SLDPRT", GetType=lambda: 1, IsOpenedReadOnly=lambda: False, IsOpenedViewOnly=lambda: False,
                      GetConfigurationCount=lambda: 1, SelectionManager=selection, FeatureManager=manager,
                      ClearSelection2=Mock(), EditRebuild3=lambda: rebuild())
        document.rebuild = rebuild
        # Count tracks only own selections, not an implicit clearing shortcut.
        selected_count = [0]
        profile.Select2.side_effect = lambda *args: selected_count.__setitem__(0, selected_count[0] + 1) or True
        path.Select2.side_effect = lambda *args: selected_count.__setitem__(0, selected_count[0] + 1) or True
        document.ClearSelection2.side_effect = lambda *args: selected_count.__setitem__(0, 0)
        selection.GetSelectedObjectCount2.side_effect = lambda mark: selected_count[0] if mark == -1 else 1
        self.mock("require_native_contract", return_value=deepcopy(MOCK_CONTRACT))
        state = dict(configuration="Default", update_stamp=7, modified=False, editing=False, foreground_present=True)
        self.mock("_state", side_effect=lambda *args: (dict(state), None, document))
        self.mock("_same", side_effect=lambda app, a, b: a is b)
        self.mock("_dispatch", side_effect=lambda value: value)
        self.mock("_null_dispatch", return_value=None)
        self.mock("_running_command", return_value=dict(ui_active=False))
        self.mock("_unabsorbed_profile", side_effect=lambda app, doc, source: source)
        self.mock("source_geometry", return_value=dict(fixture=contract.FIXTURE, path_length_mm=contract.PATH_LENGTH))
        body = object()
        self.mock("_bind_body", return_value=b"stock")
        self.mock("_resolve_body", return_value=body)
        data.GetFeatureScopeBodiesCount = 1
        data.FeatureScopeBodies = [body]
        self.mock("verify_box", return_value=(body, 48000.0))
        self.mock("_inventory", return_value=(body, body))
        self.mock("_configure")
        self.mock("_read", side_effect=lambda data, name: getattr(data, name))
        self.mock("before_mass", return_value=dict(volume_mm3=48000.))
        self.mock("verify_after", return_value=dict(volume_mm3=contract.AFTER_VOLUME-.225,
                  volume_delta_mm3=-.225, design_peak_mm=.00233, residual_peak_mm=.000012,
                  fitted_radius_mm=3.))
        self.mock("_diagnose_features", return_value=dict(healthy=True, truncated=False, issue_count=0, issues=[]))
        self.mock("_list_features", side_effect=lambda *args: [base, profile, path] + ([feature] if manager.CreateFeature.called else []))
        return NS(profile=profile, path=path, feature=feature, manager=manager, document=document,
                  data=data, state=state, recheck=Mock(), count=selected_count)

    def invoke(self, host):
        return native.create_sweep_cut_windows_with_handle(app=NS(GetDocumentCount=1), document=host.document,
            profile=host.profile, path=host.path, expected_update_stamp=7, recheck_context=host.recheck)

    def test_production_gate_never_touches_native_objects(self):
        self.mock("_native_amd64", return_value=False)
        app, doc, profile, path = Mock(), Mock(), Mock(), Mock()
        result, feature = native.create_sweep_cut_windows_with_handle(app=app, document=doc, profile=profile,
            path=path, expected_update_stamp=7, recheck_context=Mock())
        self.assertEqual(result["error"]["type"], "SweepCutNativeContractUnverified")
        self.assertIsNone(feature)
        self.assertFalse(any(result["mutation"].values()))
        for obj in (app, doc, profile, path):
            self.assertEqual(obj.mock_calls, [])
        validate_operation_result(contract.OPERATION, dict(result, **PARAMETERS))

    def test_no_native_selection_on_dirty_baseline(self):
        host = self.host()
        host.state["modified"] = True
        result, _ = self.invoke(host)
        self.assertFalse(any(result["mutation"].values()))
        host.profile.Select2.assert_not_called()

    def test_smoothing_requires_exact_defaults_and_typed_put(self):
        data = NS(_oleobj_=Mock(), MaintainTangency=False)
        fields = dict(native.DEFAULTS, AdvancedSmoothing=False)
        def invoke(member, locale, kind, vt, args, *values):
            name = next(k for k, v in native.READS.items() if v[0] == member)
            if kind == 4:
                self.assertEqual((member, vt, args, values), (8, (24, 0), ((11, 1),), (True,)))
                fields[name] = True
            else:
                return fields[name]
        data._oleobj_.GetIDsOfNames.side_effect = lambda name: native.READS[name][0]
        data._oleobj_.InvokeTypes.side_effect = invoke
        native._configure(data)
        self.assertTrue(fields["AdvancedSmoothing"])
        with self.assertRaises(contract.SweepCutRejected):
            native._configure(data)
        fields.update(Direction=False, AdvancedSmoothing=False)
        with self.assertRaises(contract.SweepCutRejected):
            native._configure(data)
        self.assertFalse(fields["AdvancedSmoothing"])

    def test_malformed_outlet_receipt(self):
        for key, value in (("residual_peak_mm", .000101), ("design_peak_mm", .00301),
                           ("fitted_radius_mm", 3.001), ("volume_delta_mm3", .1)):
            host = self.host()
            native.verify_after.return_value[key] = value
            result, _ = self.invoke(host)
            self.assertFalse(result["ok"])
            self.assertTrue(result["mutation"]["may_have_changed"])
            host.manager.CreateFeature.assert_called_once()

    def test_mock_transaction_success_one_create_no_merge_and_explicit_roles(self):
        host = self.host()
        result, feature = self.invoke(host)
        self.assertTrue(result["ok"], result)
        self.assertIs(feature, host.feature)
        host.profile.Select2.assert_called_once_with(False, 1)
        host.path.Select2.assert_called_once_with(True, 4)
        host.manager.CreateDefinition.assert_called_once_with(77)
        host.manager.CreateFeature.assert_called_once()
        self.assertFalse(hasattr(host.manager.CreateDefinition.return_value, "Merge"))
        host.data.release.assert_called_once()
        self.assertEqual(host.recheck.call_count, 3)
        result.update(PARAMETERS)
        result["document"] = dict(title="Part", path="", type=1, modified=True, update_stamp=8)
        result["feature"]["feature_id"] = "f-native"
        validate_operation_result(contract.OPERATION, result)

    def test_scope_mismatch_stops_before_rebuild_and_releases_access(self):
        for member, value in (("GetFeatureScopeBodiesCount", -1), ("GetFeatureScopeBodiesCount", True),
                              ("FeatureScopeBodies", []), ("FeatureScopeBodies", [None]),
                              ("FeatureScopeBodies", [object(), object()]), ("FeatureScopeBodies", [object()]),
                              ("AutoSelect", True), ("FeatureScope", False)):
            with self.subTest(member=member, value=value):
                host = self.host()
                setattr(host.data, member, value)
                result, _ = self.invoke(host)
                self.assertIn(result["error"]["type"], ("SweepCutDefinitionMismatch", "SweepCutBodyConflict"))
                self.assertTrue(result["mutation"]["may_have_changed"])
                host.data.release.assert_called_once()
                host.manager.CreateFeature.assert_called_once()
                host.document.rebuild.assert_not_called()

    def test_original_reference_must_resolve_during_access_and_after_rebuild(self):
        for stage in (0, 1):
            host = self.host()
            original = host.data.FeatureScopeBodies[0]
            native._resolve_body.side_effect = [original] * stage + [object()]
            result, _ = self.invoke(host)
            self.assertEqual(result["error"]["type"], "SweepCutBodyConflict")
            host.data.release.assert_called_once()
            host.manager.CreateFeature.assert_called_once()

    def test_asymmetric_scope_identity_rejected(self):
        host = self.host()
        original, proxy = host.data.FeatureScopeBodies[0], object()
        host.data.FeatureScopeBodies = [proxy]
        self.mock("_same", side_effect=lambda app, a, b: a is b or (a is proxy and b is original))
        result, _ = self.invoke(host)
        self.assertEqual(result["error"]["type"], "SweepCutBodyConflict")
        host.data.release.assert_called_once()
        host.document.rebuild.assert_not_called()

    def test_existing_selection_is_preserved(self):
        host = self.host()
        host.count[0] = 1
        result, _ = self.invoke(host)
        self.assertEqual(result["error"]["type"], "SelectionNotEmpty")
        host.document.ClearSelection2.assert_not_called()
        host.profile.Select2.assert_not_called()
        host.manager.CreateDefinition.assert_not_called()

    def test_stale_stamp_before_selection(self):
        host = self.host()
        host.state["update_stamp"] = 9
        result, _ = self.invoke(host)
        self.assertEqual(result["error"]["type"], "DocumentUpdateConflict")
        host.manager.CreateDefinition.assert_not_called()

    def test_lease_expiry_at_final_check_prevents_native_create(self):
        host = self.host()
        host.recheck.side_effect = [None, None, RuntimeError("lease expired")]
        result, _ = self.invoke(host)
        self.assertFalse(result["mutation"]["attempted"])
        host.manager.CreateFeature.assert_not_called()
        self.assertEqual(result["error"]["message"], "lease expired")
        self.assertEqual(host.count[0], 0)

    def test_target_swap_is_not_coordinate_identity(self):
        host = self.host()
        native._inventory.return_value = (object(), object())
        result, _ = self.invoke(host)
        self.assertEqual(result["error"]["type"], "SweepCutBodyConflict")
        host.manager.CreateDefinition.assert_not_called()

    def test_consumed_sources_reject_repeated_cut(self):
        host = self.host()
        native._unabsorbed_profile.return_value = None
        native._unabsorbed_profile.side_effect = None
        result, _ = self.invoke(host)
        self.assertEqual(result["error"]["type"], "SweepCutSourceUnavailable")
        host.manager.CreateDefinition.assert_not_called()

    def test_null_or_throwing_native_return_may_have_changed_and_no_retry(self):
        for error in (None, RuntimeError("native fault")):
            with self.subTest(error=error):
                host = self.host()
                host.manager.CreateFeature.return_value = None
                host.manager.CreateFeature.side_effect = error
                result, feature = self.invoke(host)
                self.assertIsNone(feature)
                self.assertEqual(result["mutation"], dict(attempted=True, creation_returned=False, may_have_changed=True))
                host.manager.CreateFeature.assert_called_once()
                validate_operation_result(contract.OPERATION, dict(result, **PARAMETERS))

    def test_boss_and_other_feature_types_rejected(self):
        for kind in ("Sweep", "Cut", "ICE", "Imported"):
            with self.subTest(kind=kind):
                host = self.host()
                host.feature.GetTypeName2 = lambda: kind
                result, feature = self.invoke(host)
                self.assertEqual(result["error"]["type"], "SweepCutDefinitionMismatch")
                self.assertTrue(all(result["mutation"].values()))
                self.assertIs(feature, host.feature)

    def test_definition_conflicts_release_access(self):
        for key, invalid in (("IsBossFeature", True), ("CircularProfile", True), ("ThinFeature", True),
                             ("GetCutSweepOption", 2), ("GetCutSweepOption", True), ("GetGuideCurvesCount", 1),
                             ("Direction", 0), ("Profile", object()), ("Path", object())):
            with self.subTest(key=key):
                host = self.host()
                setattr(host.data, key, invalid)
                result, _ = self.invoke(host)
                self.assertEqual(result["error"]["type"], "SweepCutDefinitionMismatch", result)
                host.data.release.assert_called_once()

    def test_first_error_and_cleanup_error_preserved(self):
        host = self.host()
        host.data.GetCutSweepOption = 2
        host.data.release.side_effect = RuntimeError("release failed")
        result, feature = self.invoke(host)
        self.assertEqual(result["error"]["type"], "SweepCutDefinitionMismatch")
        self.assertEqual(result["cleanup_errors"][0]["error"], "release failed")
        self.assertIs(feature, host.feature)
        validate_operation_result(contract.OPERATION, dict(result, **PARAMETERS))

    def test_rebuild_failure_retains_native_mutation(self):
        host = self.host()
        host.document.rebuild.return_value = False
        result, _ = self.invoke(host)
        self.assertEqual(result["error"]["type"], "ModelInvalid")
        self.assertTrue(result["mutation"]["may_have_changed"])

    def test_successful_creation_wrong_absolute_volume_refused(self):
        host = self.host()
        native.verify_after.return_value["volume_mm3"] = contract.AFTER_VOLUME + 100
        result, _ = self.invoke(host)
        self.assertEqual(result["error"]["type"], "SweepCutVolumeMismatch")
        host.manager.CreateFeature.assert_called_once()


class SurfaceTests(unittest.TestCase):
    def test_cli_schema_sdk_mcp_share_required_context(self):
        from swcli.cli import build_parser, _typed_operation
        from swcli.sdk import Client
        from swcli.mcp import DaemonBridge
        args = build_parser().parse_args(["feature", "sweep-cut", *PARAMETERS.values(), "--document", "d-target",
            "--if-update-stamp", "7", "--lease", CONTEXT["lease_id"], "--json"])
        self.assertEqual(_typed_operation(args), (contract.OPERATION, PARAMETERS, True, *CONTEXT.values()))
        spec = OPERATION_CATALOG[contract.OPERATION]
        self.assertTrue(spec.lease_guarded)
        self.assertFalse(spec.temporary_activation)
        receipt = blocked()
        self.assertFalse(receipt["ok"])
        self.assertFalse(any(receipt["mutation"].values()))
        response = dict(api_version=PROTOCOL_VERSION, request_id="s14", success=False, duration_ms=0,
                        result=receipt, error=dict(code=receipt["error"]["type"], message=receipt["error"]["message"]))
        with patch("swcli.sdk.client.call_daemon", return_value=response) as call:
            result = Client().feature.sweep_cut(**PARAMETERS, **CONTEXT, request_id="s14")
            self.assertFalse(result.ok)
            self.assertEqual(result.raw, response)
            self.assertEqual(result.result, receipt)
            self.assertEqual(call.call_args.args[:2], (contract.OPERATION, PARAMETERS))
            for key, value in CONTEXT.items():
                self.assertEqual(call.call_args.kwargs[key], value)
        with patch("swcli.mcp.call_daemon", return_value=response) as call, patch("swcli.mcp.DaemonManager") as manager:
            result = DaemonBridge().call("execute", dict(operation=contract.OPERATION, parameters=PARAMETERS,
                                                         request_id="s14", **CONTEXT))
            self.assertEqual(result, response)
            for key, value in CONTEXT.items():
                self.assertEqual(call.call_args.kwargs[key], value)
            self.assertEqual(call.call_args.args, (contract.OPERATION, PARAMETERS))
            manager.return_value.start.assert_not_called()

    def test_existing_generated_model_names_remain_available(self):
        from swcli.sdk.models import FeatureSweepResultMutation
        self.assertEqual(set(FeatureSweepResultMutation.__annotations__),
                         {"attempted", "creation_returned", "may_have_changed"})

    def test_dispatch_rejects_stale_foreign_and_wrong_lease_before_native(self):
        from swcli.daemon.operations import execute_operation
        for control in ("stale", "wrong-lease", "foreign-document", "foreign-path"):
            with self.subTest(control=control):
                documents = Mock()
                documents.describe.return_value = dict(update_stamp=7)
                if control == "stale":
                    documents.describe.return_value["update_stamp"] = 8
                elif control == "wrong-lease":
                    documents.require_lease.side_effect = RuntimeError(control)
                elif control == "foreign-document":
                    documents.resolve.side_effect = RuntimeError(control)
                else:
                    documents.resolve_sketch.side_effect = [object(), RuntimeError(control)]
                with patch("swcli.daemon.sweep_cut_operations.create_sweep_cut_windows_with_handle") as writer:
                    with self.assertRaises(Exception):
                        execute_operation(object(), contract.OPERATION, PARAMETERS, documents=documents,
                                          session_id="s14", **CONTEXT)
                    writer.assert_not_called()
                documents.temporary_activation.assert_not_called()

    def test_missing_context_and_unlock_flags_are_rejected(self):
        for key in CONTEXT:
            context = dict(CONTEXT)
            context.pop(key)
            with self.subTest(missing=key), self.assertRaises(ValueError):
                validate_operation_request(contract.OPERATION, PARAMETERS, **context)
        for extra in ("force", "native_contract", "direction", "thin", "guides", "target_body"):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                validate_operation_request(contract.OPERATION, dict(PARAMETERS, **{extra: True}), **CONTEXT)
        with self.assertRaises(ValueError):
            validate_operation_request(contract.OPERATION, PARAMETERS, **dict(CONTEXT, document_id="active"))

    def test_discovery_is_honest_and_no_worker_start(self):
        from swcli.daemon.server import WorkerManager
        with patch.object(WorkerManager, "_start_worker") as start:
            manager = WorkerManager()
            start.reset_mock()
            result = manager.capabilities(operation=contract.OPERATION)
            schema = result["operation_schemas"][contract.OPERATION]
            self.assertIn("Sampled outlet tolerance 0.003 mm", schema["description"])
            self.assertEqual(schema["x-swcli-context"], dict.fromkeys(CONTEXT, "required"))
            start.assert_not_called()

    def test_worker_finalization_never_discards_partial_mutation(self):
        from swcli.daemon.server import _preserve_profile_feature_worker_receipt
        request = dict(operation=contract.OPERATION, parameters=PARAMETERS)
        result = blocked()
        result["mutation"].update(attempted=True, creation_returned=True, may_have_changed=True)
        for poison in (math.nan, object(), "invalid"):
            with self.subTest(poison=type(poison).__name__):
                partial = dict(result, after_volume_mm3=poison)
                response = {}
                _preserve_profile_feature_worker_receipt(response, request, partial, RuntimeError("postflight fault"))
                saved = response["result"]
                self.assertEqual(saved["error"], result["error"])
                self.assertEqual(saved["mutation"], result["mutation"])
                self.assertEqual(saved["cleanup_errors"][-1]["stage"], "worker-postflight")
                validate_operation_result(contract.OPERATION, saved)

    def test_invalid_mutation_combinations_rejected(self):
        for mutation in (dict(attempted=False, creation_returned=True, may_have_changed=True),
                         dict(attempted=True, creation_returned=False, may_have_changed=False)):
            with self.subTest(mutation=mutation), self.assertRaises(OperationResultInvalid):
                validate_operation_result(contract.OPERATION, dict(blocked(), mutation=mutation))

    def test_handler_preserves_registration_retirement_and_descriptor_failures(self):
        from swcli.daemon.sweep_cut_operations import execute_sweep_cut
        documents = Mock()
        entry = NS(document=object(), entities=Mock())
        context = NS(documents=documents, entry=entry, app=object(), session_id="s14", lease_id=CONTEXT["lease_id"], expected_update_stamp=7)
        result = blocked()
        result["mutation"].update(attempted=True, creation_returned=True, may_have_changed=True)
        entry.entities.retire_scope.side_effect = RuntimeError("retirement failed")
        documents.register_feature.side_effect = RuntimeError("registration failed")
        describe = Mock(side_effect=RuntimeError("descriptor failed"))
        with patch("swcli.daemon.sweep_cut_operations.create_sweep_cut_windows_with_handle", return_value=(result, object())):
            actual = execute_sweep_cut(context, PARAMETERS, describe=describe)
        self.assertEqual(actual["error"], result["error"])
        self.assertEqual([row["stage"] for row in actual["cleanup_errors"]],
                         ["retire-entity-scope", "register-created-feature", "describe-document"])
        self.assertTrue(all(actual["mutation"].values()))
        validate_operation_result(contract.OPERATION, actual)


class BoxTests(unittest.TestCase):
    def box(self):
        vertices = {bits: NS(GetPoint=lambda bits=bits: [((contract.MINIMUM, contract.MAXIMUM)[b][axis]) / 1000
                                                          for axis, b in enumerate(bits)])
                    for bits in product((0, 1), repeat=3)}
        edges = []
        for a in vertices:
            for b in vertices:
                if a < b and sum(x != y for x, y in zip(a, b)) == 1:
                    edges.append(NS(GetStartVertex=vertices[a], GetEndVertex=vertices[b], GetCurve=NS(IsLine=True)))
        faces = []
        for axis in range(3):
            for side in (0, 1):
                normal, origin = [0, 0, 0], [0, 0, 0]
                normal[axis] = -1 if side == 0 else 1
                origin[axis] = (contract.MINIMUM, contract.MAXIMUM)[side][axis] / 1000
                faces.append(NS(GetSurface=NS(IsPlane=True, PlaneParams=normal + origin), Normal=normal, FaceInSurfaceSense=False))
        body = NS(GetFaces=faces, GetEdges=edges,
                  GetMassProperties=lambda density: [0, 0, 0, 48000 / 1e9, 1, 1, 0, 0, 0, 0, 0, 0])
        doc = NS(GetBodies2=Mock(return_value=[body]))
        return body, doc

    def test_exact_brep_and_native_m3_conversion(self):
        body, doc = self.box()
        with patch.object(native, "_dispatch", side_effect=lambda x: x), patch.object(native, "_same", side_effect=lambda app, a, b: a is b):
            target, volume = native.verify_box(None, doc)
        self.assertIs(target, body)
        self.assertAlmostEqual(volume, 48000)
        self.assertEqual(doc.GetBodies2.call_args_list[0].args, (-1, False))

    def test_hidden_extra_and_sheet_body_rejected(self):
        for inventory in (([], []), ([object(), object()], [object()]), ([object()], [])):
            body, doc = self.box()
            doc.GetBodies2.side_effect = inventory
            with self.subTest(inventory=inventory), self.assertRaises(contract.SweepCutRejected):
                native.verify_box(None, doc)

    def test_bbox_only_impostors_and_duplicate_edges_rejected(self):
        for mutation in ("curved", "wrong-plane", "diagonal", "duplicate", "extra-face", "volume"):
            body, doc = self.box()
            if mutation == "curved":
                body.GetFaces[0].GetSurface.IsPlane = False
            elif mutation == "wrong-plane":
                body.GetFaces[0].GetSurface.PlaneParams[3] += 0.001
            elif mutation == "diagonal":
                body.GetEdges[0].GetEndVertex = NS(GetPoint=[0.03, 0.06, 0.01])
            elif mutation == "duplicate":
                body.GetEdges[1] = body.GetEdges[0]
            elif mutation == "extra-face":
                body.GetFaces.append(body.GetFaces[0])
            else:
                body.GetMassProperties = lambda density: [0, 0, 0, 48100 / 1e9, 1, 1, 0, 0, 0, 0, 0, 0]
            with self.subTest(mutation=mutation), patch.object(native, "_dispatch", side_effect=lambda x: x), \
                    patch.object(native, "_same", side_effect=lambda app, a, b: a is b), self.assertRaises(contract.SweepCutRejected):
                native.verify_box(None, doc)


if __name__ == "__main__":
    unittest.main()
