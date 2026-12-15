"""Exercise the live daemon route including lease checks before and after a single call."""
from copy import deepcopy
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import test_revcut as private
import test_revcut_topology as contours
from swcli import revcut
from swcli.daemon.operations import execute_operation
from swcli.hosts import windows_revcut as worker
from swcli.hosts import windows_revcut_geometry as geometry
from swcli.result_schemas import validate_operation_result, OperationResultInvalid


def raw_hits(cut):
    raw = []
    for index, ray in enumerate(geometry.RAYS):
        x, _, z = geometry.origin(*ray)
        levels = [-10, -5, 15, 20] if cut and index in (10, 11, 12) else [-10, 20]
        for i, y in enumerate(levels):
            raw.extend((0, index, 17 if i % 2 == 0 else 33, x, y/1000, z, 0, 1 if i % 2 else -1, 0))
    return raw


class Geometry(unittest.TestCase):
    def test_intervals_and_normals(self):
        for cut, n in ((False, 60), (True, 66)):
            points = raw_hits(cut)
            masks = geometry.classify(n, points, cut=cut)
            self.assertEqual(sum(map(sum, masks)), 141 if cut else 150)
            for index in (0, 1, 2, 3, 4, 5, 6, 7, 8):
                changed = points.copy()
                changed[index] += 1
                with self.assertRaises(ValueError):
                    geometry.classify(n, changed, cut=cut)

    def test_profile_region_identity(self):
        contours.RevCutTopology.setUp(self)
        geometry.topology(self.app, self.sketch, self.raw)
        self.contour.GetSketchSegments[-1] = self.lines[4]
        with self.assertRaisesRegex(ValueError, "profile"):
            geometry.topology(self.app, self.sketch, {})

    def test_stock_surface_impostor(self):
        surfaces = [dict(plane=dict(point_mm=[0, 20, 0], outward_normal=[0, 1, 0])),
                    dict(plane=dict(point_mm=[0, -10, 0], outward_normal=[0, -1, 0])),
                    dict(cylinder=dict(radius_mm=15, axis_point_mm=[0, 0, 0], axis_direction=[0, 1, 0]))]
        geometry.verify_stock(surfaces, revcut.reference_metrics())
        surfaces[-1]["cylinder"]["axis_point_mm"][0] = 1
        with self.assertRaisesRegex(ValueError, "offset"):
            geometry.verify_stock(surfaces, revcut.reference_metrics())


class Public(unittest.TestCase):
    def setUp(self):
        private.NativeCandidateTests.setUp(self)
        private.NativeCandidateTests.configure_single_body(self)
        self.profile.GetTypeName2 = "ProfileFeature"
        self.document.GetPathName = "stock.SLDPRT"
        self.state["modified"] = False
        self.registry = Mock()
        self.entry = NS(document=self.document, entities=Mock())
        self.registry.resolve.return_value = self.entry
        self.registry.resolve_sketch.return_value = self.profile
        self.registry.register_feature.return_value = "f-abc123"
        self.registry.describe.side_effect = lambda *a, **kw: dict(
            document_id=private.CONTEXT["document_id"], active=True, current=True,
            modified=self.create.called, update_stamp=16 if self.create.called else 12,
            type=1, title="stock", path=self.document.GetPathName)
        worker._state.side_effect = lambda *a: (
            dict(self.state, modified=True, update_stamp=16) if self.create.called else self.state,
            None, self.document)
        self.tree = [NS(GetTypeName2=kind) for kind in worker._STOCK_TREE[:-1]] + [self.profile]
        for name, value in (("_native_amd64", True), ("check_stock", None), ("topology", None)):
            hook = patch.object(worker, name, return_value=value)
            hook.start()
            self.addCleanup(hook.stop)
        for name, function in (("_features", lambda doc: self.tree + ([self.feature] if self.create.called else [])),
                               ("axial_observation", self.sample)):
            hook = patch.object(worker, name, side_effect=function)
            hook.start()
            self.addCleanup(hook.stop)

    def sample(self, document, body, report, *, cut):
        n = 66 if cut else 60
        report.update(count=n, material=geometry.classify(n, raw_hits(cut), cut=cut))

    def execute(self):
        result = execute_operation(self.app, revcut.OPERATION, private.VALUES,
                                   documents=self.registry, **private.CONTEXT)
        validate_operation_result(revcut.OPERATION, result)
        return result

    def test_success(self):
        result = self.execute()
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["native_execution_verified"])
        self.assertFalse(result["full_acceptance_eligible"])
        self.create.assert_called_once()
        self.assertEqual(self.create.call_args.args[-3:], (True, False, True))
        self.assertEqual(result["evidence"]["cut"]["inside"], [30, 27, 27, 27, 30])
        self.assertEqual(result["feature"]["feature_id"], "f-abc123")
        self.registry.register_feature.assert_called_once_with(self.entry, self.feature)
        self.entry.entities.retire_scope.assert_called_once()
        self.registry.temporarily_activate.assert_not_called()
        for path, value in ((("removed_mm3",), 100), (("document", "update_stamp"), 12),
                            (("evidence", "scope_same"), [1, 0]), (("mutation","attempted"), False),
                            (("evidence","after","centroid_mm","x"), .6)):
            wrong = deepcopy(result)
            node = wrong
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] = value
            with self.assertRaises(OperationResultInvalid):
                validate_operation_result(revcut.OPERATION, wrong)

    def test_lease_lost_after_selection(self):
        self.registry.require_lease.side_effect = [True, True, None]
        result = self.execute()
        self.assertFalse(result["ok"])
        self.create.assert_not_called()
        self.assertFalse(any(result["mutation"].values()))
        self.assertEqual(self.selected, [])

    def test_lease_lost_after_rebuild(self):
        self.registry.require_lease.side_effect = [True, True, True, None]
        result = self.execute()
        self.assertFalse(result["ok"])
        self.assertTrue(all(result["mutation"].values()))
        self.create.assert_called_once()
        self.entry.entities.retire_scope.assert_called_once()
        self.registry.register_feature.assert_not_called()

    def test_dirty_part(self):
        self.state["modified"] = True
        self.assertFalse(self.execute()["ok"])
        self.create.assert_not_called()

    def test_added_native_feature(self):
        self.tree.insert(2, NS(GetTypeName2="Cut"))
        self.assertFalse(self.execute()["ok"])
        self.create.assert_not_called()

    def test_registration_failure(self):
        self.registry.register_feature.side_effect = RuntimeError("wrong feature")
        result = self.execute()
        self.assertFalse(result["ok"])
        self.assertTrue(all(result["mutation"].values()))
        self.assertEqual(result["cleanup_errors"][0]["stage"], "register-feature")
        self.create.assert_called_once()

    def test_first_failure_preserved(self):
        self.create.return_value = None
        self.entry.entities.retire_scope.side_effect = RuntimeError("retire")
        result = self.execute()
        self.assertEqual(result["error"]["type"], "RevCutCreationFailed")
        self.assertFalse(result["mutation"]["creation_returned"])
        self.assertTrue(result["mutation"]["may_have_changed"])
        self.assertEqual(result["cleanup_errors"][0]["stage"], "retire-entity-scope")
        self.create.assert_called_once()
