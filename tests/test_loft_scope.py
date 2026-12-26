from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

from swcli.hosts import windows_loft_scope as scope


class LoftScopeTests(unittest.TestCase):
    def setUp(self):
        def native(**fields):
            return Obj(_oleobj_=object(), **fields)

        self.app = Obj(IsSame=lambda a, b: int(a is b))
        self.body = native()
        self.profiles = [native(Name="P1", GetTypeName2="ProfileFeature", GetID=10),
                         native(Name="P2", GetTypeName2="ProfileFeature", GetID=11)]
        self.guide = native(Name="G", GetTypeName2="3DProfileFeature")
        self.data = native(FeatureScope=True, AutoSelect=False, GetFeatureScopeBodiesCount=1,
                           FeatureScopeBodies=[self.body], GetProfileCount=2, GetGuideCurvesCount=1,
                           Profiles=self.profiles[::-1], GuideCurves=[self.guide],
                           AccessSelections=Mock(return_value=True), ReleaseSelectionAccess=Mock(spec=lambda: None))
        self.passive = native(FeatureScope=True, AutoSelect=False, GetFeatureScopeBodiesCount=-1)
        self.cut = native(Name="L", GetTypeName2="BlendCut", GetParents=self.profiles+[self.guide])
        self.doc = Obj(GetBodies2=Mock(return_value=[self.body]), FeatureByName={"G": self.guide, "L": self.cut}.get)
        self.plan = dict(feature_name="L", feature_index=1)
        self.frame = dict(scope="tree_end", update_stamp=10, features=[
            dict(name="G", equation_curves=[dict(endpoints_m=[[.001, 0, 0], [.001, .03, 0]])]),
            dict(name="L", index=1, kind="BlendCut", suppressed=False)])
        self.result = dict(ok=False, completed=[], cleanup_errors=[])
        self.guard = Mock()

    def run_check(self, dirty=False, *, during=11, final=12):
        self.cut.GetDefinition = Mock(spec=lambda: None, side_effect=[self.passive, self.data])
        states = [("A", 10, False)]*2 + [("A", during, False)] + [("A", final, dirty)]*2
        with patch.object(scope, "state", side_effect=states), patch.object(
                scope, "_null_dispatch", return_value=None), patch.object(scope, "inspect_sketch_windows"), patch.object(
                scope, "_circle", side_effect=[(0, 0, 0, 1), (0, 30, 0, 1)]):
            prior = dict(parametric=self.frame, diagnostics={"issues": [{"code": 71, "severity": "error"}]},
                         needs_rebuild=0)
            scope.verify(self.app, self.doc, prior, self.plan, self.guard,
                         lambda: dict(parametric=dict(self.frame, update_stamp=12),
                                      diagnostics={"healthy": False}, needs_rebuild=0), self.result)

    def test_unsupported_guides_retain_passive_values_without_access(self):
        self.cut.GetParents = self.profiles
        with self.assertRaisesRegex(ValueError, "loft parents"):
            self.run_check()
        self.assertEqual(self.result["loft_scope"]["passive_body_count"], -1)
        self.assertNotIn("body_count", self.result["loft_scope"])
        self.cut.GetDefinition.assert_called_once()
        self.data.AccessSelections.assert_not_called()

    def test_native_order_and_health_are_independent(self):
        self.run_check()
        self.assertTrue(self.result["ok"])
        self.assertFalse(self.result["diagnostics"]["healthy"])
        proof = self.result["loft_scope"]
        self.assertEqual(proof["profiles"], ["P2", "P1"])
        self.assertTrue(proof["released"] and proof["identity_verified"])
        self.assertEqual(proof["passive_body_count"], -1)
        self.assertEqual(proof["body_count"], 1)
        self.assertEqual(proof["stamp_during"], 11)
        self.assertEqual(proof["stamp_after"], 12)
        self.assertEqual(self.cut.GetDefinition.call_count, 2)
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_rejects_unknown_or_wrong_scope(self):
        for key, bad in (("FeatureScope", 1), ("AutoSelect", True), ("GetFeatureScopeBodiesCount", -1),
                         ("GetFeatureScopeBodiesCount", 0), ("GetFeatureScopeBodiesCount", True),
                         ("FeatureScopeBodies", []), ("FeatureScopeBodies", [self.guide]),
                         ("Profiles", self.profiles[:1]*2), ("GuideCurves", self.profiles[:1])):
            with self.subTest(member=key, value=bad), patch.object(self.data, key, bad):
                self.data.ReleaseSelectionAccess.reset_mock()
                with self.assertRaises(ValueError):
                    self.run_check()
                self.data.ReleaseSelectionAccess.assert_called_once()
                self.assertFalse(self.result["loft_scope"]["identity_verified"])

    def test_distinguishes_rollback_and_tree_end_mismatches(self):
        for rollback, tree_end in ((True, False), (False, True), (False, False)):
            with self.subTest(rollback=rollback, tree_end=tree_end):
                self.setUp()
                other = Obj(_oleobj_=object())
                end = self.body if tree_end else other
                live = self.body if rollback else other
                self.doc.GetBodies2.side_effect = [[end], [live], [end]]
                with self.assertRaisesRegex(ValueError, "loft scope body differs"):
                    self.run_check()
                proof = self.result["loft_scope"]
                self.assertIs(proof["matches_rollback_body"], rollback)
                self.assertIs(proof["matches_tree_end_body"], tree_end)
                self.assertTrue(proof["released"])
                self.assertFalse(proof["identity_verified"])
                self.assertEqual(self.result["cleanup_errors"], [])

    def test_reference_observation_never_overrides_direct_mismatch(self):
        for status in ("matches_tree_end", "different_tree_end", "resolution_failed", "capture_failed"):
            with self.subTest(status=status):
                self.setUp()
                end = Obj(_oleobj_=object())
                self.doc.GetBodies2.side_effect = [[end], [self.body], [end]]
                with patch.object(scope, "_scope_reference", return_value=("extension", b"secret")) as capture, patch.object(
                        scope, "resolve_verified_reference", return_value=end if status == "matches_tree_end" else self.body
                ) as resolve:
                    if status == "capture_failed":
                        capture.side_effect = ValueError("unknown")
                    if status == "resolution_failed":
                        resolve.side_effect = ValueError("unknown")
                    with self.assertRaisesRegex(ValueError, "loft scope body differs"):
                        self.run_check()
                    self.assertEqual(resolve.call_count, int(status != "capture_failed"))
                proof = self.result["loft_scope"]
                self.assertEqual(proof["scope_reference_status"], status)
                self.assertFalse(proof["identity_verified"])
                self.assertNotIn("secret", str(self.result))
                self.assertEqual(self.result["cleanup_errors"], [])

    def test_no_reference_resolution_after_losing_lease(self):
        end = Obj(_oleobj_=object())
        self.doc.GetBodies2.side_effect = [[end], [self.body]]
        self.guard.side_effect = [None, None, ValueError("lease lost")]
        with patch.object(scope, "_scope_reference", return_value=("extension", b"token")), patch.object(
                scope, "resolve_verified_reference") as resolve:
            with self.assertRaisesRegex(ValueError, "loft scope body differs"):
                self.run_check()
            resolve.assert_not_called()
        self.assertEqual(self.result["cleanup_errors"], ["state: lease lost"])
        self.assertNotIn("scope_reference_status", self.result["loft_scope"])

    def test_normal_path_skips_reference_collection(self):
        with patch.object(scope, "_scope_reference") as capture:
            self.run_check()
            capture.assert_not_called()

    def test_multiple_solids_refused_before_access(self):
        self.doc.GetBodies2.return_value = [self.body, self.guide]
        with self.assertRaisesRegex(ValueError, "initial solids"):
            self.run_check()
        self.data.AccessSelections.assert_not_called()

    def test_preserve_first_error_when_release_fails(self):
        self.data.GetFeatureScopeBodiesCount = 0
        self.data.ReleaseSelectionAccess.side_effect = RuntimeError("release failed")
        with self.assertRaisesRegex(ValueError, "explicitly scoped"):
            self.run_check()
        self.assertEqual(self.result["cleanup_errors"], ["release: release failed"])
        self.assertFalse(self.result["loft_scope"]["released"])
        proof = self.result["loft_scope"]
        self.assertEqual(proof["diagnostics_before"]["issues"], [{"code": 71, "severity": "error"}])
        self.assertEqual((proof["passive_body_count"], proof["body_count"]), (-1, 0))
        self.assertTrue(self.result["may_have_changed"])
        self.assertNotIn("empty_scope_rollback_order", self.result["loft_scope"])
        self.assertNotIn("diagnostics", self.result)

    def test_empty_scope_still_reports_health_after_verified_restoration(self):
        self.data.GetFeatureScopeBodiesCount = 0
        with self.assertRaisesRegex(ValueError, "explicitly scoped"):
            self.run_check()
        self.assertFalse(self.result["ok"])
        self.assertFalse(self.result["loft_scope"]["identity_verified"])
        self.assertTrue(self.result["loft_scope"]["released"])
        self.assertEqual(self.result["parametric"]["update_stamp"], 12)
        self.assertEqual(self.result["loft_scope"]["empty_scope_rollback_order"], [0])
        self.assertEqual(self.result["loft_scope"]["profiles"], ["P2", "P1"])
        self.assertFalse(self.result["diagnostics"]["healthy"])
        self.assertEqual(self.result["cleanup_errors"], [])

    def test_restoration_error_does_not_replace_scope_failure(self):
        self.data.GetFeatureScopeBodiesCount = 0
        self.doc.GetBodies2.side_effect = [[self.body], [self.body], [self.guide]]
        with self.assertRaisesRegex(ValueError, "explicitly scoped"):
            self.run_check()
        self.assertEqual(self.result["cleanup_errors"], ["restoration: solid identity differs or is ambiguous"])
        self.assertNotIn("empty_scope_rollback_order", self.result["loft_scope"])
        self.assertNotIn("diagnostics", self.result)

    def test_dirty_change_invalidates_result(self):
        with self.assertRaisesRegex(ValueError, "restoration"):
            self.run_check(dirty=True)
        self.assertFalse(self.result["ok"])
        self.assertTrue(self.result["cleanup_errors"])

    def test_lease_lost_after_access(self):
        self.guard.side_effect = [None, None, None, ValueError("lease lost")]
        with self.assertRaisesRegex(ValueError, "restoration"):
            self.run_check()
        self.assertEqual(self.result["cleanup_errors"], ["state: lease lost"])
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_lost_lease_during_rollback_still_releases_once(self):
        self.guard.side_effect = [None, ValueError("access lease lost"), None, None]
        with self.assertRaisesRegex(ValueError, "access lease lost"):
            self.run_check()
        self.data.ReleaseSelectionAccess.assert_called_once()
        self.assertTrue(self.result["loft_scope"]["released"])
        self.assertFalse(self.result["loft_scope"]["identity_verified"])

    def test_refuse_stamp_regression_or_no_advance(self):
        for during, final in ((9, 12), (10, 10), (13, 12)):
            with self.subTest(during=during, final=final):
                self.setUp()
                with self.assertRaises(ValueError):
                    self.run_check(during=during, final=final)
                self.data.ReleaseSelectionAccess.assert_called_once()
                self.assertFalse(self.result["loft_scope"]["identity_verified"])

    def test_bad_passive_types_never_start_access(self):
        for key, value in (("FeatureScope", 1), ("AutoSelect", None), ("GetFeatureScopeBodiesCount", True)):
            with self.subTest(key=key), patch.object(self.passive, key, value):
                with self.assertRaisesRegex(ValueError, "unknown scope"):
                    self.run_check()
                self.data.AccessSelections.assert_not_called()
                self.data.ReleaseSelectionAccess.assert_not_called()
                self.assertIn("diagnostics_before", self.result["loft_scope"])

    def test_access_refusal_is_not_a_verified_release(self):
        self.data.AccessSelections.return_value = False
        with self.assertRaisesRegex(ValueError, "access refused"):
            self.run_check()
        self.data.ReleaseSelectionAccess.assert_not_called()
        self.assertFalse(self.result["loft_scope"]["released"])
        self.assertTrue(self.result["attempted"])

    def test_health_is_visible_when_scope_verified(self):
        from swcli.cli import _print_action_result
        payload = dict(ok=True, action="document.verify-loft-scope", needs_rebuild=0,
                       loft_scope=dict(identity_verified=True, stamp_after=288),
                       diagnostics=dict(healthy=False, truncated=False, scanned_feature_count=29,
                                        issue_count=1, issues=[dict(index=26, name="L", type="BlendCut",
                                                                   severity="error", code=1)]))
        with patch("builtins.print") as output:
            _print_action_result(payload, False)
        text = str(output.call_args_list)
        for field in ("stamp_after", "288", "BlendCut", "error"):
            self.assertIn(field, text)
