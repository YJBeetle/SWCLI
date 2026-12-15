"""Mock-only rejection and ownership checks for the isolated sweep experiment."""
import importlib.util
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

from swcli.sweep_cut import AFTER_VOLUME

SPEC = importlib.util.spec_from_file_location(
    "once", Path(__file__).resolve().parents[1] / "scripts/ci/probe-sweep-cut-once.py")
once = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(once)


class OnceTest(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.report = dict(before_mm3=48000., cleanup_errors=[])
        self.values = dict(once.DEFAULTS, IsBossFeature=False, GetCutSweepOption=1,
                           GetGuideCurvesCount=0)
        self.events = []
        self.before = dict(update_stamp=142, modified=True, editing=False)
        self.app = NS(IsSame=lambda a, b: int(a is b), GetDocumentCount=1)
        self.stock = NS(_oleobj_=True, GetMassProperties=Mock(
            side_effect=[[0.] * 3 + [v * 1e-9] + [0.] * 8 for v in (48000., AFTER_VOLUME)]))
        self.p = NS(GetID=11, GetTypeName2="ProfileFeature")
        self.q = NS(GetID=12, GetTypeName2="ProfileFeature")
        self.rings = [dict(params=[*xyz, *axis, .003], length=.006 * math.pi)
                      for xyz, axis in (((0., 0., 0.), (0, 1, 0)), ((0., .020, 0.), (0, -1, 0)),
                                        ((.030, .050, 0.), (1, 0, 0)))]
        self.stock.GetEdges = [NS(GetCurve=NS(IsCircle=True, CircleParams=r["params"],
                                              GetLength3=Mock(return_value=r["length"])),
                                  GetCurveParams3=NS(UMinValue=0., UMaxValue=2 * math.pi))
                               for r in self.rings]

        def reads(values):
            lookup = {args[0]: name for name, args in once.fixture.READS.items()}

            def invoke(dispid, locale, kind, result, params):
                name = lookup[dispid]
                self.events.append(name)
                return values[name]

            return NS(GetIDsOfNames=lambda n: once.fixture.READS[n][0], InvokeTypes=invoke)

        self.data = NS(_oleobj_=reads(dict(once.DEFAULTS)))
        self.created = NS(_oleobj_=reads(self.values), GetFeatureScopeBodiesCount=1,
                          FeatureScopeBodies=[self.stock], Profile=self.p, Path=self.q,
                          AccessSelections=Mock(return_value=True), ReleaseSelectionAccess=Mock(spec=[]))
        self.feature = NS(GetID=13, GetTypeName2="SweepCut", GetDefinition=self.created)
        self.selected = {1: self.p, 4: self.q}

        def create(data):
            self.events.append("commit")
            self.assertIs(data, self.data)
            return self.feature

        self.manager = NS(CreateFeature=Mock(side_effect=create))
        self.doc = NS(FeatureManager=self.manager, GetPathName="", IsOpenedViewOnly=False,
                      GetConfigurationCount=1, IsOpenedReadOnly=False, EditRebuild3=True,
                      ClearSelection2=lambda flag: self.selected.clear(),
                      SelectionManager=NS(GetSelectedObjectCount2=lambda mark: len(self.selected)
                                          if mark == -1 else int(mark in self.selected),
                                          GetSelectedObject6=lambda index, mark: self.selected[mark]))
        for name, value in [("_state", (self.before, None, self.doc)), ("_healthy", None),
                            ("_inventory", (self.stock, self.stock)), ("_null_dispatch", None),
                            ("_list_features", None)]:
            mock = patch.object(once, name, return_value=value)
            setattr(self, name, mock.start())
            self.addCleanup(mock.stop)
        self._list_features.side_effect = [[self.p, self.q], [self.p, self.q, self.feature]]

    def execute(self):
        once.commit_once(self.app, self.doc, self.data, self.before, self.stock, self.p, self.q,
                         self.root, self.report)

    def test_exactly_one_and_getters_after_commit(self):
        self.execute()
        self.assertEqual(self.events, [*once.DEFAULTS, "commit", *once.POST])
        self.manager.CreateFeature.assert_called_once_with(self.data)
        self.created.ReleaseSelectionAccess.assert_called_once()
        self.assertAlmostEqual(self.report["after_mm3"], AFTER_VOLUME)

    def test_no_commit_changed_selection(self):
        self.selected[4] = self.p
        with self.assertRaisesRegex(RuntimeError, "marked"):
            self.execute()
        self.manager.CreateFeature.assert_not_called()

    def test_no_commit_changed_default(self):
        fn = self.data._oleobj_.InvokeTypes
        self.data._oleobj_.InvokeTypes = lambda n, *args: 0 if n == 46 else fn(n, *args)
        with self.assertRaisesRegex(RuntimeError, "properties differ"):
            self.execute()
        self.manager.CreateFeature.assert_not_called()

    def test_no_retry_on_unknown(self):
        self.manager.CreateFeature.side_effect = RuntimeError("com error")
        with self.assertRaisesRegex(RuntimeError, "com error"):
            self.execute()
        self.manager.CreateFeature.assert_called_once()
        intent = json.loads((self.root / "create-intent.json").read_bytes())
        self.assertTrue(intent["may_have_changed"])
        self.assertFalse((self.root / "create-return.json").exists())

    def test_reject_wrong_feature(self):
        self.feature.GetTypeName2 = "Sweep"
        with self.assertRaisesRegex(RuntimeError, "unexpected feature"):
            self.execute()
        self.created.AccessSelections.assert_not_called()

    def test_failed_boss_getter_and_release(self):
        del self.values["IsBossFeature"]
        self.created.ReleaseSelectionAccess.side_effect = RuntimeError("cleanup")
        with self.assertRaises(KeyError):
            self.execute()
        self.assertEqual(self.report["stage"], "created.IsBossFeature")
        self.assertIn("cleanup", self.report["cleanup_errors"][0])
        self.manager.CreateFeature.assert_called_once()

    def test_wrong_definition(self):
        for name, value in (("IsBossFeature", True), ("ThinFeature", True), ("FeatureScope", False),
                            ("GetGuideCurvesCount", 1), ("GetCutSweepOption", True),
                            ("GetCutSweepOption", 2), ("CircularProfile", True), ("Direction", 0)):
            with self.subTest(name=name, value=value), self.assertRaises(RuntimeError):
                once.check_values(dict(self.values, **{name: value}))

    def test_unsupported_scope(self):
        self.created.GetFeatureScopeBodiesCount = -1
        with self.assertRaisesRegex(RuntimeError, "scope count"):
            self.execute()
        self.created.ReleaseSelectionAccess.assert_called_once()

    def test_foreign_scope(self):
        self.created.FeatureScopeBodies = [NS(_oleobj_=True)]
        with self.assertRaisesRegex(RuntimeError, "scope mismatch"):
            self.execute()
        self.created.ReleaseSelectionAccess.assert_called_once()

    def test_wrong_source(self):
        self.p.GetSpecificFeature2 = object()
        self.created.Profile = self.q
        with self.assertRaisesRegex(RuntimeError, "unverified source"):
            self.execute()

    def test_native_volume_and_section_failures_share_one_cut(self):
        # SW 33.5.0 returned two analytical circles and a non-circular outlet.
        self.stock.GetEdges[-1].GetCurve.IsCircle = False
        self.stock.GetMassProperties.side_effect = [
            [0.] * 3 + [v * 1e-9] + [0.] * 8 for v in (47999.999999999985, 46101.422470136014)]
        with self.assertRaises(once.SweepCutRejected) as caught:
            self.execute()
        self.assertEqual(caught.exception.code, "SweepCutVolumeMismatch")
        self.assertEqual(self.report["stage"], "volume")
        self.assertIn("missing or extra section edge", self.report["section_error"]["message"])
        self.assertEqual(len(self.report["rings"]), 2)
        self.manager.CreateFeature.assert_called_once_with(self.data)

    def test_valid_sections_do_not_mask_high_accuracy_volume_mismatch(self):
        self.stock.GetMassProperties.side_effect = [
            [0.] * 3 + [v * 1e-9] + [0.] * 8 for v in (48000., 46101.89156737171)]
        with self.assertRaises(once.SweepCutRejected) as caught:
            self.execute()
        self.assertEqual(caught.exception.code, "SweepCutVolumeMismatch")
        self.assertEqual(self.report["stage"], "volume")
        self.assertEqual(len(self.report["ring_lengths_mm"]), 3)
        self.manager.CreateFeature.assert_called_once_with(self.data)

    def test_bad_geometry(self):
        for entries in (self.rings[:2], self.rings + self.rings,
                        [*self.rings[:2], dict(self.rings[-1], length=.003 * math.pi)]):
            with self.assertRaisesRegex(RuntimeError, "section"):
                once.verify_rings(entries)
        self.rings[1]["params"][1] = .019
        with self.assertRaisesRegex(RuntimeError, "section"):
            self.execute()
