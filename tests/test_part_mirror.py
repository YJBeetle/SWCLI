"""Constrain the public mirror contract and its native mutation boundary."""

from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swcli.cli import _typed_operation, build_parser
from swcli.hosts import windows_mirrors as native
from swcli.operation_schemas import validate_operation_request
from swcli.result_schemas import validate_operation_result

VALUES = dict(feature_id="f-ab12cd", plane="right")
CONTEXT = dict(document_id="d-ab12cd", expected_update_stamp=12, lease_id="l-ab12cd34ef56")
REFUSED = dict(attempted=False, creation_returned=False, may_have_changed=False)


class PartMirrorTests(unittest.TestCase):
    def test_fixed_right_plane_across_typed_cli_and_shared_schema(self):
        args = build_parser().parse_args(["feature", "mirror", VALUES["feature_id"], "--plane", "right",
            "--document", CONTEXT["document_id"], "--if-update-stamp", "12", "--lease", CONTEXT["lease_id"],
            "--json"])
        self.assertEqual(_typed_operation(args), ("feature.mirror", VALUES, True, *CONTEXT.values()))
        validate_operation_request("feature.mirror", VALUES, **CONTEXT)
        for plane in ("front", "top", "coincident-custom-plane", "f-123abc"):
            with self.subTest(plane=plane), self.assertRaises(ValueError):
                validate_operation_request("feature.mirror", dict(VALUES, plane=plane), **CONTEXT)
        for key in CONTEXT:
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_operation_request("feature.mirror", VALUES, **dict(CONTEXT, **{key: None}))

    def setUp(self):
        self.seed = NS(Select2=Mock(return_value=True),
                       GetDefinition=NS(GetEndCondition=lambda forward: 0,
                                        BothDirections=False, GetDepth=lambda forward: .004))
        self.datum = NS(Select2=Mock(return_value=True))
        self.selected_datum = self.datum
        self.selected = 0
        self.manager = NS(InsertMirrorFeature2=Mock(side_effect=RuntimeError("native first error")))
        self.document = NS(
            GetType=1, IsOpenedReadOnly=False, IsOpenedViewOnly=False, GetConfigurationCount=1,
            SelectionManager=NS(GetSelectedObjectCount2=lambda mark: self.selected if mark == -1
                                                                   else int(mark <= self.selected),
                                GetSelectedObjectMark=lambda i: i,
                                GetSelectedObject6=lambda i, mark: self.seed if mark == 1 else self.selected_datum),
            ClearSelection2=Mock(side_effect=lambda all_: setattr(self, "selected", 0)),
            FeatureManager=self.manager,
        )
        self.app = NS(ActiveDoc=self.document, IsSame=lambda a, b: int(a is b))
        self.seed.Select2.side_effect = lambda *_: setattr(self, "selected", 1) is None
        self.datum.Select2.side_effect = self.select_datum
        self.state = dict(update_stamp=12, editing=False, configuration="Default")
        self.tree = [(self.seed, "Cut1", "Cut")]

    def select_datum(self, append, mark):
        self.selected = 2
        return True

    def run_native(self, *, seed=None, stamp=12):
        with patch.multiple(native, _supported_chamfer_host=lambda app: True,
                            _state=lambda *args: (self.state, None, self.document),
                            _same=lambda app, a, b: a is b,
                            _running_command=lambda app: dict(ui_active=False),
                            _feature_tree=lambda doc: self.tree,
                            _standard_plane=lambda doc, plane, *, primary_only: self.datum,
                            _geometry=lambda *args: (17949.7, [10])):
            result, feature = native.create_mirror(app=self.app, document=self.document,
                seed=seed or self.seed, plane="right", expected_update_stamp=stamp)
        self.assertIsNone(feature)
        self.assertFalse(result["ok"])
        validate_operation_result("feature.mirror", dict(result, **VALUES))
        return result

    def assert_refused(self, result, message):
        self.assertIn(message, result["error"]["message"])
        self.assertEqual(result["mutation"], REFUSED)
        self.manager.InsertMirrorFeature2.assert_not_called()

    def test_reject_wrong_seed_and_stale_stamp_before_selection(self):
        self.assert_refused(self.run_native(seed=NS()), "exact sole Cut")
        self.assert_refused(self.run_native(stamp=11), "unchanged")
        self.seed.Select2.assert_not_called()

    def test_reject_existing_mirror_before_selection(self):
        self.tree.append((NS(), "Mirror1", "MirrorPattern"))
        self.assert_refused(self.run_native(), "already exists")
        self.seed.Select2.assert_not_called()

    def test_reject_coincident_impostor_plane_by_identity(self):
        self.selected_datum = NS()
        result = self.run_native()
        self.assert_refused(result, "ownership changed")
        self.document.ClearSelection2.assert_not_called()
        self.assertEqual(self.selected, 2)
        self.assertEqual(result["cleanup_errors"][0]["stage"], "ClearSelection2")

    def test_partial_selection_clears_only_confirmed_seed(self):
        self.datum.Select2.side_effect = lambda *_: False
        result = self.run_native()
        self.assert_refused(result, "native selection failed")
        self.document.ClearSelection2.assert_called_once_with(True)
        self.assertFalse(result["cleanup_errors"])

    def test_insert_error_does_not_clear_foreign_addition(self):
        def fail(*args):
            self.selected = 3
            raise RuntimeError("insert failed")

        self.manager.InsertMirrorFeature2.side_effect = fail
        result = self.run_native()
        self.assertEqual(result["error"]["message"], "insert failed")
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.document.ClearSelection2.assert_not_called()
        self.assertEqual(result["cleanup_errors"][0]["stage"], "ClearSelection2")

    def test_preserve_partial_native_failure_and_clear_selection(self):
        result = self.run_native()
        self.assertEqual(result["error"]["message"], "native first error")
        self.assertEqual(result["mutation"], dict(REFUSED, attempted=True, may_have_changed=True))
        self.manager.InsertMirrorFeature2.assert_called_once_with(False, False, False, False, 0)
        self.assertFalse(self.selected)


    def test_definition_plane_compares_both_native_interfaces(self):
        exact_ref = object()
        datum = NS(GetSpecificFeature2=exact_ref)
        interface = object()
        impostor = object()
        as_ref = {id(interface): exact_ref, id(exact_ref): exact_ref, id(impostor): impostor}
        with patch.multiple(native, _same=lambda app, a, b: a is b,
                            _as_ref_plane=lambda value: as_ref[id(value)]):
            self.assertTrue(native._matches_datum(None, datum, datum))
            self.assertTrue(native._matches_datum(None, interface, datum))
            self.assertFalse(native._matches_datum(None, impostor, datum))
            self.assertFalse(native._matches_datum(None, None, datum))

    def test_definition_preserves_observations_on_refusal(self):
        wrong_plane = object()
        released = []
        definition = NS(AccessSelections=lambda *_: True, Plane=wrong_plane,
                        GetMirrorPlaneType=1, PatternFeatureArray=(self.seed,),
                        GeometryPattern=False, ReleaseSelectionAccess=lambda: released.append(True))
        observed = {}
        invoke = lambda name, function: function()
        with patch.multiple(native, _null_dispatch=lambda: None,
                            _same=lambda app, a, b: a is b,
                            _matches_datum=lambda *args: False):
            with self.assertRaisesRegex(RuntimeError, "datum identity"):
                native._definition(None, self.document, NS(GetDefinition=definition),
                                   self.datum, self.seed, invoke, invoke, observed)
        self.assertEqual(observed, dict(plane_type=1, plane_matches=False, seed_count=1,
                                        seed_matches=True, geometry_pattern=False))
        self.assertEqual(released, [True])
