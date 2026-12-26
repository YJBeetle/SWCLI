"""F17 transaction, negative controls and public paths; all native objects are fakes."""
from contextlib import ExitStack
from copy import deepcopy
import math
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swcli import PROTOCOL_VERSION
from swcli.cli import build_parser, _typed_operation
from swcli.fillet_radius_contract import OPERATION, area, volume
from swcli.hosts import windows_fillet_radius_edit as edit
from swcli.operation_schemas import OPERATION_CATALOG, validate_operation_request
from swcli.result_schemas import OperationResultInvalid, validate_operation_result
from swcli.sdk._generated import FeatureOperations

CONTEXT = dict(document_id="d-abc123", expected_update_stamp=12, lease_id="l-abcdefghjkmn")
PARAMS = dict(feature_id="f-abc123", radius_mm=3)
SMALL_RADII = (0.1, 0.15, 0.17321, 0.2, 0.25, 0.3)
OUTSIDE_RADII = (math.nextafter(0.1, 0), math.nextafter(0.3, 1), 0.4, 1.49999, 2.49999)
NONFINITE = (math.nan, math.inf, -math.inf)


def geometry(radius):
    return dict(radius_mm=radius, volume_mm3=volume(radius), area_mm2=area(radius), face_count=7,
                edge_count=15, vertex_count=10, tangent_sample_count=6, complete=True,
                adjacency_verified=True, tangency_verified=True)


class Data:
    Type = 0
    ConicTypeForCrossSectionProfile = 0
    GetEdgeCount = 1
    GetLoopCount = GetFeatureCount = GetHoldLineCount = GetSetbackVerticesCount = 0
    AsymmetricFillet = IsMultipleRadius = ConstantWidth = CurvatureContinuous = False
    EnablePartialEdgeParameters = PropagateToTangentFaces = False

    def __init__(self, edge):
        self.GetFaceCount = Mock(return_value=0)
        self.Edges = [edge]
        self.radius = .002
        self.setter_calls = 0
        self.setter_error = None
        self.AccessSelections = Mock(return_value=True)
        self.ReleaseSelectionAccess = Mock(spec=[], return_value=None)

    @property
    def DefaultRadius(self):
        return self.radius

    @DefaultRadius.setter
    def DefaultRadius(self, value):
        self.setter_calls += 1
        if self.setter_error:
            raise RuntimeError(self.setter_error)
        self.radius = value


class FilletRadiusTransactionTests(unittest.TestCase):
    def setUp(self):
        self.app = NS(IsSame=lambda a, b: int(a is b))
        self.body = object()
        self.supports = (NS(GetBody=self.body), NS(GetBody=self.body))
        self.edge = NS(GetBody=self.body, GetTwoAdjacentFaces2=self.supports)
        self.data = Data(self.edge)
        self.feature = NS(GetTypeName2="Fillet", GetDefinition=lambda: self.data, ModifyDefinition=Mock(return_value=True))
        self.selection = Mock(return_value=0)
        self.document = NS(IsOpenedReadOnly=False, IsOpenedViewOnly=False, GetType=1,
                           GetConfigurationCount=1, GetConfigurationNames=["Default"], Extension=object(),
                           SelectionManager=NS(GetSelectedObjectCount2=self.selection), EditRebuild3=Mock(spec=[], return_value=True))
        self.binding = edit.FilletEditBinding(self.feature, self.document, "Default", "writer", CONTEXT["lease_id"],
                                               b"edge", (b"x", b"y"), (self.feature,))
        self.before = dict(configuration="Default", update_stamp=12, modified=False, editing=False)
        self.check = Mock()
        self.result = {}
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(edit, "_null_dispatch", return_value=None))
        self.typed = stack.enter_context(patch.object(edit, "_radius_accessors",
            side_effect=lambda data: (lambda: data.DefaultRadius, lambda metres: setattr(data, "DefaultRadius", metres))))
        self.host = stack.enter_context(patch.object(edit, "supported_host", return_value=True))
        stack.enter_context(patch.object(edit, "_list_features", return_value=[self.feature]))
        stack.enter_context(patch.object(edit, "_single_body", return_value=self.body))
        self.diagnose = stack.enter_context(patch.object(edit, "diagnose"))
        stack.enter_context(patch.object(edit, "_running_command", return_value={"ui_active": False}))
        self.resolve = stack.enter_context(patch.object(edit, "resolve_verified_reference", side_effect=lambda ext, ref:
            {b"edge": self.edge, b"x": self.supports[0], b"y": self.supports[1]}[ref]))
        self.geometry = stack.enter_context(patch.object(edit, "observe_fillet_geometry", side_effect=lambda a, d, r: geometry(r)))

        def state(*args):
            value = dict(self.before)
            if self.feature.ModifyDefinition.called and self.feature.ModifyDefinition.return_value is True:
                value.update(update_stamp=14, modified=True)
                if self.data.AccessSelections.call_count == 2:
                    value["update_stamp"] += 2 if self.data.ReleaseSelectionAccess.called else 1
            elif self.data.AccessSelections.call_count > self.data.ReleaseSelectionAccess.call_count:
                value["update_stamp"] += 1
            return value, None, self.document
        self.state = stack.enter_context(patch.object(edit, "_state", side_effect=state))

    def run_edit(self, **changes):
        arguments = dict(binding=self.binding, radius_mm=3, expected_update_stamp=12,
                         check_target=self.check, consume=lambda: setattr(self.binding, "consumed", True), result=self.result)
        arguments.update(changes)
        return edit.edit_fillet_radius(self.app, self.document, self.feature, **arguments)

    def receipt(self, ok=True, error=None):
        return dict(self.result, ok=ok, action=OPERATION, **PARAMS,
                    document=dict(title="Part", path="", type=1, modified=True, update_stamp=16),
                    **({"error": dict(type="NativeFailure", message=error)} if error else {}))

    def bind_pair(self):
        self.binding.reopened = True
        self.binding.second_edge_reference = b"edge-"
        self.binding.second_support_references = (b"x-", b"y-")
        negative = (NS(GetBody=self.body), NS(GetBody=self.body))
        self.other_edge = NS(GetBody=self.body, GetTwoAdjacentFaces2=negative[::-1])
        self.data.GetEdgeCount = 2
        self.data.Edges = [self.other_edge, self.edge]
        self.refs = {b"edge": self.edge, b"x": self.supports[0], b"y": self.supports[1],
                     b"edge-": self.other_edge, b"x-": negative[0], b"y-": negative[1]}
        self.resolve.side_effect = lambda ext, ref: self.refs[ref]
        for face, role in zip(self.supports + negative, ("x+", "y+", "x-", "y-")):
            face.role = role
        self.edge.sign, self.other_edge.sign = 1, -1
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(edit, "observe_edge_geometry", side_effect=lambda edge:
            dict(curve_kind="line", parameter_data=dict(start_point_mm=[20*edge.sign, 15*edge.sign, 10],
                                                       end_point_mm=[20*edge.sign, 15*edge.sign, 0]))))
        stack.enter_context(patch.object(edit, "_geometry", side_effect=lambda face:
            dict(surface_kind="plane", surface_geometry=face.role)))
        stack.enter_context(patch.object(edit, "_plane_role", side_effect=lambda role: role))
        self.existing = stack.enter_context(patch.object(edit, "observe_existing_pair", return_value=(
            dict(radius_mm=2, paired=True), frozenset(((1, 1), (-1, -1))))))
        self.geometry.side_effect = lambda a, d, r, **kw: dict(radius_mm=r, **kw)

    def test_reopened_pair_matches_by_identity_and_role_in_any_order(self):
        self.bind_pair()
        self.run_edit(radius_mm=0.2)
        for stage in ("before", "after"):
            self.assertEqual(self.result[stage]["definition"]["edge_count"], 2)
            self.assertTrue(self.result[stage]["geometry"]["paired"])
        self.assertEqual(self.data.setter_calls, 1)
        self.feature.ModifyDefinition.assert_called_once()

    def test_pair_bound_to_different_cylinders_blocks_setter(self):
        self.bind_pair()
        self.existing.return_value = ({}, frozenset(((1, 1), (-1, 1))))
        with self.assertRaisesRegex(edit._FeatureError, "reopened source edge differs"):
            self.run_edit()
        self.assertEqual(self.data.setter_calls, 0)
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_reversed_pair_binds_preflight_order_for_postflight(self):
        self.bind_pair()
        self.binding.edge_reference, self.binding.second_edge_reference = b"edge-", b"edge"
        self.binding.support_references, self.binding.second_support_references = (b"x-", b"y-"), (b"x", b"y")
        self.run_edit()
        self.geometry.assert_called_once_with(self.app, self.document, 3, paired=True,
                                              first_corner=(-1, -1), second_corner=(1, 1))

    def test_pair_missing_reopen_or_incomplete_references_never_access_definition(self):
        self.bind_pair()
        for change in (dict(reopened=False), dict(second_edge_reference=None),
                       dict(second_support_references=(b"x-",))):
            with self.subTest(change=change), patch.dict(vars(self.binding), change), self.assertRaises(edit._FeatureError):
                self.run_edit()
        self.data.AccessSelections.assert_not_called()

    def test_pair_wrong_roles_alias_missing_or_foreign_edges_prevent_setter(self):
        self.bind_pair()
        changes = ((self.binding, dict(second_support_references=(b"y-", b"x-"))),
                   (self.binding, dict(second_edge_reference=b"edge")),
                   (self.other_edge, dict(sign=1)), (self.other_edge, dict(GetBody=object())),
                   (self.data, dict(Edges=[self.edge, self.edge])), (self.data, dict(GetEdgeCount=1)),
                   (self.data, dict(Edges=[self.edge])))
        for target, change in changes:
            with self.subTest(change=change), patch.dict(vars(target), change), self.assertRaises(edit._FeatureError):
                self.run_edit()
        self.assertEqual(self.data.setter_calls, 0)
        self.assertEqual(self.data.ReleaseSelectionAccess.call_count, len(changes))
        self.feature.ModifyDefinition.assert_not_called()

    def test_sharing_both_supports_rejected_before_access(self):
        self.bind_pair()
        self.binding.second_support_references = self.binding.support_references
        with self.assertRaisesRegex(edit._FeatureError, "invalid shared fillet supports"):
            self.run_edit()
        self.data.AccessSelections.assert_not_called()
        self.feature.ModifyDefinition.assert_not_called()

    def test_forged_shared_plane_does_not_authorize_a_diagonal_edit(self):
        self.bind_pair()
        self.binding.second_support_references = (b"x-", b"y")
        with self.assertRaisesRegex(edit._FeatureError, "reopened source edge differs"):
            self.run_edit()
        self.assertEqual(self.data.setter_calls, 0)
        self.feature.ModifyDefinition.assert_not_called()
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_pair_swapping_reference_roles_after_commit_is_partial(self):
        self.bind_pair()

        def swap(*args):
            for key in (b"edge", b"x", b"y"):
                self.refs[key], self.refs[key+b"-"] = self.refs[key+b"-"], self.refs[key]
            return True

        self.feature.ModifyDefinition.side_effect = swap
        with self.assertRaisesRegex(edit._FeatureError, "fillet edge order changed"):
            self.run_edit()
        self.assertTrue(self.result["mutation"]["committed"])
        self.assertNotIn("after", self.result)
        self.feature.ModifyDefinition.assert_called_once()
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_pair_losing_second_edge_after_commit_is_partial(self):
        self.bind_pair()
        def commit(*args):
            self.data.Edges = [self.edge, object()]
            return True
        self.feature.ModifyDefinition.side_effect = commit
        with self.assertRaisesRegex(edit._FeatureError, "original edge"):
            self.run_edit()
        self.assertTrue(self.result["mutation"]["committed"])
        self.assertTrue(self.result["ticket_consumed"])
        self.assertNotIn("after", self.result)
        self.feature.ModifyDefinition.assert_called_once()
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_reopened_swapped_supports_reject_before_setter(self):
        self.binding.reopened = True
        self.binding.support_references = (b"y", b"x")
        edge = dict(curve_kind="line", parameter_data=dict(start_point_mm=[20,15,0], end_point_mm=[20,15,10]))
        with patch.object(edit, "observe_edge_geometry", return_value=edge), patch.object(
                edit, "_geometry", return_value=dict(surface_kind="plane", surface_geometry={})), patch.object(
                edit, "_plane_role", return_value="y+"), self.assertRaisesRegex(Exception, "support role"):
            self.run_edit()
        self.assertFalse(self.result["mutation"]["setter_attempted"])
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_single_setter_commit_and_fresh_postflight_access(self):
        self.run_edit()
        self.assertEqual(self.data.setter_calls, 1)
        self.feature.ModifyDefinition.assert_called_once_with(self.data, self.document, None)
        self.assertEqual(self.data.AccessSelections.call_count, 2)
        self.data.ReleaseSelectionAccess.assert_called_once()  # not on committed old data
        self.document.EditRebuild3.assert_called_once()
        self.assertEqual([c.args[0] for c in self.check.call_args_list], [12, 12, 13, 13, 13, 14, 15, 15, 16, 16])
        self.assertTrue(self.binding.consumed)
        self.assertTrue(all(self.result["mutation"].values()))
        self.assertEqual(self.result["after"]["geometry"], geometry(3))
        validate_operation_result(OPERATION, self.receipt())

    def test_saved_successor_rechecks_previous_radius(self):
        self.binding.source_radius_mm = 1.5
        self.data.radius = .0015
        self.run_edit()
        self.assertEqual(self.result["before"]["geometry"], geometry(1.5))
        result = dict(self.receipt(), expected_radius_mm=1.5)
        validate_operation_result(OPERATION, result)
        for bad in (self.receipt(), dict(result, expected_radius_mm=2.5)):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OPERATION, bad)

    def test_small_saved_source_and_new_target_are_independently_verified(self):
        self.binding.source_radius_mm = 0.17321
        self.data.radius = 0.17321 / 1000
        self.run_edit(radius_mm=0.25)
        self.assertEqual(self.data.setter_calls, 1)
        self.assertEqual(self.data.radius, 0.00025)
        self.assertEqual(self.result["before"]["geometry"], geometry(0.17321))
        self.assertEqual(self.result["after"]["geometry"], geometry(0.25))
        result = dict(self.receipt(), expected_radius_mm=0.17321, radius_mm=0.25)
        validate_operation_result(OPERATION, result)
        for change in (dict(expected_radius_mm=0.17), dict(radius_mm=0.251)):
            with self.subTest(change=change), self.assertRaises(OperationResultInvalid):
                validate_operation_result(OPERATION, dict(result, **change))

    def test_saved_successor_rejects_native_radius_drift(self):
        self.binding.source_radius_mm = 1.5
        with self.assertRaisesRegex(Exception, "fillet radius differs"):
            self.run_edit()
        self.assertEqual(self.data.setter_calls, 0)
        self.feature.ModifyDefinition.assert_not_called()

    def test_fractional_targets_are_bound_to_the_committed_geometry(self):
        for radius in (*SMALL_RADII, 1.5, 2.5):
            with self.subTest(radius=radius):
                case = FilletRadiusTransactionTests()
                self.addCleanup(case.doCleanups)
                case.setUp()
                validate_operation_request(OPERATION, dict(PARAMS, radius_mm=radius), **CONTEXT)
                case.run_edit(radius_mm=radius)
                case.feature.ModifyDefinition.assert_called_once()
                self.assertEqual(case.data.setter_calls, 1)
                self.assertEqual(case.result["after"]["geometry"], geometry(radius))
                validate_operation_result(OPERATION, dict(case.receipt(), radius_mm=radius))
                with self.assertRaises(OperationResultInvalid):
                    validate_operation_result(OPERATION, case.receipt())

    def test_rollback_must_advance_exactly_one_stamp_before_setter(self):
        normal = self.state.side_effect
        for delta in (-1, 1, 2):
            def drift(*args):
                value, edit_doc, active = normal(*args)
                if value["update_stamp"] == 13:
                    value["update_stamp"] += delta
                return value, edit_doc, active
            self.state.side_effect = drift
            with self.subTest(delta=delta), self.assertRaisesRegex(edit._FeatureError, "context changed"):
                self.run_edit()
            self.assertEqual(self.data.setter_calls, 0)
            self.feature.ModifyDefinition.assert_not_called()

    def test_postflight_stamp_drift_after_release_is_not_success(self):
        normal = self.state.side_effect
        def drift(*args):
            value, doc, active = normal(*args)
            if value["update_stamp"] == 16:
                value["update_stamp"] = 17
            return value, doc, active
        self.state.side_effect = drift
        with self.assertRaisesRegex(edit._FeatureError, "context changed"):
            self.run_edit()
        self.assertTrue(self.result["mutation"]["committed"])
        self.assertNotIn("after", self.result)
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_expired_lease_after_setter_never_commits(self):
        self.check.side_effect = [None] * 4 + [edit._FeatureError("DocumentLeaseConflict", "lease expired")]
        with self.assertRaisesRegex(edit._FeatureError, "lease expired"):
            self.run_edit()
        self.assertEqual(self.data.setter_calls, 1)
        self.assertTrue(self.binding.consumed)
        self.feature.ModifyDefinition.assert_not_called()
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_all_unproved_modes_and_counts_reject_before_setter(self):
        changes = (("Type", 1), ("Type", False), ("ConicTypeForCrossSectionProfile", 1),
                   ("GetEdgeCount", 2), ("GetLoopCount", 1),
                   ("GetFeatureCount", 1), ("GetHoldLineCount", 1), ("GetSetbackVerticesCount", 1),
                   ("AsymmetricFillet", True), ("IsMultipleRadius", True), ("ConstantWidth", True),
                   ("CurvatureContinuous", True), ("EnablePartialEdgeParameters", True),
                   ("PropagateToTangentFaces", True), ("AsymmetricFillet", 0))
        for key, value in changes:
            with self.subTest(member=key, value=value):
                old = getattr(self.data, key)
                setattr(self.data, key, value)
                with self.assertRaises(edit._FeatureError):
                    self.run_edit()
                setattr(self.data, key, old)
                self.assertFalse(self.binding.consumed)
                self.assertFalse(self.result["mutation"]["may_have_changed"])
        self.assertEqual(self.data.setter_calls, 0)
        self.feature.ModifyDefinition.assert_not_called()

    def test_face_list_required_and_strict_before_setter(self):
        for count in (True, False, 1, -1, None):
            with self.subTest(count=count):
                self.data.GetFaceCount.reset_mock()
                self.data.GetFaceCount.return_value = count
                with self.assertRaises(edit._FeatureError):
                    self.run_edit()
                self.data.GetFaceCount.assert_called_once_with(0)
                self.assertEqual(self.data.setter_calls, 0)

    def test_unknown_getter_is_not_defaulted(self):
        self.data.GetFaceCount = lambda which: (_ for _ in ()).throw(AttributeError("unavailable"))
        with self.assertRaises(AttributeError):
            self.run_edit()
        self.assertEqual(self.data.setter_calls, 0)
        self.assertFalse(self.binding.consumed)

    def test_support_aliases_refused_before_setter(self):
        self.resolve.side_effect = lambda ext, ref: self.edge if ref == b"edge" else self.supports[0]
        with self.assertRaisesRegex(edit._FeatureError, "repeated"):
            self.run_edit()
        self.assertFalse(self.binding.consumed)
        self.assertEqual(self.data.setter_calls, 0)
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_asymmetric_edge_identity_refused_before_setter(self):
        proxy = object()
        self.data.Edges = [proxy]
        self.app.IsSame = lambda a, b: int(a is b or (a is self.edge and b is proxy))
        with self.assertRaisesRegex(edit._FeatureError, "asymmetric"):
            self.run_edit()
        self.assertEqual(self.data.setter_calls, 0)
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_support_enumeration_order_is_irrelevant(self):
        self.edge.GetTwoAdjacentFaces2 = self.supports[::-1]
        self.run_edit()
        self.assertTrue(self.result["mutation"]["committed"])

    def test_wrong_edge_or_support_never_uses_coordinate_fallback(self):
        for ref in (b"edge", b"x", b"y"):
            with self.subTest(reference=ref):
                self.resolve.side_effect = lambda ext, value: (object() if value == ref else
                    {b"edge": self.edge, b"x": self.supports[0], b"y": self.supports[1]}[value])
                with self.assertRaises(edit._FeatureError):
                    self.run_edit()
                self.assertFalse(self.binding.consumed)
        self.assertEqual(self.data.setter_calls, 0)

    def test_stale_stamp_invalid_radius_and_unsupported_host_have_no_access(self):
        for value in (0, -1, True, *NONFINITE, *OUTSIDE_RADII, 2, 2.999, 30, 1e300):
            with self.subTest(value=value), self.assertRaises(edit._FeatureError):
                self.run_edit(radius_mm=value)
        with self.assertRaises(edit._FeatureError):
            self.run_edit(expected_update_stamp=11)
        self.host.return_value = False
        with self.assertRaises(edit._FeatureError):
            self.run_edit()
        self.data.AccessSelections.assert_not_called()
        self.assertEqual(self.data.setter_calls, 0)

    def test_readonly_selection_dirty_and_multiple_configuration_preserved(self):
        for key, value in (("IsOpenedReadOnly", True), ("IsOpenedViewOnly", True),
                           ("GetConfigurationCount", 2), ("GetConfigurationCount", True)):
            old = getattr(self.document, key)
            setattr(self.document, key, value)
            with self.subTest(key=key), self.assertRaises(edit._FeatureError):
                self.run_edit()
            setattr(self.document, key, old)
            self.assertFalse(self.result["mutation"]["may_have_changed"])
        self.selection.return_value = 2
        with self.assertRaises(edit._FeatureError):
            self.run_edit()
        self.assertFalse(self.result["mutation"]["may_have_changed"])
        self.selection.return_value = 0
        self.before["modified"] = True
        with self.assertRaises(edit._FeatureError):
            self.run_edit()
        self.data.AccessSelections.assert_not_called()

    def test_late_lease_or_stamp_race_rejects_and_releases_without_consuming(self):
        self.check.side_effect = [None, None, edit._FeatureError("DocumentUpdateConflict", "race")]
        with self.assertRaisesRegex(edit._FeatureError, "race"):
            self.run_edit()
        self.assertEqual(self.data.setter_calls, 0)
        self.data.ReleaseSelectionAccess.assert_called_once()
        self.assertFalse(self.binding.consumed)
        self.assertFalse(self.result["mutation"]["may_have_changed"])

    def test_radius_visible_only_after_commit(self):
        def get(data):
            return data.radius if self.feature.ModifyDefinition.called else .002
        with patch.object(Data, "DefaultRadius", property(get, Data.DefaultRadius.fset)):
            self.run_edit()
        self.assertEqual(self.data.setter_calls, 1)
        self.feature.ModifyDefinition.assert_called_once()
        self.geometry.assert_called_with(self.app, self.document, 3)

    def test_ignored_radius_fails_fresh_definition_without_second_write(self):
        with patch.object(Data, "DefaultRadius", property(lambda data: .002, Data.DefaultRadius.fset)):
            with self.assertRaisesRegex(edit._FeatureError, "radius differs at definition"):
                self.run_edit()
        self.feature.ModifyDefinition.assert_called_once()
        self.assertEqual(self.data.setter_calls, 1)
        self.assertTrue(self.result["ticket_consumed"])
        self.assertTrue(self.result["mutation"]["may_have_changed"])
        self.data.ReleaseSelectionAccess.assert_called_once()

    def test_unknown_staged_radius_never_commits(self):
        for value in (None, True, .0015, .0025, .00201, .004, float("nan")):
            with self.subTest(value=value):
                case = FilletRadiusTransactionTests()
                self.addCleanup(case.doCleanups)
                case.setUp()
                case.typed.side_effect = lambda data: (Mock(side_effect=[.002, value]), Mock(return_value=None))
                with self.assertRaisesRegex(edit._FeatureError, "immediately after setter"):
                    case.run_edit()
                case.feature.ModifyDefinition.assert_not_called()

    def test_setter_exception_keeps_first_error_and_burns_ticket(self):
        self.data.setter_error = "setter first"
        self.data.ReleaseSelectionAccess.side_effect = RuntimeError("cleanup second")
        with self.assertRaisesRegex(RuntimeError, "setter first"):
            self.run_edit()
        self.assertEqual(self.data.setter_calls, 1)
        self.feature.ModifyDefinition.assert_not_called()
        self.assertTrue(self.binding.consumed)
        self.assertTrue(self.result["mutation"]["may_have_changed"])
        self.assertEqual(self.result["cleanup_errors"][0]["error"], "cleanup second")
        self.assertIsNone(self.result["rollback_restored"])

    def test_false_nonbool_or_exceptional_access_burns_without_speculative_release(self):
        for value in (False, None, 1):
            self.binding.consumed = False
            self.data.AccessSelections.reset_mock()
            self.data.AccessSelections.return_value = value
            with self.subTest(value=value), self.assertRaises(edit._FeatureError):
                self.run_edit()
            self.assertTrue(self.binding.consumed)
            self.assertIsNone(self.result["rollback_restored"])
        self.data.ReleaseSelectionAccess.assert_not_called()
        self.assertEqual(self.data.setter_calls, 0)

    def test_uncertain_commit_is_never_released_retried_or_rebuilt(self):
        for value in (False, None, 1):
            self.binding.consumed = False
            self.data.AccessSelections.reset_mock()
            self.data.radius = .002
            self.feature.ModifyDefinition.return_value = value
            with self.subTest(value=value), self.assertRaises(edit._FeatureError):
                self.run_edit()
            self.assertTrue(self.result["mutation"]["commit_attempted"])
            self.assertFalse(self.result["mutation"]["committed"])
            self.assertIsNone(self.result["rollback_restored"])
        self.data.ReleaseSelectionAccess.assert_not_called()
        self.document.EditRebuild3.assert_not_called()

    def test_postflight_geometry_or_diagnostic_failure_is_partial_not_success(self):
        self.geometry.side_effect = [geometry(2), RuntimeError("wrong adjacency")]
        with self.assertRaisesRegex(RuntimeError, "wrong adjacency"):
            self.run_edit()
        self.assertTrue(self.result["mutation"]["committed"])
        self.assertTrue(self.binding.consumed)
        self.assertNotIn("after", self.result)
        validate_operation_result(OPERATION, self.receipt(False, "wrong adjacency"))

    def test_second_edit_under_current_stamp_is_refused(self):
        self.run_edit()
        with self.assertRaisesRegex(edit._FeatureError, "authority"):
            self.run_edit(expected_update_stamp=14)
        self.assertEqual(self.data.setter_calls, 1)
        self.feature.ModifyDefinition.assert_called_once()

    def test_native_identity_unknown_status_is_rejected(self):
        self.app.IsSame = lambda a, b: True
        with self.assertRaises(edit._FeatureError):
            self.run_edit()
        self.data.AccessSelections.assert_not_called()


class FilletRadiusPublicTests(unittest.TestCase):
    def test_cli_sdk_and_mcp_forward_same_operation_and_context(self):
        for radius in (*SMALL_RADII, 1.5, 2.5, 3):
            with self.subTest(radius=radius):
                self.check_routes(dict(PARAMS, radius_mm=radius))

    def test_followup_routes(self):
        self.check_routes(dict(PARAMS, expected_radius_mm=1.5))
        self.check_routes(dict(PARAMS, expected_radius_mm=0.1, radius_mm=0.17321))
        self.check_routes(dict(PARAMS, expected_radius_mm=0.3, radius_mm=2.5))

    def check_routes(self, params):
        args = build_parser().parse_args(["feature", "set-fillet-radius", params["feature_id"], "--radius-mm", str(params["radius_mm"]),
                                        *(["--expected-radius-mm", str(params["expected_radius_mm"])] if "expected_radius_mm" in params else []),
                                        "--document", CONTEXT["document_id"], "--if-update-stamp", "12",
                                        "--lease", CONTEXT["lease_id"], "--json"])
        self.assertEqual(_typed_operation(args), (OPERATION, params, True, *CONTEXT.values()))
        from jsonschema import Draft202012Validator
        Draft202012Validator(OPERATION_CATALOG[OPERATION].parameters).validate(params)
        validate_operation_request(OPERATION, params, **CONTEXT)
        client = Mock()
        FeatureOperations(client).set_fillet_radius(**params, **CONTEXT)
        client._execute.assert_called_once_with(OPERATION, params, request_id=None, **CONTEXT)
        from swcli.mcp import DaemonBridge
        with patch("swcli.mcp.DaemonManager") as manager, patch("swcli.mcp.call_daemon") as transport:
            transport.return_value = dict(api_version=PROTOCOL_VERSION, request_id="f17", success=False,
                                          duration_ms=0, error=dict(code="DocumentUpdateConflict", message="stale"))
            bridge = DaemonBridge(session_id="f17")
            reply = bridge.call("execute", dict(operation=OPERATION, parameters=params, request_id="f17", **CONTEXT))
            self.assertFalse(reply["success"])
            self.assertEqual(reply["error"]["code"], "DocumentUpdateConflict")
            self.assertEqual(reply["request_id"], "f17")
            transport.assert_called_once()
            self.assertEqual(transport.call_args.kwargs["request_id"], "f17")
            self.assertEqual(transport.call_args.args, (OPERATION, params))
            for key, value in CONTEXT.items():
                self.assertEqual(transport.call_args.kwargs[key], value)
            manager.return_value.start.assert_not_called()
        self.assertFalse(OPERATION_CATALOG[OPERATION].temporary_activation)

    def test_request_schema_and_runtime_reject_negative_controls(self):
        from jsonschema import Draft202012Validator
        schema = Draft202012Validator(OPERATION_CATALOG[OPERATION].parameters)
        for field in ("radius_mm", "expected_radius_mm"):
            for radius in (0, -1, True, *OUTSIDE_RADII, 3.00001, 30, "3", None, *NONFINITE):
                with self.subTest(field=field, radius=radius):
                    bad = dict(PARAMS, **{field: radius})
                    self.assertFalse(schema.is_valid(bad))
                    with self.assertRaises(ValueError):
                        validate_operation_request(OPERATION, bad, **CONTEXT)
        bad = dict(PARAMS, radius_mm=2)
        self.assertFalse(schema.is_valid(bad))
        with self.assertRaises(ValueError):
            validate_operation_request(OPERATION, bad, **CONTEXT)
        for params in (PARAMS, dict(PARAMS, radius_mm=0.15)):
            for key in CONTEXT:
                for value in (None, True, "active", -1):
                    with self.subTest(params=params, key=key, value=value), self.assertRaises(ValueError):
                        validate_operation_request(OPERATION, params, **dict(CONTEXT, **{key: value}))
        with self.assertRaises(ValueError):
            validate_operation_request(OPERATION, dict(PARAMS, force=True), **CONTEXT)

    def test_change_must_exceed_both_radius_tolerances_in_either_direction(self):
        for source, target in ((0.25, 0.25002), (0.25002, 0.25), (0.1, 0.100019), (0.2, 0.2)):
            with self.subTest(source=source, target=target), self.assertRaises(ValueError):
                validate_operation_request(OPERATION, dict(PARAMS, expected_radius_mm=source,
                                                           radius_mm=target), **CONTEXT)
        validate_operation_request(OPERATION, dict(PARAMS, expected_radius_mm=0.25, radius_mm=0.250021), **CONTEXT)

    def test_result_schema_rejects_false_success_and_inconsistent_failure(self):
        result = dict(ok=False, action=OPERATION, **PARAMS, native_acceptance=False,
                      mutation={key: False for key in edit.MUTATION_KEYS}, ticket_consumed=False,
                      rollback_restored=True, cleanup_errors=[], error=dict(type="Refused", message="no authority"))
        validate_operation_result(OPERATION, result)
        for key in ("setter_attempted", "commit_attempted", "committed"):
            bad = deepcopy(result)
            bad["mutation"][key] = True
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OPERATION, bad)
        for key, value in (("native_acceptance", True), ("ok", True), ("mutation", {})):
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(OPERATION, dict(result, **{key: value}))


if __name__ == "__main__":
    unittest.main()

class TypedRadiusTests(unittest.TestCase):
    def test_dispatch_property_id_and_double_metres(self):
        com = NS(MakeIID=Mock(return_value="fillet"), IID_IDispatch="dispatch",
                 DISPATCH_PROPERTYGET=2, DISPATCH_PROPERTYPUT=4, VT_R8=5, VT_VOID=24)
        obj = Mock()
        dispatch = obj._oleobj_.QueryInterface.return_value
        dispatch.InvokeTypes.side_effect = [.002, None, .002]
        with patch.dict("sys.modules", pythoncom=com):
            get, put = edit._radius_accessors(obj)
            self.assertEqual(get(), .002)
            self.assertIsNone(put(.0015))
            self.assertEqual(get(), .002)
        obj._oleobj_.QueryInterface.assert_called_once_with("fillet", "dispatch")
        self.assertEqual(dispatch.InvokeTypes.call_count, 3)
        self.assertEqual(dispatch.InvokeTypes.call_args_list[1].args,
                         (2, 0, 4, (24, 0), ((5, 1),), .0015))
