"""Exact multibody targets across the temporary rollback of a guided loft."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch

from jsonschema import Draft202012Validator

from swcli.cli import build_parser, _typed_operation, main
from swcli.daemon.operations import execute_operation
from swcli.hosts.windows_multibody_references import compare_census, observe_census
from swcli.loft_scope_replies import validate_reply
from swcli.mcp import DaemonBridge
from swcli.multibody_reference_contracts import COMPARE, SNAPSHOT, decode_snapshot, encode_snapshot
from swcli.operation_schemas import OPERATION_SCHEMAS, validate_operation_request
from swcli.parametric_edits import LOFT_SCOPE
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk import Client
from swcli.sdk.runtime import ProtocolError, Response

from test_edge_result_schemas import edge_result
from test_multibody_references import MultibodyFixture

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import verify_loft_target_sdk as stage


class LoftTargetTests(MultibodyFixture):
    def setUp(self):
        super().setUp()
        self.app.ActiveDoc = self.doc
        self.scope_body, self.other = self.bodies
        for body in self.bodies:
            body._oleobj_ = object()
        self.stamp = 12
        self.doc.GetUpdateStamp = lambda: self.stamp
        self.doc.IsOpenedViewOnly = False
        self.doc.IsOpenedReadOnly = True
        self.doc.SelectionManager = Obj(GetSelectedObjectCount2=lambda mark: 0)
        self.plan = dict(configuration="Default", feature_name="Cut", feature_index=1,
                         target_reference=self.call(SNAPSHOT)["reference"], target_body_index=0)
        self.ctx = dict(document_id=self.entry.document_id, expected_update_stamp=self.stamp,
                        lease_id=self.registry.active_lease(self.entry)["lease_id"])
        self.bodies.reverse()  # live index zero is not the requested body
        self.profiles = [Obj(_oleobj_=object(), Name="P"+str(i), GetTypeName2="ProfileFeature", GetID=i)
                         for i in (3, 4)]
        guide = Obj(_oleobj_=object(), Name="G", GetTypeName2="3DProfileFeature")
        self.passive = Obj(FeatureScope=True, AutoSelect=False, GetFeatureScopeBodiesCount=-1)
        self.data = Obj(FeatureScope=True, AutoSelect=False, GetFeatureScopeBodiesCount=1,
                        FeatureScopeBodies=[self.scope_body], GetProfileCount=2, GetGuideCurvesCount=1,
                        Profiles=self.profiles, GuideCurves=[guide],
                        AccessSelections=Mock(side_effect=self.access),
                        ReleaseSelectionAccess=Mock(spec=lambda: None, side_effect=self.release))
        self.cut = Obj(Name="Cut", GetTypeName2="BlendCut", GetParents=[*self.profiles, guide],
                       GetDefinition=Mock(spec=lambda: None, side_effect=[self.passive, self.data]))
        self.doc.FeatureByName = {"G": guide, "Cut": self.cut}.get
        self.diagnose = self.start_patch("windows_parametric_edits.diagnose_active_windows_document",
                                         side_effect=self.report)
        self.start_patch("windows_loft_scope._null_dispatch", return_value=None)
        self.start_patch("windows_loft_scope.inspect_sketch_windows")
        self.start_patch("windows_loft_scope._circle", side_effect=[(0, 0, 0, 1), (0, 30, 0, 1)]*2)

    def access(self, doc, component):
        self.assertIs(doc, self.doc)
        self.bodies.reverse()
        self.stamp += 1
        return True

    def release(self):
        self.stamp += 1
        self.scope_body.faces.reverse()
        self.other.edges.reverse()

    def report(self, **kwargs):
        curve = dict(xyz=["1", "30*t", "0"], parameter_range=[0., 1.], segment_id=[1, 2],
                     angle_range=False, rotation_and_offsets=[0., 0., 0.], locked=[False, False],
                     endpoints_m=[[.001, 0, 0], [.001, .03, 0]], length_m=.03)
        features = [dict(name="G", index=0, kind="3DProfileFeature", suppressed=False,
                         rolled_back=False, equation_curves=[curve]),
                    dict(name="Cut", index=1, kind="BlendCut", suppressed=False, rolled_back=False)]
        if len(self.profiles) > 2:
            features += [dict(name=p.Name, index=i, kind="ProfileFeature", suppressed=False, rolled_back=False)
                         for i, p in enumerate(self.profiles, 2)]
        frame = dict(configuration="Default", scope="tree_end", first_rolled_back_index=None,
                     features=features, equations=[], update_stamp=self.stamp)
        issue = dict(name="Cut", type="BlendCut", index=1, code=71, severity="error")
        if self.stamp != 12:
            issue.update(code=1, severity="warning")
        diagnostics = dict(healthy=False, truncated=False, scanned_feature_count=2, limit=500,
                           issue_count=1, issues=[issue])
        return dict(ok=True, parametric=frame, diagnostics=diagnostics, needs_rebuild=0)

    def verify(self, **changes):
        result = execute_operation(self.app, LOFT_SCOPE, dict(self.plan, **changes), documents=self.registry,
                                   session_id="writer", **self.ctx)
        validate_operation_result(LOFT_SCOPE, result)
        self.assertNotIn("swref2.", str(result))
        return result

    def test_same_snapshot_body_in_independently_reordered_censuses(self):
        result = self.verify()
        self.assertTrue(result["ok"], result)
        proof = result["loft_scope"]
        self.assertEqual((proof["solid_count"], proof["target_body_index"]), (2, 0))
        self.assertTrue(proof["matches_rollback_body"] and proof["matches_tree_end_body"])
        self.assertEqual((proof["stamp_before"], proof["stamp_during"], proof["stamp_after"]), (12, 13, 14))
        self.assertEqual(result["document"]["update_stamp"], 14)
        self.assertEqual(self.compare_resolution.call_count, 20)
        self.data.AccessSelections.assert_called_once()
        self.data.ReleaseSelectionAccess.assert_called_once()
        self.assertEqual(proof["diagnostics_before"]["issues"][0]["code"], 71)
        self.assertEqual(result["diagnostics"]["issues"][0]["severity"], "warning")
        for key, value in (("target_body_index", 2), ("solid_count", 1), ("stamp_during", 15),
                           ("matches_tree_end_body", False), ("matches_rollback_body", False)):
            bad = deepcopy(result)
            bad["loft_scope"][key] = value
            with self.subTest(key=key), self.assertRaises(OperationResultInvalid):
                validate_operation_result(LOFT_SCOPE, bad)
        for key in ("target_body_index", "matches_tree_end_body", "diagnostics_before", "passive_body_count"):
            bad = deepcopy(result)
            del bad["loft_scope"][key]
            with self.subTest(key=key), self.assertRaises(OperationResultInvalid):
                validate_operation_result(LOFT_SCOPE, bad)

    def three_sections(self, *, order=(1, 2, 0), hit=(.001, .011, 0.), parameter=.4):
        # The middle plane is deliberately away from the midpoint. The guide
        # and the native loft run in opposite directions.
        middle = Obj(_oleobj_=object(), Name="Mid", GetTypeName2="ProfileFeature", GetID=5)
        self.cut.GetParents.insert(0, middle)
        self.profiles.append(middle)
        self.data.Profiles = [self.profiles[i] for i in order]
        self.data.GetProfileCount = 3
        self.start_patch("windows_loft_scope._circle", side_effect=[
            (0., 11., 0., 1.), (0., 0., 0., 1.), (0., 30., 0., 1.)])
        native = Obj(Evaluate2=lambda u, n: [.001, {.1: 0., .4: .011, .9: .03}[u], 0.])
        self.start_patch("windows_loft_sections._native_guide", return_value=(None, native, .1, .9))
        return self.start_patch("windows_loft_sections._intersect", side_effect=[
            ((.001, 0., 0.), .1), (hit, parameter), ((.001, .03, 0.), .9)])

    def test_binds_each_intersection_in_profile_order_and_detects_altered_evidence(self):
        probe = self.three_sections()
        result = self.verify()
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual([c.args[-1] for c in probe.call_args_list], [0., .011, .03])
        scope = result["loft_scope"]
        self.assertEqual(scope["profiles"], ["P4", "Mid", "P3"])
        self.assertEqual([row["parameter"] for row in scope["guide_intersections"]], [.9, .4, .1])
        self.assertEqual(scope["guide_intersections"][1]["point_mm"], [1., 11., 0.])
        for key, value in (("point_mm", [1., 12., 0.]), ("radius_mm", 2.),
                           ("center_mm", [0., 30., 0.]), ("parameter", .9), ("profile", "P3")):
            bad = deepcopy(result)
            bad["loft_scope"]["guide_intersections"][1][key] = value
            with self.subTest(key=key), self.assertRaises(OperationResultInvalid):
                validate_operation_result(LOFT_SCOPE, bad)
        for field in ("guide", "profiles", "guide_intersections"):
            bad = deepcopy(result)
            del bad["loft_scope"][field]
            with self.subTest(field=field), self.assertRaises(OperationResultInvalid):
                validate_operation_result(LOFT_SCOPE, bad)
        bad = deepcopy(result)
        bad["parametric"]["features"][0]["equation_curves"][0]["endpoints_m"].reverse()
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(LOFT_SCOPE, bad)
        bad = deepcopy(result)
        bad["parametric"]["features"][-1]["rolled_back"] = True
        with self.assertRaises(OperationResultInvalid):
            validate_operation_result(LOFT_SCOPE, bad)

    def dual_guides(self, *, three=True, second_x=-.001):
        if three:
            self.three_sections()
        first, = self.data.GuideCurves
        second = Obj(_oleobj_=object(), Name="G2", GetTypeName2="3DProfileFeature")
        self.cut.GetParents.append(second)
        self.data.GetGuideCurvesCount = 2
        self.data.GuideCurves = [second, first]  # native order differs from parent order
        self.doc.FeatureByName = {"G": first, "G2": second, "Cut": self.cut}.get

        def report(**kwargs):
            reply = self.report(**kwargs)
            features = reply["parametric"]["features"]
            if not three:
                features.extend(dict(name=p.Name, index=i, kind="ProfileFeature", suppressed=False,
                                     rolled_back=False) for i, p in enumerate(self.profiles, 2))
            extra = deepcopy(features[0])
            extra.update(name="G2", index=len(features))
            extra["equation_curves"][0].update(xyz=[str(second_x * 1000), "30*(1-t)", "0"],
                                               endpoints_m=[[second_x, .03, 0.], [second_x, 0., 0.]])
            features.append(extra)
            return reply

        self.diagnose.side_effect = report

        def native(app, guide, expected):
            x = expected["endpoints_m"][0][0]
            reverse = guide is second
            curve = Obj(reverse=reverse, Evaluate2=lambda u, n: [x, .03-u if reverse else u, 0.])
            return None, curve, 0., .03

        def intersect(modeler, curve, bounds, y):
            u = .03-y if curve.reverse else y
            return curve.Evaluate2(u, 0), u

        self.start_patch("windows_loft_sections._native_guide", side_effect=native)
        return self.start_patch("windows_loft_sections._intersect", side_effect=intersect)

    def test_two_independent_guides_follow_native_order_in_both_dimensions(self):
        probe = self.dual_guides()
        result = self.verify()
        self.assertTrue(result["ok"], result.get("error"))
        scope = result["loft_scope"]
        self.assertNotIn("guide", scope)
        self.assertNotIn("guide_intersections", scope)
        self.assertEqual([g["name"] for g in scope["guides"]], ["G2", "G"])
        self.assertEqual([c.args[-1] for c in probe.call_args_list], [0., .011, .03, .03, .011, 0.])
        for item, x in zip(scope["guides"], [-1., 1.]):
            hits = item["intersections"]
            self.assertEqual([h["profile"] for h in hits], ["P4", "Mid", "P3"])
            self.assertEqual([h["point_mm"][0] for h in hits], [x]*3)
        self.data.AccessSelections.assert_called_once()
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_dual_guides_require_complete_hits_even_with_two_sections(self):
        probe = self.dual_guides(three=False)
        result = self.verify()
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual(probe.call_count, 4)
        self.assertEqual([len(g["intersections"]) for g in result["loft_scope"]["guides"]], [2, 2])

    def test_dual_result_rejects_mixed_or_forged_evidence(self):
        self.dual_guides()
        result = self.verify()
        self.assertTrue(result["ok"], result.get("error"))
        for change in (lambda s: s.update(guide="G"),
                       lambda s: s.update(guide_intersections=s["guides"][1]["intersections"]),
                       lambda s: s["guides"].pop(),
                       lambda s: s["guides"][0].update(name="G"),
                       lambda s: s["guides"][0]["intersections"].reverse(),
                       lambda s: s["guides"][0]["intersections"].pop(),
                       lambda s: s["guides"][0]["intersections"][1].update(point_mm=[1., 11., 0.]),
                       lambda s: s["guides"][0]["intersections"][1].update(center_mm=[1., 11., 0.], radius_mm=2.),
                       lambda s: s["guides"][1]["intersections"][0].update(point_mm=[0., 30., 1.])):
            altered = deepcopy(result)
            change(altered["loft_scope"])
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(LOFT_SCOPE, altered)

    def test_coincident_guides_rejected_before_access(self):
        self.dual_guides(second_x=.001)
        result = self.verify()
        self.assertFalse(result["attempted"])
        self.assertIn("distinct points", result["error"]["message"])
        self.data.AccessSelections.assert_not_called()

    def test_two_parents_do_not_establish_two_definition_guides(self):
        self.dual_guides()
        self.data.GetGuideCurvesCount = 1
        self.data.GuideCurves.pop()
        result = self.verify()
        self.assertFalse(result["ok"])
        self.assertIn("definition counts", result["error"]["message"])
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_duplicate_definition_guide_is_not_a_bijection(self):
        self.dual_guides()
        self.data.GuideCurves[1] = self.data.GuideCurves[0]
        result = self.verify()
        self.assertFalse(result["ok"])
        self.assertIn("guide identity", result["error"]["message"])
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_third_guide_rejected_before_access(self):
        self.dual_guides()
        self.cut.GetParents.append(Obj(_oleobj_=object(), Name="G3", GetTypeName2="3DProfileFeature"))
        result = self.verify()
        self.assertFalse(result["attempted"])
        self.data.AccessSelections.assert_not_called()

    def test_profile_name_swap_during_access_cannot_hide_a_permutation(self):
        self.dual_guides()
        self.data.Profiles = [self.profiles[i] for i in (2, 1, 0)]

        def swap_names():
            last, middle = self.profiles[1:]
            last.Name, middle.Name = middle.Name, last.Name

        def access(doc, component):
            swap_names()
            return self.access(doc, component)

        def release():
            swap_names()
            self.release()

        self.data.AccessSelections.side_effect = access
        self.data.ReleaseSelectionAccess.side_effect = release
        result = self.verify()
        self.assertFalse(result["ok"])
        self.assertIn("loft profiles changed", result["error"]["message"])
        self.assertFalse(result["loft_scope"]["identity_verified"])
        self.assertTrue(result["loft_scope"]["released"])
        self.assertEqual(result["cleanup_errors"], [])
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_profile_permutation_must_follow_the_bounded_guide(self):
        self.three_sections(order=(2, 1, 0))
        result = self.verify()
        self.assertFalse(result["ok"])
        self.assertIn("profile order", result["error"]["message"])
        self.data.ReleaseSelectionAccess.assert_called_once()
        self.assertTrue(result["loft_scope"]["released"])
        self.assertFalse(result["loft_scope"]["identity_verified"])

    def test_missing_intersection_never_starts_access(self):
        probe = self.three_sections()
        probe.side_effect = ValueError("ambiguous intersection")
        result = self.verify()
        self.assertFalse(result["ok"] or result["attempted"] or result["may_have_changed"])
        self.assertIn("ambiguous intersection", result["error"]["message"])
        self.data.AccessSelections.assert_not_called()

    def test_last_plane_with_multiple_hits_never_starts_access(self):
        probe = self.three_sections()
        probe.side_effect = [((.001, 0., 0.), .1), ((.001, .011, 0.), .4),
                             ValueError("extra crossing at last plane")]
        result = self.verify()
        self.assertFalse(result["ok"] or result["attempted"] or result["may_have_changed"])
        self.assertIn("extra crossing", result["error"]["message"])
        self.data.AccessSelections.assert_not_called()

    def test_endpoint_on_circle_with_wrong_parameter_never_starts_access(self):
        probe = self.three_sections()
        probe.side_effect = [((.001, 0., 0.), .2)]
        result = self.verify()
        self.assertFalse(result["ok"] or result["attempted"] or result["may_have_changed"])
        self.assertIn("guide limit", result["error"]["message"])
        self.data.AccessSelections.assert_not_called()

    def test_rejects_parameters_outside_curve_even_if_point_is_on_section(self):
        self.three_sections(parameter=.9)
        result = self.verify()
        self.assertFalse(result["ok"] or result["attempted"])
        self.assertIn("outside guide", result["error"]["message"])
        self.data.AccessSelections.assert_not_called()

    def test_checks_curve_evaluation_independently_of_plane_intersection(self):
        self.three_sections(hit=(-.001, .011, 0.))
        result = self.verify()
        self.assertFalse(result["ok"] or result["attempted"])
        self.assertIn("parameter disagree", result["error"]["message"])
        self.data.AccessSelections.assert_not_called()

    def test_unknown_scope_is_not_a_wrong_target_proof(self):
        self.data.FeatureScopeBodies = [Obj(_oleobj_=object())]
        result = self.verify(target_body_index=1)
        self.assertFalse(result["ok"])
        self.assertIn("identity missing or ambiguous", result["error"]["message"])
        self.assertTrue(result["loft_scope"]["released"])

    def test_ambiguous_or_drifting_scope_is_not_a_wrong_target_proof(self):
        from swcli.hosts import windows_loft_scope as host
        for current, previous, reason in (([0, 1], [0], "ambiguous"), ([1], [0], "inconsistent")):
            with patch.object(host, "_matches", side_effect=[[0], [1], current, previous]):
                with self.assertRaisesRegex(ValueError, reason):
                    proof = {}
                    host._read_scope(self.data, proof)
                    host._verify_body(self.app, self.doc, self.data, self.bodies, proof, [])

    def test_wrong_body_is_not_inferred_from_scope_or_live_order(self):
        result = self.verify(target_body_index=1)
        self.assertFalse(result["ok"])
        self.assertIn("loft scope body differs", result["error"]["message"])
        proof = result["loft_scope"]
        self.assertFalse(proof["matches_rollback_body"] or proof["matches_tree_end_body"])
        self.assertTrue(proof["released"])
        self.assertFalse(proof["identity_verified"])
        self.assertNotIn("scope_reference_status", proof)
        self.assertEqual(result["cleanup_errors"], [])
        self.assertEqual(result["parametric"]["update_stamp"], 14)
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_empty_scope_diagnoses_context_without_claiming_membership(self):
        self.data.GetFeatureScopeBodiesCount = 0
        del self.data.FeatureScopeBodies
        self.data.Profiles = list(reversed(self.profiles))
        result = self.verify()
        proof = result["loft_scope"]
        self.assertFalse(result["ok"])
        self.assertFalse(proof["identity_verified"])
        self.assertEqual(proof["empty_scope_rollback_order"], [0, 1], result)
        self.assertEqual(proof["profiles"], ["P4", "P3"])
        self.assertEqual(proof["guide"], "G")
        self.assertNotIn("matches_rollback_body", proof)
        self.assertEqual(result["completed"], ["AccessSelections", "ReleaseSelectionAccess"])
        self.assertEqual((proof["diagnostics_before"]["issues"][0]["code"],
                          result["diagnostics"]["issues"][0]["code"]), (71, 1))
        for changes in (dict(empty_scope_rollback_order=[0]), dict(empty_scope_rollback_order=[0, 2]),
                        dict(body_count=-1), dict(auto_select=True), dict(matches_tree_end_body=False),
                        dict(profiles=["P4", "P4"]), dict(released=False), dict(identity_verified=True)):
            with self.subTest(changes=changes), self.assertRaises(OperationResultInvalid):
                validate_operation_result(LOFT_SCOPE, dict(result, loft_scope=dict(proof, **changes)))

    def test_empty_scope_refusal_preserved_across_all_clients(self):
        self.data.GetFeatureScopeBodiesCount = 0
        result = self.verify()
        reply = dict(api_version="swcli/v1", success=False, request_id="id", duration_ms=1, result=result,
                     error=dict(code="ValueError", message=result["error"]["message"]))
        with patch("swcli.sdk.client.call_daemon", return_value=reply):
            response = Client(session_id="writer").document.verify_loft_scope(**self.plan, **self.ctx, request_id="id")
            self.assertEqual(response.raw["result"], result)
        with patch("swcli.mcp.call_daemon", return_value=reply):
            received = DaemonBridge(session_id="writer").call(
                "execute", dict(operation=LOFT_SCOPE, parameters=self.plan, request_id="id", **self.ctx))
            self.assertEqual(received["result"], result)
        output = StringIO()
        with patch("swcli.cli.call_daemon", return_value=reply), redirect_stdout(output):
            self.assertEqual(main(["--session", "writer", "--request-id", "id", "document", "verify-loft-scope",
                                   "--document", self.ctx["document_id"], "--if-update-stamp", "12",
                                   "--lease", self.ctx["lease_id"], "--plan", json.dumps(self.plan), "--json"]), 1)
        payload = json.loads(output.getvalue())
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["loft_scope"], result["loft_scope"])
        request = dict(session_id="writer", request_id="id", parameters=self.plan, **self.ctx)
        moved = deepcopy(reply)
        moved["result"]["document"]["path"] = r"C:\other.SLDPRT"
        with self.assertRaisesRegex(ValueError, "outside"):
            validate_reply(LOFT_SCOPE, moved, request)
        with self.assertRaisesRegex(ValueError, "inconsistent empty"):
            validate_reply(LOFT_SCOPE, dict(reply, error=dict(reply["error"], code="OtherError")), request)

    def test_zero_scope_reports_snapshot_order_not_enumeration_order(self):
        self.data.GetFeatureScopeBodiesCount = 0
        self.data.AccessSelections.side_effect = self.access_without_reorder
        result = self.verify(target_body_index=1)
        self.assertEqual(result["loft_scope"]["empty_scope_rollback_order"], [1, 0])
        self.assertFalse(result["ok"])

    def access_without_reorder(self, doc, component):
        self.stamp += 1
        return True

    def test_unavailable_body_identity_omits_zero_scope_mapping(self):
        self.data.GetFeatureScopeBodiesCount = 0

        def access(doc, component):
            self.stamp += 1
            self.bodies[0] = self.scope_body
            return True

        def release():
            self.bodies[0] = self.other
            self.release()

        self.data.AccessSelections.side_effect = access
        self.data.ReleaseSelectionAccess.side_effect = release
        result = self.verify()
        self.assertIn("ambiguous", result["error"]["message"])
        self.assertNotIn("empty_scope_rollback_order", result["loft_scope"])
        self.assertTrue(result["loft_scope"]["released"])
        self.assertEqual(result["cleanup_errors"], [])

    def test_empty_scope_ambiguous_sources_preserve_refusal_and_release(self):
        self.data.GetFeatureScopeBodiesCount = 0
        self.data.Profiles = [self.profiles[0]] * 2
        result = self.verify()
        self.assertIn("context not verified", result["error"]["message"])
        self.assertNotIn("empty_scope_rollback_order", result["loft_scope"])
        self.assertTrue(result["loft_scope"]["released"])
        self.assertEqual(result["cleanup_errors"], [])

    def test_auto_select_and_empty_scope_keep_distinct_raw_counts(self):
        self.data.AutoSelect = True
        self.data.GetFeatureScopeBodiesCount = 0
        result = self.verify()
        self.assertFalse(result["ok"])
        proof = result["loft_scope"]
        self.assertEqual((proof["passive_body_count"], proof["body_count"]), (-1, 0))
        self.assertTrue(proof["auto_select"] and proof["released"])
        self.assertNotIn("empty_scope_rollback_order", proof)
        self.assertEqual(result["cleanup_errors"], [])

    def test_multiple_scope_bodies_are_never_a_single_target(self):
        self.data.GetFeatureScopeBodiesCount = 2
        self.data.FeatureScopeBodies = self.bodies
        result = self.verify()
        self.assertFalse(result["ok"])
        self.assertEqual(result["loft_scope"]["body_count"], 2)
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_foreign_snapshot_and_changed_topology_before_access(self):
        payload = decode_snapshot(self.plan["target_reference"])
        result = self.verify(target_reference=encode_snapshot(dict(payload, document_path=r"c:\other.sldprt")))
        self.assertFalse(result["attempted"])
        self.assertEqual(self.compare_resolution.call_count, 0)
        self.other.faces.pop()
        result = self.verify()
        self.assertFalse(result["attempted"])
        self.assertIn("count changed", result["error"]["message"])
        self.data.AccessSelections.assert_not_called()

    def test_bidirectional_lookup_is_opt_in_and_rejects_asymmetry(self):
        payload = decode_snapshot(self.plan["target_reference"])
        alias = self.objects[b"left"] = Obj()
        self.app.IsSame = lambda a, b: int(a is b or (a is alias and b is self.scope_body))
        mapping = compare_census(self.app, self.doc.Extension, payload["bodies"], observe_census(self.app, self.doc))
        self.assertEqual(mapping[0]["body"], 1)
        result = self.verify()
        self.assertFalse(result["attempted"])
        self.assertIn("asymmetric", result["error"]["message"])
        self.data.AccessSelections.assert_not_called()

    def test_refuse_non_target_face_resolution_failure(self):
        self.compare_resolution.side_effect = lambda ext, ref: (self.objects[ref], int(ref == b"right-Face-0"))
        result = self.verify()
        self.assertFalse(result["attempted"])
        self.assertEqual(result["error"]["type"], "PersistentReferenceNativeState")

    def test_path_change_during_resolution_prevents_access_at_same_stamp(self):
        def change_path(extension, token):
            self.doc.GetPathName = lambda: r"C:\other.SLDPRT"
            return self.resolve_native(extension, token)

        self.compare_resolution.side_effect = change_path
        result = self.verify()
        self.assertFalse(result["attempted"])
        self.assertIn("document changed", result["error"]["message"])
        self.data.AccessSelections.assert_not_called()

    def test_rollback_identity_must_be_unique_even_if_scope_matches_one_object(self):
        def access(doc, component):
            self.access(doc, component)
            self.bodies[1] = self.scope_body
            return True

        self.data.AccessSelections.side_effect = access
        result = self.verify()
        self.assertFalse(result["ok"])
        self.assertIn("solid identity differs", result["error"]["message"])
        self.assertTrue(result["cleanup_errors"])
        self.assertNotIn("diagnostics", result)
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_post_release_rechecks_unselected_solid_topology(self):
        def release():
            self.release()
            self.other.edges.pop()

        self.data.ReleaseSelectionAccess.side_effect = release
        result = self.verify()
        self.assertFalse(result["ok"])
        self.assertIn("count changed", result["cleanup_errors"][0])
        self.assertFalse(result["loft_scope"]["identity_verified"])
        self.assertNotIn("diagnostics", result)
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_stale_stamp_bad_configuration_and_unpaired_or_forged_fields(self):
        schema = Draft202012Validator(OPERATION_SCHEMAS[LOFT_SCOPE])
        for key in ("target_reference", "target_body_index"):
            missing = dict(self.plan)
            del missing[key]
            self.assertFalse(schema.is_valid(missing))
            with self.assertRaises(ValueError):
                validate_operation_request(LOFT_SCOPE, missing, **self.ctx)
        for values in (dict(configuration="other"), dict(target_reference="swref2.invalid"),
                       dict(target_body_index=True), dict(target_body_index=-1), dict(target_body_index=2),
                       dict(target_body_index=None), dict(target_body_index=0.0)):
            with self.subTest(values=values), self.assertRaises(ValueError):
                validate_operation_request(LOFT_SCOPE, dict(self.plan, **values), **self.ctx)
        stale = dict(self.ctx, expected_update_stamp=14)
        with self.assertRaisesRegex(ValueError, "stale loft target"):
            validate_operation_request(LOFT_SCOPE, self.plan, **stale)
        self.data.AccessSelections.assert_not_called()

    def test_public_cli_and_mcp_forward_snapshot_index_and_context(self):
        command = ["document", "verify-loft-scope", "--document", self.ctx["document_id"],
                   "--if-update-stamp", "12", "--lease", self.ctx["lease_id"], "--plan", json.dumps(self.plan)]
        self.assertEqual(_typed_operation(build_parser().parse_args(command)),
                         (LOFT_SCOPE, self.plan, False, *self.ctx.values()))
        reply = dict(api_version="swcli/v1", success=True, request_id="id", duration_ms=1, result=self.verify())
        with patch("swcli.mcp.call_daemon", return_value=reply) as send:
            received = DaemonBridge(session_id="writer").call(
                "execute", dict(operation=LOFT_SCOPE, parameters=self.plan, request_id="id", **self.ctx))
            self.assertTrue(received["success"], received)
            self.assertEqual(send.call_args.args[:2], (LOFT_SCOPE, self.plan))
            for key, value in self.ctx.items():
                self.assertEqual(send.call_args.kwargs[key], value)

    def test_all_three_clients_reject_other_valid_body_index(self):
        result = self.verify()
        result["loft_scope"]["target_body_index"] = 1
        validate_operation_result(LOFT_SCOPE, result)  # valid by itself, wrong for this request
        reply = dict(api_version="swcli/v1", success=True, request_id="id", duration_ms=1, result=result)
        with patch("swcli.sdk.client.call_daemon", return_value=reply), self.assertRaisesRegex(
                ProtocolError, "loft target snapshot"):
            Client(session_id="writer").document.verify_loft_scope(**self.plan, **self.ctx, request_id="id")
        with patch("swcli.mcp.call_daemon", return_value=reply):
            received = DaemonBridge(session_id="writer").call(
                "execute", dict(operation=LOFT_SCOPE, parameters=self.plan, request_id="id", **self.ctx))
            self.assertFalse(received["success"])
            self.assertTrue(received["outcome_unknown"])
            self.assertIn("loft target snapshot", received["error"]["message"])
        output = StringIO()
        with patch("swcli.cli.call_daemon", return_value=reply), redirect_stdout(output):
            self.assertEqual(main(["--session", "writer", "--request-id", "id", "document", "verify-loft-scope",
                                   "--document", self.ctx["document_id"], "--if-update-stamp", "12",
                                   "--lease", self.ctx["lease_id"], "--plan", json.dumps(self.plan), "--json"]), 1)
        payload = json.loads(output.getvalue())
        self.assertEqual(payload["error"]["type"], "ProtocolError")
        self.assertTrue(payload["outcome_unknown"])

    def test_snapshot_content_feature_path_and_legacy_receipts_are_bound(self):
        result = self.verify()
        request = dict(session_id="writer", request_id="id", parameters=self.plan, **self.ctx)
        reply = dict(api_version="swcli/v1", success=True, request_id="id", duration_ms=1, result=result)
        validate_reply(LOFT_SCOPE, reply, request)
        other = decode_snapshot(self.plan["target_reference"])
        other["bodies"].reverse()
        for change in (dict(session_id="reader"), dict(document_id="d-other1"), dict(expected_update_stamp=13),
                       dict(parameters=dict(self.plan, feature_name="B")),
                       dict(parameters=dict(self.plan, target_reference=encode_snapshot(other)))):
            with self.subTest(key=next(iter(change))), self.assertRaises(ValueError):
                validate_reply(LOFT_SCOPE, reply, dict(request, **change))
        moved = deepcopy(reply)
        moved["result"]["document"]["path"] = r"C:\other.SLDPRT"
        with self.assertRaisesRegex(ValueError, "outside"):
            validate_reply(LOFT_SCOPE, moved, request)
        single = {key: value for key, value in self.plan.items() if not key.startswith("target_")}
        with self.assertRaisesRegex(ValueError, "loft target snapshot"):
            validate_reply(LOFT_SCOPE, reply, dict(request, parameters=single))
        for field in ("target_body_index", "target_reference_sha256", "solid_count", "passive_explicit",
                      "passive_auto_select", "passive_body_count", "needs_rebuild_before", "diagnostics_before",
                      "stamp_during", "matches_tree_end_body", "matches_rollback_body"):
            result["loft_scope"].pop(field)
        validate_reply(LOFT_SCOPE, reply, dict(request, parameters=single))
        with self.assertRaisesRegex(ValueError, "loft target snapshot"):
            validate_reply(LOFT_SCOPE, reply, request)

    def test_foreign_document_preflight_refusal_remains_visible(self):
        payload = decode_snapshot(self.plan["target_reference"])
        plan = dict(self.plan, target_reference=encode_snapshot(dict(payload, document_path=r"c:\other.sldprt")))
        result = self.verify(**plan)
        request = dict(session_id="writer", request_id="id", parameters=plan, **self.ctx)
        reply = dict(api_version="swcli/v1", success=False, request_id="id", duration_ms=1, result=result,
                     error=dict(code="ValueError", message=result["error"]["message"]))
        validate_reply(LOFT_SCOPE, reply, request)
        self.assertFalse(result["attempted"])
        self.assertIn("diagnostics_before", result["loft_scope"])

    def test_public_sdk_checks_snapshot_before_transport(self):
        reply = {"api_version": "swcli/v1", "success": False, "request_id": "id",
                 "duration_ms": 1, "error": {"code": "NativeFailure", "message": "first"}}
        doc = Client(session_id="writer").document
        with patch("swcli.sdk.client.call_daemon", return_value=reply) as send:
            with self.assertRaisesRegex(ValueError, "stale loft target"):
                doc.verify_loft_scope(**self.plan, **dict(self.ctx, expected_update_stamp=14))
            send.assert_not_called()
            doc.verify_loft_scope(**self.plan, **self.ctx, request_id="id")
            self.assertEqual(send.call_args.args[:2], (LOFT_SCOPE, self.plan))
            for key, value in self.ctx.items():
                self.assertEqual(send.call_args.kwargs[key], value)

    @staticmethod
    def layout():
        items = [dict(type={"code": 0}, face_count=2, edge_count=2,
                      approximate_bounding_box=dict(coordinate_system="model", unit="meter",
                                                    minimum={"x": x-.005}, maximum={"x": x+.005}))
                 for x in (0., .03)]
        return {"bodies": {"count": 2, "items": items}}

    def test_sdk_stage_full_circle_and_ambiguous_box(self):
        def body(x):
            edge = edge_result(public=False, curve="circle")["entities"][0]
            edge["parameter_data"].update(start_point_mm=[x+3., 0., 0.], end_point_mm=[x+3., 0., 0.])
            edge["curve_geometry"]["circle"]["center_mm"] = [x, 0., 0.]
            return {"edges": [edge, edge], "faces": [{}, {}]}

        layout = self.layout()
        bodies = [body(30.), body(0.)]
        self.assertEqual(stage.roles(layout, bodies, 0., 30.), (1, 0))
        self.assertEqual(stage.roles(layout, bodies, 30., 0.), (0, 1))
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            stage.roles(layout, [body(16.), body(0.)], 0., 30.)
        layout["bodies"]["items"][0]["approximate_bounding_box"]["maximum"]["x"] = .025
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            stage.roles(layout, bodies, 0., 30.)

    def test_sdk_stage_exercises_two_host_calls_and_local_stale_refusal(self):
        # Dispatch generated SDK requests against the registered fake COM worker.
        # Only filesystem, open/close and source placement are fixture adapters.
        def healthy(**kwargs):
            result = self.report()
            result["diagnostics"].update(healthy=True, issue_count=0, issues=[])
            return result

        def edge(obj):
            row = edge_result(public=False)["entities"][0]
            x = 0. if obj.GetBody() is self.scope_body else 30.
            row["parameter_data"].update(start_point_mm=[x, 0., 0.], end_point_mm=[x, 0., 5.])
            return row

        self.start_patch("windows_multibody_references.observe_edge_geometry", side_effect=edge)
        self.diagnose.side_effect = healthy
        self.cut.GetDefinition.side_effect = [self.passive, self.data]*2
        calls = []

        def dispatch(envelope):
            name, params = envelope["operation"], envelope["parameters"]
            calls.append(name)
            if name == "document.list":
                result = {"count": 0}
            elif name == "document.open":
                self.assertEqual(params, dict(path=str(path), read_only=True, mode="resolved"))
                result = dict(open_mode=dict(actual="resolved", actual_read_only=True, view_only=False))
            elif name == "document.lease.acquire":
                result = {"lease": self.registry.active_lease(self.entry)}
            elif name == "document.inspect":
                result = {"structure": self.layout()}
            elif name == "document.diagnose":
                self.assertEqual(params, {"parametric": True})
                result = healthy()
            elif name == "document.close":
                self.assertNotIn("discard", params)
                self.assertEqual(envelope["expected_update_stamp"], 16)
                result = {"closed": True}
            else:
                self.assertIn(name, (LOFT_SCOPE, SNAPSHOT, COMPARE))
                context = {key: envelope[key] for key in self.ctx if key in envelope}
                result = execute_operation(self.app, name, params, documents=self.registry,
                                           session_id="writer", **context)
                validate_operation_result(name, result)
            result["document"] = dict(self.registry.describe(self.entry, session_id="writer"), path=str(path))
            return Response(dict(request_id=envelope["request_id"], success=result.get("ok", True), result=result))

        with TemporaryDirectory() as folder:
            source = Path(folder) / "source.SLDPRT"
            path = Path(folder) / "copy.SLDPRT"
            source.write_bytes(b"sample")
            client, record = Client(session_id="writer"), Mock()
            with patch.object(client, "_dispatch", side_effect=dispatch):
                self.assertEqual(stage.run_stage(client, source, path, stage.digest(source), record),
                                 stage.digest(source))
            self.assertEqual(calls.count(LOFT_SCOPE), 2)
            self.assertEqual(calls.count(SNAPSHOT), 2)
            self.assertEqual(calls.count(COMPARE), 1)
            self.assertEqual(self.data.ReleaseSelectionAccess.call_count, 2)
            record.assert_any_call(client_rejection="stale loft target snapshot")
