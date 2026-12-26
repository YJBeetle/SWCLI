"""Paired creation must bind both stock edges and report partial writes."""

import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from swcli.fillet_radius_contract import decode_references, volume
from swcli.hosts import windows_paired_fillet as pair
from swcli.hosts import windows_fillet_radius_edit as edit
from swcli.hosts.windows_fillets import _CHAMFER_BOX_LINES


class PairedFilletTests(unittest.TestCase):
    def stub(self, module, name, **kwargs):
        mock = Mock(**kwargs)
        patcher = patch.object(module, name, mock)
        patcher.start()
        self.addCleanup(patcher.stop)
        return mock

    def setUp(self):
        self.body = object()
        self.selected = []
        self.selection = NS(
            GetSelectedObjectCount2=lambda mark: len(self.selected),
            GetSelectedObjectMark=lambda i: 1, GetSelectedObjectType3=lambda i, m: 1,
            GetSelectedObject6=lambda i, m: self.selected[i-1], CreateSelectData=NS())
        self.stamp = 10
        self.release = Mock()
        self.definition = NS(Initialize=lambda n: True, AccessSelections=Mock(return_value=True),
                             ReleaseSelectionAccess=lambda: self.release(), Type=0, GetEdgeCount=2, GetFaceCount=lambda i: 0,
                             GetLoopCount=0, GetFeatureCount=0, GetHoldLineCount=0, GetSetbackVerticesCount=0,
                             AsymmetricFillet=False, IsMultipleRadius=False, ConstantWidth=False,
                             CurvatureContinuous=False, EnablePartialEdgeParameters=False)
        self.feature = NS(Name="Fillet1", GetTypeName2="Fillet", GetDefinition=self.definition)
        self.tree = []

        def create(data):
            self.assertIs(data, self.definition)
            self.stamp += 1
            self.tree.append(self.feature)
            return self.feature

        self.create = Mock(side_effect=create)
        self.doc = NS(GetType=1, GetConfigurationCount=1, GetConfigurationNames=["Default"],
                      IsOpenedReadOnly=False, IsOpenedViewOnly=False, GetSaveFlag=True,
                      GetUpdateStamp=lambda: self.stamp, SketchManager=NS(ActiveSketch=None),
                      ConfigurationManager=NS(ActiveConfiguration=NS(Name="Default")), Extension=object(),
                      SelectionManager=self.selection, FeatureManager=NS(
                          CreateDefinition=lambda kind: self.definition, CreateFeature=self.create),
                      ClearSelection2=Mock(side_effect=lambda _: self.selected.clear()), EditRebuild3=True)
        self.app = NS(IsSame=lambda a, b: int(a is b), ActiveDoc=self.doc)
        self.stub(pair, "supported_host", return_value=True)
        self.stub(pair, "_running_command", return_value={"ui_active": False})
        self.stub(pair, "_list_features", return_value=self.tree)
        self.stub(pair, "diagnose")
        self.stub(pair, "_diagnose_features", return_value=dict(healthy=True, truncated=False))
        self.stub(pair, "_volume", return_value=12000)
        self.geometry = self.stub(pair, "observe_fillet_geometry", return_value=dict(volume_mm3=volume(2, paired=True)))
        self.stub(edit, "_null_dispatch", return_value=None)
        self.stub(edit, "observe_edge_geometry", side_effect=lambda edge: edge.row)
        self.refs = {b"fillet": self.feature}
        bindings = []
        self.rows = []
        for i, (a, b) in enumerate(sorted(_CHAMFER_BOX_LINES)):
            row = dict(curve_kind="line", parameter_data=dict(start_point_mm=a, end_point_mm=b))
            self.rows.append(row)
            edge = NS(GetBody=self.body, row=row)
            edge.Select4 = Mock(side_effect=lambda append, data, e=edge: self.selected.append(e) or True)
            raw = f"edge{i}".encode()
            self.refs[raw] = edge
            bindings.append(pair.EdgeBinding(edge, self.body, raw))
        self.first, self.second = bindings[-1], bindings[0]
        for binding, sign in ((self.first, "+"), (self.second, "-")):
            binding.edge.faces = [object(), object()]
            for face, role in zip(binding.edge.faces, ("x"+sign, "y"+sign)):
                self.refs[role.encode()] = face
        self.definition.Edges = [self.second.edge, self.first.edge]
        self.stub(pair, "observe_part_edges_with_handles", return_value=(
            dict(ok=True, edges=self.rows, edge_count=12), bindings))

        def capture(obj):
            return next(k for k, v in self.refs.items() if obj is v)

        self.stub(pair, "capture_verified_reference", side_effect=lambda a, e, obj: capture(obj))
        self.stub(edit, "resolve_verified_reference", side_effect=lambda e, raw: self.refs[raw])
        for module in (pair, edit):
            self.stub(module, "_single_body", return_value=self.body)
            self.stub(module, "adjacent_faces", side_effect=lambda a, e, b: e.faces)
            self.stub(module, "_geometry", side_effect=lambda f: dict(
                surface_kind="plane", surface_geometry=capture(f).decode()))
            self.stub(module, "_plane_role", side_effect=lambda g: g)
        self.guard = Mock()

    def invoke(self, **changes):
        args = dict(app=self.app, document=self.doc, binding=self.first, second_binding=self.second,
                    radius_mm=2, expected_update_stamp=10, check_target=self.guard)
        return pair.create_paired_fillet(**dict(args, **changes))

    def test_success_reversed_definition_keeps_original_roles(self):
        result, feature = self.invoke()
        self.assertTrue(result["ok"], result)
        self.assertIs(feature, self.feature)
        self.assertEqual(result["verification"], dict(passed=True, radius_mm=2, edge_count=2,
                                                    profile="circular", tangent_propagation=False))
        refs = decode_references(result["references"])
        self.assertEqual(len(refs), 7)
        self.assertEqual(refs["edge"], self.first.reference)
        self.assertEqual(refs["second_edge"], self.second.reference)
        self.assertEqual(refs["second_support_y"], b"y-")
        self.assertEqual(self.selected, [])
        self.assertEqual(self.guard.call_count, 2)
        self.release.assert_called_once()
        self.geometry.assert_called_once_with(self.app, self.doc, 2, paired=True)

    def test_reject_wrong_stock_and_context_without_selecting(self):
        for params in [dict(second_binding=self.first), dict(binding=self.second, second_binding=self.first),
                       dict(radius_mm=3), dict(expected_update_stamp=9),
                       dict(second_binding=pair.EdgeBinding(self.second.edge, self.body, b"stale"))]:
            with self.subTest(params=list(params)):
                result, feature = self.invoke(**params)
                self.assertFalse(result["ok"])
                self.assertIsNone(feature)
                self.assertFalse(any(result["mutation"].values()))
        self.first.edge.Select4.assert_not_called()
        self.create.assert_not_called()

    def test_preexisting_selection_untouched(self):
        self.selected.append(object())
        result, _ = self.invoke()
        self.assertFalse(result["ok"])
        self.doc.ClearSelection2.assert_not_called()
        self.assertEqual(len(self.selected), 1)

    def test_lease_expiry_before_commit(self):
        self.guard.side_effect = [None, RuntimeError("expired lease")]
        result, _ = self.invoke()
        self.assertEqual(result["error"]["message"], "expired lease")
        self.assertEqual(self.selected, [])
        self.create.assert_not_called()

    def test_second_mark_changed(self):
        self.selection.GetSelectedObjectMark = lambda i: int(i == 1)
        result, _ = self.invoke()
        self.assertFalse(result["mutation"]["attempted"])
        self.assertEqual(self.selected, [])
        self.create.assert_not_called()

    def test_creation_uncertain(self):
        self.create.side_effect = RuntimeError("unknown")
        result, feature = self.invoke()
        self.assertIsNone(feature)
        self.assertEqual(result["mutation"], dict(attempted=True, creation_returned=False, may_have_changed=True))
        self.assertEqual(self.selected, [])
        self.create.assert_called_once()

    def test_wrong_definition_does_not_hide_created_handle(self):
        self.definition.Edges = [self.first.edge] * 2
        result, feature = self.invoke()
        self.assertFalse(result["ok"])
        self.assertIs(feature, self.feature)
        self.assertTrue(all(result["mutation"].values()))
        self.assertNotIn("references", result)
        self.release.assert_called_once()
        self.geometry.assert_not_called()

    def test_bad_geometry_retains_partial_result(self):
        self.geometry.side_effect = RuntimeError("wrong cylinder")
        result, feature = self.invoke()
        self.assertEqual(result["error"]["message"], "wrong cylinder")
        self.assertIs(feature, self.feature)
        self.assertTrue(result["rebuilt"])
        self.assertNotIn("references", result)
