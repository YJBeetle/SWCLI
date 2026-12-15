"""Exercise one private variable independently of public operation admission."""
import importlib.util
import json
import math
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from swcli import revcut
from swcli.hosts import windows_revcut
from swcli.hosts.windows_revolves import _CALIBRATED_CONSTANTS


path = Path(__file__).resolve().parents[1] / "scripts/ci/gate_support/revcut_autoselect.py"
spec = importlib.util.spec_from_file_location("revcut_autoselect", path)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class AutoSelectControl(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "out"
        self.root.mkdir()
        self.source = self.root.parent / "stock.SLDPRT"
        self.source.write_bytes(b"synthetic")
        self.app = NS(GetProcessID=100, GetDocumentCount=1, IsSame=lambda a, b: int(a is b))
        self.axis = NS(Select4=Mock(return_value=True), ConstructionGeometry=True,
                       GetStartPoint2=NS(X=0., Y=-.005, Z=0.), GetEndPoint2=NS(X=0., Y=.015, Z=0.))
        self.profile = NS(Select2=Mock(return_value=True), GetSpecificFeature2=NS(Is3D=False))
        self.definition = NS(AccessSelections=Mock(return_value=True), ReleaseSelectionAccess=lambda: None,
            GetRevolutionAngle=lambda forward: math.pi/2 if forward else 0., ReverseDirection=False,
            Type=0, IsBossFeature=False, IsThinFeature=False, GetAxisType=10, GetContoursCount=0,
            FeatureScope=False, Merge=False, Axis=self.axis)
        self.create = Mock(return_value=NS(GetDefinition=self.definition, Name="Cut", GetTypeName2="RevCut"))
        self.manager = NS(GetSelectedObjectCount2=Mock(side_effect=[0, 1, 1, 2, 0]), CreateSelectData=NS(),
                          GetSelectedObject6=lambda i, m: self.axis if m == 4 or i == 2 else self.profile,
                          GetSelectedObjectType3=lambda i, m: (9, 24)[i-1],
                          GetSelectedObjectMark=lambda i: (0, 4)[i-1])
        self.body = NS(GetType=0)
        self.doc = NS(GetPathName=str(self.root/"copy.SLDPRT"), GetType=1, GetConfigurationNames=["Default"],
                      GetBodies2=lambda k, h: [self.body], FeatureManager=NS(FeatureRevolve2=self.create),
                      SelectionManager=self.manager, ClearSelection2=Mock(), EditRebuild3=True)
        self.state = dict(modified=False, update_stamp=142, configuration="Default")
        self.measurement = dict(ok=True, metrics=revcut.reference_metrics(True))
        self.opened = dict(ok=True, api_errors=0, api_warnings=0,
                           open_mode=dict(actual="resolved", actual_read_only=False, view_only=False))

        def inspect(app, doc, report):
            report["preflight"] = {"measurement": {"metrics": revcut.reference_metrics()}}
            return self.profile

        for item in (patch.object(gate, "axial_observation"),
                     patch.object(gate.stock, "STOCK_SHA256", gate.stock.sha(self.source)),
                     patch.object(gate.stock, "admit", return_value=_CALIBRATED_CONSTANTS),
                     patch.object(gate.stock, "open_windows_document_with_handle", return_value=(self.opened, self.doc)),
                     patch.object(gate.stock, "_running_command", return_value={"ui_active": False}),
                     patch.object(gate.stock, "check_document", side_effect=inspect),
                     patch.object(gate.stock, "observe_rectangle_profile"),
                     patch.object(gate.stock, "observe_offset_rectangle_axis", return_value=self.axis),
                     patch.object(gate, "_state", return_value=(self.state, None, self.doc)),
                     patch.object(windows_revcut, "_null_dispatch", return_value=None),
                     patch.object(gate.stock, "_diagnose_features", return_value=dict(healthy=True, truncated=False)),
                     patch.object(gate.stock, "measure_part_windows", return_value=self.measurement)):
            item.start()
            self.addCleanup(item.stop)

    def execute(self):
        with patch.object(gate.stock, "save_as3") as save:
            try:
                return gate.run(self.app, self.root, source=self.source)
            finally:
                save.assert_not_called()

    def test_one_and_only_one_typed_variable(self):
        result = self.execute()
        self.assertTrue(result["success"])
        self.assertFalse(result["native_acceptance"])
        self.assertAlmostEqual(result["removed_mm3"], 700*math.pi)
        self.create.assert_called_once()
        baseline = (True, True, False, True, False, False, 0, 0, math.pi/2, 0.,
                    False, False, 0., 0., 0, 0., 0., False, False, True)
        observed = self.create.call_args.args
        self.assertEqual(len(observed), len(baseline))
        self.assertEqual([i for i, (a, b) in enumerate(zip(baseline, observed), 1)
                          if type(a) is not type(b) or a != b], [18])
        self.assertEqual(result["delta"], dict(index=18, parameter="Merge", before=False, after=True))
        self.assertIs(observed[-1], True)

    def test_no_target_fallback(self):
        self.doc.GetBodies2 = lambda a, b: [self.body, NS(GetType=0)]
        with self.assertRaisesRegex(RuntimeError, "one solid"):
            self.execute()
        self.create.assert_not_called()

    def test_no_drift(self):
        self.state["update_stamp"] += 1
        with self.assertRaisesRegex(RuntimeError, "known idle"):
            self.execute()
        self.create.assert_not_called()

    def test_wrong_selection_is_never_substituted(self):
        self.manager.GetSelectedObjectType3 = lambda index, mark: (9, 10)[index-1]
        with self.assertRaisesRegex(RuntimeError, "selection differs"):
            self.execute()
        self.create.assert_not_called()

    def test_no_fallback_on_null(self):
        self.create.return_value = None
        with self.assertRaisesRegex(RuntimeError, "NULL"):
            self.execute()
        self.create.assert_called_once()
        self.assertEqual(json.loads((self.root/"return.json").read_bytes()), dict(
            attempted=True, creation_returned=False, may_have_changed=True))

    def test_no_retry_and_preserve_first_error(self):
        self.create.side_effect = RuntimeError("first")
        self.doc.ClearSelection2.side_effect = RuntimeError("cleanup")
        with self.assertRaisesRegex(RuntimeError, "first"):
            self.execute()
        self.create.assert_called_once()
        report = json.loads((self.root/"fixture-report.json").read_bytes())
        self.assertEqual(report["cleanup_errors"], ["cleanup"])
        self.assertTrue(report["mutation"]["may_have_changed"])

    def test_unchanged_scope_guard(self):
        self.definition.FeatureScope = True
        with self.assertRaisesRegex(RuntimeError, "cut settings"):
            self.execute()
        self.create.assert_called_once()
        self.assertTrue(json.loads((self.root/"fixture-report.json").read_bytes())["definition"]["feature_scope"])

    def test_scope_diagnostic_never_promotes_or_repeats_access(self):
        self.definition.FeatureScope = True
        self.definition.AutoSelect = False
        self.definition.GetFeatureScopeBodiesCount = 1
        self.definition.Merge = True
        self.definition.FeatureScopeBodies = [self.body]
        self.definition.ReleaseSelectionAccess = Mock(spec=[])
        with patch.object(windows_revcut, "_dispatch", side_effect=lambda value: value):
            with self.assertRaisesRegex(RuntimeError, "cut settings"):
                self.execute()
        self.definition.AccessSelections.assert_called_once()
        self.definition.ReleaseSelectionAccess.assert_called_once()
        self.create.assert_called_once()
        report = json.loads((self.root/"fixture-report.json").read_bytes())
        self.assertFalse(report["success"])
        self.assertTrue(report["static_geometry"]["verified"])
        self.assertAlmostEqual(report["static_geometry"]["removed_mm3"], 700 * math.pi)
        definition = report["definition"]
        for key, wrong in (("count", True), ("same", [1, 0]), ("axis_same", [True, True]),
                           ("construction", False), ("auto_select", True)):
            altered = dict(definition, rejected_scope={**definition["rejected_scope"], key: wrong})
            self.assertFalse(gate.observed_scope_matches(altered))
        self.assertFalse(gate.observed_scope_matches(dict(definition, cleanup_errors=["release"])))
        self.assertIs(definition["rejected_scope"]["unique_target"], True)
        self.assertEqual(definition["rejected_scope"]["axis_same"], [1, 1])
        self.assertEqual(definition["rejected_scope"]["endpoints_mm"], [[0, -5, 0], [0, 15, 0]])

    def test_scope_diagnostic_rejects_bad_counts_arrays_and_comparisons(self):
        for auto, count, bodies, same in [
            (False, -1, [self.body], [1, 1]), (False, True, [self.body], [1, 1]),
            (True, 1, [self.body], [1, 1]), (False, 1, [], [1, 1]),
            (False, 1, [None], [1, 1]), (False, 1, [self.body]*2, [1, 1]),
            (False, 1, [self.body], [1, 0]), (False, 1, [self.body], [2, 1]),
            (False, 1, [self.body], [True, 1]),
        ]:
            data = NS(AutoSelect=auto, GetFeatureScopeBodiesCount=count, FeatureScopeBodies=bodies)
            result = {}
            with patch.object(windows_revcut, "_dispatch", side_effect=lambda value: value):
                windows_revcut._diagnose_scope(NS(IsSame=Mock(side_effect=same)), data, self.body, result)
            self.assertIs(result["unique_target"], False)

    def test_mirrored_centroid_rejects(self):
        self.measurement["metrics"]["centroid_mm"]["x"] *= -1
        with self.assertRaisesRegex(ValueError, "centroid"):
            self.execute()
        self.create.assert_called_once()

class AxialGrid(unittest.TestCase):
    def hits(self, cut):
        values = []
        for i, ray in enumerate(gate.RAYS):
            x, _, z = gate.origin(*ray)
            for j, y in enumerate((-.010, -.005, .015, .020) if cut and i in (10, 11, 12) else (-.010, .020)):
                values.extend([0, i, 17 if j % 2 == 0 else 33, x, y, z, 0, -1 if j % 2 == 0 else 1, 0])
        return values

    def test_exact_axial_grid(self):
        self.assertEqual(sum(map(sum, gate.classify(60, self.hits(False), cut=False))), 150)
        result = gate.classify(66, self.hits(True), cut=True)
        self.assertEqual([sum(row) for row in zip(*result)], [30, 27, 27, 27, 30])

    def test_reject_malformed_or_mirrored_hits(self):
        for index, value in [(0, 1), (1, True), (1, 5), (2, 33), (3, math.nan),
                             (4, -.011), (5, .003), (7, 1)]:
            raw = self.hits(True)
            raw[index] = value
            with self.assertRaises(RuntimeError):
                gate.classify(66, raw, cut=True)
        with self.assertRaises(RuntimeError):
            gate.classify(60, self.hits(False), cut=True)


class StaticReplay(unittest.TestCase):
    def test_recompute_grid(self):
        def observation(cut):
            raw = AxialGrid().hits(cut)
            count = len(raw) // 9
            return dict(raw=raw, count=count, levels_mm=gate.LEVELS, rays_mm_deg=gate.RAYS,
                        origins_m=[v for ray in gate.RAYS for v in gate.origin(*ray)],
                        material=gate.classify(count, raw, cut=cut))

        sha = "c787c84a469a62e1f56db9a2eea5e26792905c772c5fb066ea0048f3ad25bbcb"
        before, after = revcut.reference_metrics(False), revcut.reference_metrics(True)
        report = dict(success=False, native_acceptance=False, full_acceptance_eligible=False,
                      first_error=dict(message="cut settings differ or a native readback is unknown"),
                      source_sha256=sha, source_after=sha, copy_after=sha,
                      mutation=dict(attempted=True, creation_returned=True, may_have_changed=True),
                      arguments=gate.fixed_arguments(_CALIBRATED_CONSTANTS), target_same=[1, 1],
                      items=[dict(mark=m, kind=k, count=1, by_mark=[1, 1], by_order=[1, 1])
                             for m, k in ((0, 9), (4, 24))],
                      definition=dict(cleanup_errors=[], angle_rad=math.pi/2, second_angle_rad=0.,
                                      reverse=False, kind=0, boss=False, thin=False, axis_type=10,
                                      contour_count=0, feature_scope=True, merge=True,
                                      rejected_scope=dict(unique_target=True, auto_select=False, count=1,
                                                          length=1, same=[1, 1], axis_same=[1, 1],
                                                          construction=True, endpoints_mm=[[0., -5., 0.], [0., 15., 0.]])),
                      preflight=dict(measurement=dict(ok=True, metrics=before)), stock_rays=observation(False),
                      static_geometry=dict(health=dict(healthy=True, truncated=False),
                                           measurement=dict(ok=True, metrics=after), cut_rays=observation(True),
                                           removed_mm3=revcut.verify_removal(before, after)))
        result = gate.replay_static_geometry(report)
        self.assertEqual(result["material_by_level"], [[30]*5, [30, 27, 27, 27, 30]])
        self.assertFalse(result["native_acceptance"])
        cut = report["static_geometry"]["cut_rays"]
        for obj, key, bad in [(report, "success", True), (report["definition"]["rejected_scope"], "count", True),
                              (cut["material"][0], 0, 1), (cut["raw"], 3, 1), (cut["origins_m"], 0, 2)]:
            old, obj[key] = obj[key], bad
            with self.assertRaises(RuntimeError):
                gate.replay_static_geometry(report)
            obj[key] = old
