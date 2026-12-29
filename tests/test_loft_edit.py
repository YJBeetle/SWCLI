"""Native object doubles exercise the real leased daemon, SDK, CLI and MCP."""
import json
from copy import deepcopy
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch

from swcli.cli import build_parser, _typed_operation
from swcli.daemon.operations import execute_operation
from swcli.hosts import windows_loft_edit as native
from swcli.hosts.windows_loft_edit import _pierce as original_pierce
from swcli.loft_edit import OP
from swcli.mcp import DaemonBridge
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client
from swcli.sdk.runtime import ProtocolError
from test_multibody_references import MultibodyFixture
import test_loft_target


class LoftEditFixture(MultibodyFixture):
    access = test_loft_target.LoftTargetTests.access
    release = test_loft_target.LoftTargetTests.release

    def setUp(self):
        super().setUp()
        self.app.ActiveDoc = self.doc
        self.scope_body, self.other = self.bodies
        for body in self.bodies:
            body._oleobj_ = object()
            body.GetMassProperties = lambda density: [0, 0, 0, 2e-6, 1e-3]
        self.stamp = 12
        self.doc.GetUpdateStamp = lambda: self.stamp
        self.doc.IsOpenedViewOnly = self.doc.IsOpenedReadOnly = False
        self.doc.GetSaveFlag = lambda: self.stamp >= 14
        self.doc.SelectionManager = Obj(GetSelectedObjectCount2=lambda mark: 0)
        self.plan = dict(configuration="Default", feature_name="Cut", feature_index=6,
                         target_reference=self.call("entity.reference-snapshot")["reference"], target_body_index=0,
                         intent="replace-guides", profiles=["P3", "P4"], guides=["G", "H"],
                         expected_scope="explicit", replacement=["G", "K"])
        self.ctx = dict(document_id=self.entry.document_id, expected_update_stamp=12,
                        lease_id=self.registry.active_lease(self.entry)["lease_id"])
        self.bodies.reverse()
        self.profiles = [Obj(_oleobj_=object(), Name=n, GetTypeName2="ProfileFeature") for n in ("P3","P4","P5")]
        self.guides = [Obj(_oleobj_=object(), Name=n, GetTypeName2="3DProfileFeature") for n in "GHK"]
        for f in self.guides + self.profiles:
            f.GetOwnerFeature = None
        self.passive = Obj(FeatureScope=True, AutoSelect=False, GetFeatureScopeBodiesCount=-1)
        self.data = Obj(FeatureScope=True, AutoSelect=False, GetFeatureScopeBodiesCount=1,
                        FeatureScopeBodies=[self.scope_body], GetProfileCount=2, GetGuideCurvesCount=2,
                        Profiles=self.profiles[:2], GuideCurves=self.guides[:2],
                        AccessSelections=Mock(side_effect=self.access),
                        ReleaseSelectionAccess=Mock(spec=lambda: None, side_effect=self.release))
        self.cut = Obj(Name="Cut", GetTypeName2="BlendCut", ModifyDefinition=Mock(side_effect=self.commit),
                       GetDefinition=Mock(spec=lambda: None, side_effect=[self.passive, self.data]*2))
        self.cut.GetFaceCount = 1
        self.cut.GetFaces = [Obj(_oleobj_=object(), GetBody=lambda: self.scope_body)]
        self.doc.FeatureByName = {f.Name:f for f in [*self.guides, *self.profiles, self.cut]}.get
        self.doc.ForceRebuild3 = Mock(return_value=True)
        self.start_patch("windows_parametric_edits.diagnose_active_windows_document", side_effect=self.report)
        self.start_patch("windows_loft_edit._null_dispatch", return_value=None)
        self.start_patch("windows_loft_edit._array", side_effect=list)
        self.start_patch("windows_loft_edit._section", return_value=None)
        self.pierce = self.start_patch("windows_loft_edit._pierce", side_effect=lambda app, feature, eq, sections:
                                      [[ord(feature.Name), k, 0] for k in range(len(sections))])

    def report(self, **kwargs):
        result = test_loft_target.LoftTargetTests.report(self)
        result["diagnostics"].update(healthy=True, issue_count=0, issues=[])
        features = result["parametric"]["features"]
        for g in ("H", "K"):
            features.append(dict(features[0], name=g, index=len(features)))
        features.append(features.pop(1))
        for index, feature in enumerate(features):
            feature["index"] = index
        return result

    def commit(self, data, doc, part):
        self.assertIs(data, self.data)
        self.stamp += 1
        self.data.GetFeatureScopeBodiesCount = 1
        return True

    def run_edit(self):
        result = execute_operation(self.app, OP, self.plan, documents=self.registry, session_id="writer", **self.ctx)
        validate_operation_result(OP, result)
        return result

    def prepare_resize(self, old, new):
        handles = {g.Name: g for g in self.guides}
        self.plan.update(guides=list(old), replacement=list(new))
        validate_operation_request(OP, self.plan, **self.ctx)
        self.data.GuideCurves = [handles[n] for n in old]
        self.data.GetGuideCurvesCount = lambda: len(self.data.GuideCurves)


class LoftEditTests(LoftEditFixture):
    def test_replacements_and_clients(self):
        self.check_replacements_and_clients()

    def test_insert_guide_between_retained_guides(self):
        self.prepare_resize("GH", "GKH")
        self.check_replacements_and_clients()

    def test_remove_nonadjacent_guides_without_deleting_sketches(self):
        self.prepare_resize("GHK", "H")
        self.check_replacements_and_clients()

    def test_retained_guide_drifts_before_access(self):
        self.prepare_resize("GHK", "GK")
        self.pierce.side_effect = [[[x, i, 0] for i in range(2)] for x in (1, 2, 3, 1, 4)]
        result = self.run_edit()
        self.assertIn("retained guide", result["error"]["message"])
        self.assertFalse(result["attempted"])
        self.data.AccessSelections.assert_not_called()
        self.cut.ModifyDefinition.assert_not_called()

    def test_wrong_native_guide_count_after_commit(self):
        self.prepare_resize("GH", "GKH")
        self.data.GetGuideCurvesCount = 2
        result = self.run_edit()
        self.assertFalse(result["ok"])
        self.assertTrue(result["loft_edit"]["committed"])
        self.assertIn("definition counts", result["error"]["message"])
        self.cut.ModifyDefinition.assert_called_once()
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_detached_guide_changed_after_commit(self):
        self.prepare_resize("GHK", "GK")
        lookup = self.doc.FeatureByName
        replacement = Obj(Name="H", GetTypeName2="3DProfileFeature", _oleobj_=object())
        self.doc.FeatureByName = lambda n: replacement if n == "H" and self.stamp >= 14 else lookup(n)
        result = self.run_edit()
        self.assertFalse(result["ok"])
        self.assertIn("detached guide", result["error"]["message"])
        self.assertTrue(result["loft_edit"]["committed"])
        self.cut.ModifyDefinition.assert_called_once()

    def test_resize_invalid_request(self):
        for changes in (dict(replacement=[]), dict(replacement=["H", "K", "G"]),
                        dict(guides=["G", "H", "K"], replacement=["K", "H"]),
                        dict(replacement=["G", "X", "Y"]), dict(replacement=["H", "H", "K"]),
                        dict(intent="replace-profiles", replacement=["P3", "P4", "P5"])):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_operation_request(OP, dict(self.plan, **changes), **self.ctx)

    def test_resize_forged_retained_intersections(self):
        self.prepare_resize("GHK", "GK")
        result = self.run_edit()
        self.assertTrue(result["ok"], result)
        result["loft_edit"]["intersections_after_mm"][1][0][0] += 1
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, result)

    def check_replacements_and_clients(self):
        result = self.run_edit()
        self.assertTrue(result["ok"], result)
        self.cut.ModifyDefinition.assert_called_once()
        self.data.ReleaseSelectionAccess.assert_called_once()
        self.assertEqual(result["loft_edit"]["after"]["guides"], self.plan["replacement"])
        command = ["document", "edit-loft", "--document", self.ctx["document_id"], "--if-update-stamp", "12",
                   "--lease", self.ctx["lease_id"], "--plan", json.dumps(self.plan)]
        self.assertEqual(_typed_operation(build_parser().parse_args(command)),
                         (OP, self.plan, False, *self.ctx.values()))
        reply = dict(api_version="swcli/v1", success=True, request_id="id", duration_ms=1, result=result)
        with patch("swcli.sdk.client.call_daemon", return_value=reply):
            client = Client(session_id="writer")
            client.document.edit_loft(**self.plan, **self.ctx, request_id="id").require_result()
            bad = dict(self.plan, replacement=["K"] if len(self.plan["guides"]) == 3 else ["K", "H"])
            with self.assertRaises(ProtocolError):
                client.document.edit_loft(**bad, **self.ctx, request_id="id")
        with patch("swcli.mcp.call_daemon", return_value=reply):
            request = dict(operation=OP, parameters=self.plan, request_id="id", **self.ctx)
            bridge = DaemonBridge(session_id="writer")
            self.assertTrue(bridge.call("execute", request)["success"])
            self.assertFalse(bridge.call("execute", dict(request, parameters=bad))["success"])
        for key, value in (("committed", False), ("released", False), ("controls_verified", False)):
            bad = deepcopy(result)
            bad["loft_edit"][key] = value
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, bad)

    def test_profile_replacement(self):
        self.plan.update(intent="replace-profiles", replacement=["P3", "P5"])
        result = self.run_edit()
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.data.Profiles[-1].Name, "P5")

    def test_repair_only_explicit_body(self):
        self.data.GetFeatureScopeBodiesCount = 0
        self.data.FeatureScopeBodies = []
        self.plan.pop("replacement")
        self.plan.update(expected_scope="empty", intent="repair-explicit")
        result = self.run_edit()
        self.assertTrue(result["ok"], result)
        self.assertIs(self.data.FeatureScopeBodies[0], self.scope_body)
        self.assertEqual(result["loft_edit"]["before"]["accessed"]["body_count"], 0)
        self.assertEqual(result["loft_edit"]["after"]["accessed"]["body_count"], 1)

    def test_preflight_rejections(self):
        for change in (dict(replacement=["K","K"]), dict(replacement=["K"]), dict(replacement=["P3","H"]),
                       dict(replacement=["G","H"]), dict(guides=["H","h"]), dict(expected_scope="automatic"),
                       dict(intent="check")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_operation_request(OP, dict(self.plan, **change), **self.ctx)
        plan = dict(self.plan, intent="repair-auto")
        del plan["replacement"]
        with self.assertRaisesRegex(ValueError, "sole|one solid"):
            validate_operation_request(OP, plan, **self.ctx)
        with self.assertRaisesRegex(ValueError, "stale"):
            validate_operation_request(OP, self.plan, **dict(self.ctx, expected_update_stamp=11))

    def test_wrong_target_stops_and_releases(self):
        self.plan.update(target_body_index=1)
        result = self.run_edit()
        self.assertFalse(result["ok"])
        self.assertIn("scoped body", result["error"]["message"])
        self.data.ReleaseSelectionAccess.assert_called_once()
        self.cut.ModifyDefinition.assert_not_called()

    def test_coincident_stops_before_access(self):
        self.pierce.side_effect = None
        self.pierce.return_value = [[0, 0, 0]]*2
        self.assertFalse(self.run_edit()["attempted"])
        self.data.AccessSelections.assert_not_called()

    def test_unknown_commit_never_retries(self):
        self.cut.ModifyDefinition.side_effect = RuntimeError("uncertain")
        result = self.run_edit()
        self.assertFalse(result["ok"])
        self.assertTrue(result["loft_edit"]["commit_attempted"])
        self.assertFalse(result["loft_edit"]["committed"])
        self.cut.ModifyDefinition.assert_called_once()
        self.data.ReleaseSelectionAccess.assert_not_called()
        self.doc.ForceRebuild3.assert_not_called()

    def test_postflight_wrong_scope_does_not_retry(self):
        def rebuild(top):
            self.data.FeatureScopeBodies = [self.other]
            return True
        self.doc.ForceRebuild3.side_effect = rebuild
        result = self.run_edit()
        self.assertFalse(result["ok"])
        self.assertTrue(result["loft_edit"]["committed"])
        self.cut.ModifyDefinition.assert_called_once()
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_native_members_not_infinite_lines(self):
        row = dict(kind="line", start_mm=dict(x=0,y=0,z=0), end_mm=dict(x=1,y=1,z=0))
        self.assertTrue(native._on_member([.5,.5], row))
        self.assertFalse(native._on_member([2,2], row))

    def test_read_only_check_never_modifies(self):
        self.doc.GetSaveFlag = lambda: False
        self.doc.IsOpenedReadOnly = True
        self.plan.pop("replacement")
        self.plan.update(intent="check")
        result = self.run_edit()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["loft_edit"]["stamp_after"], 14)
        self.cut.ModifyDefinition.assert_not_called()
        self.doc.ForceRebuild3.assert_not_called()

    def test_first_error_and_release_error_both_retained(self):
        self.plan["target_body_index"] = 1
        self.data.ReleaseSelectionAccess.side_effect = ValueError("release failed")
        result = self.run_edit()
        self.assertIn("scoped body", result["error"]["message"])
        self.assertIn("release failed", result["cleanup_errors"][0])
        self.assertFalse(result["loft_edit"]["released"])
        self.assertTrue(result["may_have_changed"])
        self.cut.ModifyDefinition.assert_not_called()

    def test_control_mass_drift_rejected_after_commit(self):
        def rebuild(top):
            self.other.GetMassProperties = lambda density: [0, 0, 0, 1e-6, 1e-3]
            return True
        self.doc.ForceRebuild3.side_effect = rebuild
        result = self.run_edit()
        self.assertFalse(result["ok"])
        self.assertIn("protected solid", result["error"]["message"])
        self.assertTrue(result["loft_edit"]["committed"])

    def test_cut_faces_must_stay_on_target(self):
        self.cut.GetFaces[0].GetBody = lambda: self.other
        result = self.run_edit()
        self.assertFalse(result["ok"])
        self.assertIn("rebuilt cut face[0] belongs to [1]", result["error"]["message"])

    def test_postflight_guide_reordering_refused(self):
        def rebuild(top):
            self.data.GuideCurves.reverse()
            return True
        self.doc.ForceRebuild3.side_effect = rebuild
        result = self.run_edit()
        self.assertFalse(result["ok"])
        self.assertIn("order differs", result["error"]["message"])
        self.cut.ModifyDefinition.assert_called_once()

    def test_auto_repair_refused_before_selection_even_on_single_body(self):
        self.disabled_single()
        self.plan["intent"] = "repair-auto"
        with patch("swcli.hosts.windows_parametric_edits.diagnose_active_windows_document") as inspect:
            for expected in ("disabled", "explicit", "empty"):
                self.plan["expected_scope"] = expected
                result = self.run_edit()
                self.assertEqual(result["error"]["type"], "LoftAutoSelectUnverified")
                self.assertIn("AutoSelect=false", result["error"]["message"])
                self.assertEqual(result["loft_edit"]["intent"], "repair-auto")
                self.assertFalse(result["ok"] or result["attempted"] or result["may_have_changed"])
                self.assertEqual(result["completed"], [])
                self.assertEqual(result["document"]["update_stamp"], 12)
                self.assertFalse(result["document"]["modified"])
                for key in ("setter_attempted", "commit_attempted", "committed"):
                    self.assertIs(result["loft_edit"][key], False)
            inspect.assert_not_called()
        self.cut.GetDefinition.assert_not_called()
        self.data.AccessSelections.assert_not_called()
        self.cut.ModifyDefinition.assert_not_called()
        self.doc.ForceRebuild3.assert_not_called()
        for changed in (dict(attempted=True, may_have_changed=True), dict(completed=["AccessSelections"]),
                        dict(loft_edit=dict(result["loft_edit"], intent="repair-explicit")),
                        dict(loft_edit=dict(result["loft_edit"], released=True))):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, dict(result, **changed))

    def test_auto_refusal_cross_client_correlation(self):
        from swcli.cli import _typed_payload
        self.disabled_single()
        self.plan["intent"] = "repair-auto"
        result = self.run_edit()
        reply = dict(api_version="swcli/v1", success=False, request_id="id", duration_ms=1, result=result,
                     error=dict(code=result["error"]["type"], message=result["error"]["message"]))
        command = ["document", "edit-loft", "--document", self.ctx["document_id"], "--if-update-stamp", "12",
                   "--lease", self.ctx["lease_id"], "--plan", json.dumps(self.plan)]
        self.assertEqual(_typed_operation(build_parser().parse_args(command)),
                         (OP, self.plan, False, *self.ctx.values()))
        self.assertEqual(_typed_payload(OP, reply), dict(result, request_id="id"))
        with patch("swcli.sdk.client.call_daemon", return_value=reply):
            client = Client(session_id="writer")
            response = client.document.edit_loft(**self.plan, **self.ctx, request_id="id")
            self.assertFalse(response.success)
            self.assertEqual(response.result, result)
            with self.assertRaises(ProtocolError):
                client.document.edit_loft(**dict(self.plan, intent="repair-explicit"), **self.ctx, request_id="id")
        with patch("swcli.mcp.call_daemon", return_value=reply):
            request = dict(operation=OP, parameters=self.plan, request_id="id", **self.ctx)
            bridge = DaemonBridge(session_id="writer")
            self.assertEqual(bridge.call("execute", request)["result"], result)

    def test_automatic_scope_check_remains_read_only(self):
        self.disabled_single()
        self.doc.GetSaveFlag = lambda: False
        self.doc.IsOpenedReadOnly = True
        self.data.FeatureScope = self.data.AutoSelect = True
        self.passive.FeatureScope = self.passive.AutoSelect = True
        self.plan.update(intent="check", expected_scope="automatic")
        result = self.run_edit()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["loft_edit"]["after"]["scope"], "automatic")
        self.data.ReleaseSelectionAccess.assert_called_once()
        self.cut.ModifyDefinition.assert_not_called()
        self.doc.ForceRebuild3.assert_not_called()

    def disabled_single(self):
        self.bodies.remove(self.other)
        for k in ("target_reference", "target_body_index", "replacement"):
            self.plan.pop(k)
        self.plan.update(intent="repair-explicit", expected_scope="disabled")
        self.passive.FeatureScope = self.data.FeatureScope = False
        self.data.GetFeatureScopeBodiesCount = 0

    def test_disabled_single_explicit_reread(self):
        self.disabled_single()
        result = self.run_edit()
        self.assertTrue(result["ok"], result)
        proof = result["loft_edit"]
        self.assertEqual(proof["before"]["scope"], "disabled")
        self.assertEqual(proof["after"]["scope"], "explicit")
        fake = deepcopy(result)
        fake["loft_edit"]["intent"] = "repair-auto"
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, fake)
        self.assertEqual([item["direct"] for item in proof["target_identity"]], [[0], [0]])
        self.cut.ModifyDefinition.assert_called_once()
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_unexpected_auto_after_explicit_fails_after_commit(self):
        self.disabled_single()
        def normalize(top):
            self.data.AutoSelect = True
            return True
        self.doc.ForceRebuild3.side_effect = normalize
        result = self.run_edit()
        self.assertFalse(result["ok"])
        self.assertEqual(result["loft_edit"]["after"]["scope"], "automatic")
        self.assertIn("expected explicit, got automatic", result["error"]["message"])
        self.assertTrue(result["loft_edit"]["committed"])
        self.cut.ModifyDefinition.assert_called_once()
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_single_explicit_stale_identity_after_rebuild_stops(self):
        self.disabled_single()
        def renew(top):
            self._renew_target(resolve=False)
            self.bodies.remove(self.other)
            return True
        self.doc.ForceRebuild3.side_effect = renew
        result = self.run_edit()
        self.assertFalse(result["ok"])
        self.assertIn("incomplete solid binding direct=[-1], resolved=[-1]", str(result["error"]))
        self.assertEqual(result["loft_edit"]["sole_reference_phases"], ["initial"])
        self.assertTrue(result["loft_edit"]["committed"])
        self.cut.ModifyDefinition.assert_called_once()
        self.data.AccessSelections.assert_called_once()

    def test_single_without_reference_never_reports_resolved_mismatch(self):
        self.bodies.remove(self.other)
        with self.assertRaisesRegex(ValueError, "resolved=not-attempted"):
            native.bind_after_cut(self.app, self.doc, self.cut, [self.other], 0, None, "rebuilt", {})

    def test_single_explicit_persistent_rebind_both_phases(self):
        self.disabled_single()
        def renew(top):
            self._renew_target()
            self.bodies.remove(self.other)
            return True
        self.doc.ForceRebuild3.side_effect = renew
        self.compare_resolution.reset_mock()
        result = self.run_edit()
        self.assertTrue(result["ok"], result)
        proof = result["loft_edit"]
        self.assertEqual(proof["sole_reference_phases"], ["initial", "rebuilt", "released"])
        self.assertEqual([row["direct"] for row in proof["target_identity"]], [[-1], [-1]])
        self.assertEqual([row["order"] for row in proof["target_identity"]], [[0], [0]])
        self.assertEqual(self.compare_resolution.call_count, 2)
        for phases in ([], ["initial"], ["initial", "released", "rebuilt"]):
            bad = deepcopy(result)
            if phases:
                bad["loft_edit"]["sole_reference_phases"] = phases
            else:
                del bad["loft_edit"]["sole_reference_phases"]
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, bad)

    def test_single_explicit_missing_original_reverse_identity_stops_before_write(self):
        self.disabled_single()
        alias = Obj()
        self.resolution.side_effect = lambda ext, token: (alias, 0)
        self.app.IsSame = lambda a, b: int(a is b or a is self.scope_body and b is alias)
        result = self.run_edit()
        self.assertFalse(result["ok"])
        self.assertIn("initial resolved", str(result["error"]))
        self.data.AccessSelections.assert_not_called()
        self.cut.ModifyDefinition.assert_not_called()

    def test_single_explicit_direct_match_cannot_override_release_reference_failure(self):
        self.disabled_single()
        self.compare_resolution.side_effect = [(self.scope_body, 0), (self.scope_body, 1)]
        result = self.run_edit()
        self.assertFalse(result["ok"])
        self.assertIn("released direct=[0]", str(result["error"]))
        self.assertEqual(result["loft_edit"]["sole_reference_phases"], ["initial", "rebuilt"])
        self.assertTrue(result["loft_edit"]["released"])
        self.cut.ModifyDefinition.assert_called_once()

    def test_single_explicit_rejects_added_body_after_rebuild(self):
        self.disabled_single()
        def enlarge(top):
            self.bodies.append(self.other)
            return True
        self.doc.ForceRebuild3.side_effect = enlarge
        result = self.run_edit()
        self.assertFalse(result["ok"])
        self.assertIn("rebuilt solids", str(result["error"]))
        self.data.AccessSelections.assert_called_once()

    def test_single_explicit_rejects_foreign_cut_face(self):
        self.disabled_single()
        self.cut.GetFaces[0].GetBody = lambda: self.other
        result = self.run_edit()
        self.assertFalse(result["ok"])
        self.assertIn("cut face[0]", str(result["error"]))
        self.data.AccessSelections.assert_called_once()

    def renewed_single(self, intent):
        if intent == "repair-explicit":
            self.disabled_single()
            self.plan.update(intent=intent)
        else:
            self.bodies.remove(self.other)
            for k in ("target_reference", "target_body_index"):
                self.plan.pop(k)
            if intent == "replace-profiles":
                self.plan.update(intent=intent, replacement=["P3", "P5"])
        def renew(top):
            self._renew_target()
            self.bodies.remove(self.other)
            if intent == "repair-explicit":
                self.bodies[0].GetMassProperties = self.scope_body.GetMassProperties
            return True
        self.doc.ForceRebuild3.side_effect = renew
        result = self.run_edit()
        self.assertTrue(result["ok"], result)
        proof = result["loft_edit"]
        self.assertEqual(proof["sole_reference_phases"], ["initial", "rebuilt", "released"])
        self.assertEqual(proof["after"]["scope"], "explicit")
        self.assertEqual([row["direct"] for row in proof["target_identity"]], [[-1], [-1]])
        self.assertEqual([row["order"] for row in proof["target_identity"]], [[0], [0]])
        self.cut.ModifyDefinition.assert_called_once()
        old = deepcopy(result)
        del old["loft_edit"]["sole_reference_phases"]
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, old)
        for row in old["loft_edit"]["target_identity"]:
            row["direct"] = [0]
        validate_operation_result(OP, old)
        return result

    def test_single_profile_rebind(self):
        self.renewed_single("replace-profiles")

    def test_single_guide_rebind(self):
        self.renewed_single("replace-guides")

    def test_single_explicit_rebind_and_independent_experiment(self):
        from scripts.ci.verify_loftedit_130 import make_plan, verify_single
        seed = dict(mode="repair-auto", starting_scope="disabled", profiles=["A","B","C"], guides=["G","H"])
        original = deepcopy(seed)
        fields = make_plan(seed, False, explicit=True)
        self.assertEqual(seed, original)
        self.assertEqual(fields["intent"], "repair-explicit")
        self.assertEqual(fields["expected_scope"], "disabled")
        self.assertEqual(make_plan(seed, False)["intent"], "repair-auto")
        with self.assertRaises(ValueError):
            make_plan(seed, True, explicit=True)
        with self.assertRaises(ValueError):
            make_plan(dict(seed, starting_scope="empty"), False, explicit=True)
        reply = self.renewed_single("repair-explicit")
        proof = reply["loft_edit"]
        proof["cut_face_count"] = 4
        for phase in ("before", "after"):
            proof[phase].update(profiles=seed["profiles"], guides=seed["guides"])
            proof["intersections_"+phase+"_mm"] = [[[x,y,0] for y in range(3)] for x in range(2)]
        with self.assertRaises(ValueError):
            verify_single(seed, reply, False)
        verify_single(seed, reply, False, explicit=True)
        fields = make_plan(seed, True, explicit=True)
        self.assertEqual((fields["intent"], fields["expected_scope"]), ("check", "explicit"))
        with self.assertRaises(ValueError):
            make_plan(seed, True)
        proof.pop("sole_reference_phases")
        proof.update(intent="check", committed=False, setter_attempted=False, before=proof["after"])
        verify_single(seed, reply, True, explicit=True)
        proof["after"]["accessed"]["auto_select"] = True
        with self.assertRaises(ValueError):
            verify_single(seed, reply, True, explicit=True)

    def test_explicit_binding_is_same_clean_document(self):
        from scripts.ci.verify_loftedit_130 import verify_binding
        doc = dict(document_id="d", path="edited.SLDPRT", title="edited", type=1, modified=False,
                   update_stamp=10, active=True, current=True)
        opened = dict(document=doc, session_id="s")
        verify_binding(opened, opened, 10, False)
        for change in (dict(path="elsewhere"), dict(document_id="B"), dict(modified=True),
                       dict(update_stamp=11), dict(active=False)):
            with self.assertRaises(ValueError):
                verify_binding(dict(opened, document=dict(doc, **change)), opened, 10, False)
        with self.assertRaises(ValueError):
            verify_binding(dict(opened, session_id="other"), opened, 10, False)

    def test_single_fixture_plan_and_reopen(self):
        from scripts.ci.verify_loftedit_130 import make_plan, verify_single
        from scripts.ci.direct_loftedit_130 import single_scope
        self.disabled_single()
        seed = dict(mode="repair-auto", starting_scope="disabled", profiles=["A","B","C"], guides=["G","H"])
        for reader in (False, True):
            fields = make_plan(seed, reader)
            self.assertEqual(set(fields), {"intent", "expected_scope", "profiles", "guides"})
            self.assertEqual(fields["intent"], "check" if reader else "repair-auto")
            self.assertEqual(fields["expected_scope"], "automatic" if reader else "disabled")
            validate_operation_request(OP, dict(self.plan, **fields), **self.ctx)
        raw = dict(explicit=False, auto_select=False, body_count=0)
        self.assertEqual(single_scope(self.app, self.doc, self.data, self.scope_body, raw), "disabled")
        with self.assertRaisesRegex(ValueError, "rollback body changed"):
            single_scope(self.app, self.doc, self.data, self.other, raw)
        reply = self.run_edit()
        proof = reply["loft_edit"]
        proof["cut_face_count"] = 4
        for phase in ("before", "after"):
            proof[phase].update(profiles=seed["profiles"], guides=seed["guides"])
            proof["intersections_"+phase+"_mm"] = [[[x,y,0] for y in range(3)] for x in range(2)]
        # Exercise the historical automatic-mode reader against synthetic
        # evidence only. A successful explicit write cannot substitute for it.
        with self.assertRaises(ValueError):
            verify_single(seed, reply, False)
        proof.update(intent="repair-auto")
        proof["after"].update(scope="automatic")
        proof["after"]["accessed"].update(auto_select=True)
        proof["after"]["passive"].update(auto_select=True)
        verify_single(seed, reply, False)
        proof.pop("sole_reference_phases")
        proof.update(intent="check", committed=False, setter_attempted=False, before=proof["after"])
        verify_single(seed, reply, True)
        changed = deepcopy(reply)
        changed["loft_edit"]["intersections_after_mm"][1][2][0] += .01
        with self.assertRaisesRegex(ValueError, "geometry"):
            verify_single(seed, changed, True)
        changed = deepcopy(reply)
        changed["loft_edit"]["after"]["accessed"]["body_count"] = 0
        with self.assertRaisesRegex(ValueError, "reopened active scope"):
            verify_single(seed, changed, True)

    def test_guide_must_cross_polygon_on_bounded_segment(self):
        section = (None, [(1.,0.,0.), (0.,1.,0.), (0.,0.,1.)], [0.,0.,0.],
                   [dict(kind="line", start_mm=dict(x=0,y=0,z=0), end_mm=dict(x=2,y=0,z=0))])
        equation = dict(endpoints_m=[[.001,0.,0.],[.003,0.,0.]])
        curve = Obj(Evaluate2=lambda u, n: equation["endpoints_m"][int(u)])
        # Test patching operates at the function's original native boundary.
        with patch.object(native, "_native_guide", return_value=(None, curve, 0., 1.)), patch.object(
                native, "_intersect", side_effect=[(p,i) for i,p in enumerate(equation["endpoints_m"])]):
            with self.assertRaisesRegex(ValueError, "does not pierce"):
                original_pierce(None, None, equation, [section]*2)

    def test_sdk_fixture_plans(self):
        from scripts.ci.verify_loftedit_130 import make_plan, target_index
        for kind in ("profiles", "guides", "repair"):
            seed = dict(mode=kind, profiles=["甲","乙","丙"], guides=["一","二"])
            if kind != "repair":
                seed[kind].append("备用")
            write, read = make_plan(seed, False), make_plan(seed, True)
            for fields in (write, read):
                plan = {k:self.plan[k] for k in ("feature_name", "feature_index", "configuration",
                                                "target_reference", "target_body_index")}
                validate_operation_request(OP, dict(plan, **fields), **self.ctx)
            self.assertEqual(read["intent"], "check")
            if kind != "repair":
                self.assertEqual(read[kind], write["replacement"])
        def body(x, r):
            c = dict(radius_mm=r, axis_point_mm=[x,0.,0.], axis_direction=[0.,1.,0.])
            return dict(faces=[dict(surface_kind="cylinder", surface_geometry=dict(cylinder=c))])
        self.assertEqual(target_index([body(30,2),body(0,5)]), 1)
        with self.assertRaises(ValueError):
            target_index([body(30,2),body(30,2)])

    def _commit_selection(self, selected, *, owned=True, visible=False, documents=1, active=False,
                          change=False, returned=1, kind=22, mark=0):
        from swcli.hosts.windows_open_modes import open_modes_host_scope
        self.app.Visible = visible
        self.app.GetDocumentCount = lambda: documents
        current = []
        observed = []

        def get(index, mark):
            observed.append(index)
            if change and len(observed) > len(current):
                return self.other
            return current[index-1]

        self.doc.SelectionManager = Obj(GetSelectedObjectCount2=lambda mark: len(current),
                                        GetSelectedObjectType3=lambda idx, scope: kind,
                                        GetSelectedObjectMark=lambda idx: mark, GetSelectedObject6=get)

        def commit(*args):
            self.commit(*args)
            self.stamp += 2
            current.extend(selected)
            if active:
                self.doc.SketchManager.ActiveSketch = self.other
            return True

        self.cut.ModifyDefinition.side_effect = commit

        def deselect(manager):
            self.assertIs(manager, self.doc.SelectionManager)
            if returned:
                current.pop(0)
            return returned

        with open_modes_host_scope(owned), patch("swcli.hosts.windows_loft_selection._deselect_first",
                                                 side_effect=deselect) as remove:
            result = self.run_edit()
        self.cut.ModifyDefinition.assert_called_once()
        return result, remove, current

    def test_commit_owned_residue_rechecked_and_removed(self):
        self.plan.update(intent="replace-profiles", replacement=["P3", "P5"])
        result, remove, remaining = self._commit_selection([self.cut])
        self.assertTrue(result["ok"], result)
        self.assertFalse(remaining)
        self.assertEqual(remove.call_count, 1)
        row = result["loft_edit"]["selection_history"][3]
        self.assertTrue(row["matches_cut"])
        self.assertEqual(row["deselected"], 1)
        self.doc.ForceRebuild3.assert_called_once()
        bad = deepcopy(result)
        bad["loft_edit"]["selection_history"][3].pop("deselected")
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, bad)

    def test_shared_visible_multiple_or_unknown_selection_untouched(self):
        for options in (dict(owned=False), dict(visible=True), dict(documents=2), dict(active=True),
                        dict(change=True), dict(foreign=True), dict(duplicate=True), dict(kind=9), dict(mark=1)):
            with self.subTest(options=options):
                selected = [self.cut]
                if options.pop("foreign", False):
                    selected[0] = self.other
                if options.pop("duplicate", False):
                    selected.append(self.cut)
                result, remove, remaining = self._commit_selection(selected, **options)
                self.assertFalse(result["ok"])
                self.assertTrue(result["loft_edit"]["committed"])
                self.assertTrue(result["cleanup_errors"])
                self.assertEqual(result["completed"], ["AccessSelections", "ModifyDefinition"])
                self.assertEqual(remaining, selected)
                remove.assert_not_called()
                self.doc.ForceRebuild3.assert_not_called()
                self.doCleanups()
                self.setUp()

    def test_failed_deselection_is_not_retried(self):
        result, remove, remaining = self._commit_selection([self.cut], returned=0)
        self.assertFalse(result["ok"])
        self.assertTrue(result["cleanup_errors"])
        self.assertEqual(remaining, [self.cut])
        remove.assert_called_once()
        self.doc.ForceRebuild3.assert_not_called()

    def test_active_sketch_after_access_releases_without_setting(self):
        def access(doc, component):
            acquired = self.access(doc, component)
            doc.SketchManager.ActiveSketch = self.other
            return acquired
        self.data.AccessSelections.side_effect = access
        result = self.run_edit()
        self.assertFalse(result["ok"])
        self.assertIn("active sketch", result["error"]["message"])
        self.assertTrue(result["loft_edit"]["selection_history"][-1]["active_sketch"])
        self.assertFalse(result["loft_edit"]["setter_attempted"])
        self.assertIs(self.doc.SketchManager.ActiveSketch, self.other)
        self.cut.ModifyDefinition.assert_not_called()
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_active_sketch_after_setter_prevents_commit(self):
        stage = native._stage
        def changed(*args):
            stage(*args)
            self.doc.SketchManager.ActiveSketch = self.other
        with patch.object(native, "_stage", side_effect=changed):
            result = self.run_edit()
        self.assertFalse(result["ok"])
        self.assertTrue(result["loft_edit"]["setter_attempted"])
        self.assertFalse(result["loft_edit"]["commit_attempted"])
        self.assertEqual(result["loft_edit"]["selection_history"][-1]["phase"], "after-setter")
        self.cut.ModifyDefinition.assert_not_called()
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_active_sketch_between_scope_setters_stops_next_put(self):
        self.disabled_single()
        call = native.call
        puts = []
        def changed(name, fn):
            value = call(name, fn)
            if name.startswith("put."):
                puts.append(name)
                self.doc.SketchManager.ActiveSketch = self.other
            return value
        with patch.object(native, "call", side_effect=changed):
            result = self.run_edit()
        self.assertFalse(result["ok"])
        self.assertEqual(puts, ["put.FeatureScope"])
        self.cut.ModifyDefinition.assert_not_called()
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_internal_rollback_selection_allowed_but_active_sketch_receipt_rejected(self):
        def access(doc, component):
            if self.data.AccessSelections.call_count == 1:
                self.doc.SelectionManager.GetSelectedObjectCount2 = lambda mark: 2
            return self.access(doc, component)
        def commit(data, doc, part):
            self.doc.SelectionManager.GetSelectedObjectCount2 = lambda mark: 0
            return self.commit(data, doc, part)
        self.data.AccessSelections.side_effect = access
        self.cut.ModifyDefinition.side_effect = commit
        result = self.run_edit()
        self.assertTrue(result["ok"], result)
        for i in (1, 2):
            bad = deepcopy(result)
            self.assertEqual(bad["loft_edit"]["selection_history"][i]["count"], 2)
            bad["loft_edit"]["selection_history"][i]["active_sketch"] = True
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, bad)

    def test_preexisting_selection_still_prevents_access(self):
        self.doc.SelectionManager.GetSelectedObjectCount2 = lambda mark: 1
        result = self.run_edit()
        self.assertFalse(result["attempted"])
        self.data.AccessSelections.assert_not_called()
        self.cut.ModifyDefinition.assert_not_called()

    def _renew_target(self, *, resolve=True):
        rebuilt = self.body("rebuilt")
        rebuilt._oleobj_ = object()
        rebuilt.GetMassProperties = lambda density: [0, 0, 0, 1.9e-6, 1e-3]
        self.bodies[:] = [self.other, rebuilt]
        self.data.FeatureScopeBodies = [rebuilt]
        self.cut.GetFaces[0].GetBody = lambda: rebuilt
        if resolve:
            self.objects[b"left"] = rebuilt
        return True

    def test_rebuilt_target_follows_verified_reference_across_reordered_rollback(self):
        self.plan.update(intent="replace-profiles", replacement=["P3", "P5"])
        self.doc.ForceRebuild3.side_effect = lambda top: self._renew_target()
        result = self.run_edit()
        self.assertTrue(result["ok"], result)
        proof = result["loft_edit"]
        self.assertEqual([s["phase"] for s in proof["target_identity"]], ["rebuilt", "released"])
        self.assertEqual([s["direct"] for s in proof["target_identity"]], [[-1, 0], [-1, 1]])
        self.assertEqual([s["order"] for s in proof["target_identity"]], [[1, 0], [0, 1]])
        self.assertEqual(proof["after"]["rollback_order"], [0, 1])
        self.assertEqual(proof["target_volume_after_mm3"], 1900.)
        self.cut.ModifyDefinition.assert_called_once()
        for key, value in (("direct", [0, 1]), ("order", [0, 0]), ("control_edges", [1]),
                           ("cut_faces", 2), ("phase", "released")):
            bad = deepcopy(result)
            bad["loft_edit"]["target_identity"][0][key] = value
            with self.subTest(key=key), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OP, bad)
        bad = deepcopy(result)
        bad["loft_edit"]["after"]["rollback_order"] = [-1, 0]
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(OP, bad)

    def test_stale_target_reference_never_guessed_from_non_target(self):
        self.doc.ForceRebuild3.side_effect = lambda top: self._renew_target(resolve=False)
        result = self.run_edit()
        self.assertFalse(result["ok"])
        self.assertTrue(result["loft_edit"]["committed"])
        self.assertIn("rebuilt incomplete solid binding", result["error"]["message"])
        self.data.AccessSelections.assert_called_once()
        self.cut.ModifyDefinition.assert_called_once()

    def test_unselected_edge_identity_is_protected_even_when_mass_matches(self):
        def rebuild(top):
            self.objects[b"right-Edge-0"] = self.other.edges[1]
            return self._renew_target()
        self.doc.ForceRebuild3.side_effect = rebuild
        result = self.run_edit()
        self.assertIn("rebuilt control[1]", result["error"]["message"])
        self.data.AccessSelections.assert_called_once()
        self.assertTrue(result["loft_edit"]["committed"])

    def test_rollback_never_falls_back_to_tree_end_reference(self):
        def access(doc, component):
            self.access(doc, component)
            if self.stamp > 13:
                self.bodies[0] = self.scope_body
            return True
        self.doc.ForceRebuild3.side_effect = lambda top: self._renew_target()
        self.data.AccessSelections.side_effect = access
        result = self.run_edit()
        self.assertFalse(result["ok"])
        self.assertIn("rollback body mismatch", result["error"]["message"])
        self.assertEqual(result["loft_edit"]["after"]["rollback_order"], [-1, 1])
        self.data.ReleaseSelectionAccess.assert_called_once()
        self.cut.ModifyDefinition.assert_called_once()

    def test_no_rebinding_with_contradictory_direct_identity(self):
        def rebuild(top):
            self.objects[b"left"], self.objects[b"right"] = self.other, self.scope_body
            return True
        self.doc.ForceRebuild3.side_effect = rebuild
        result = self.run_edit()
        self.assertFalse(result["ok"])
        self.assertIn("contradictory solid binding", result["error"]["message"])
        self.cut.ModifyDefinition.assert_called_once()
