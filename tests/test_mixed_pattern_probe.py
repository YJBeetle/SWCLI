"""Mixed pattern probe controls without booting SOLIDWORKS."""
from pathlib import Path
import unittest
from unittest.mock import patch

from scripts.ci import probe_mixed_pattern as probe
from swcli.radial_pattern import plan
import test_radial_pattern


class MixedProbe(unittest.TestCase):
    def setUp(self):
        t = self.host = test_radial_pattern.HostLifecycle()
        t.setUp()
        self.addCleanup(t.doCleanups)
        hole = t.add_stationary()
        t.fixed.clear()
        t.seeds.append(hole)
        hole.GetTypeName2 = "SketchHole"
        hole.Select2.side_effect = lambda append, mark: t.choose(mark, hole)
        for i, item in enumerate(t.seeds):
            item.Name = str(i)
        t.feature.Name = "mixed"
        t.p.pop("stationary_holes")
        t.p.update(axis_mm=[2, 1, 0], disk_mm=[2, 1, 0], seeds=probe.expected(1))
        t.data.GetPatternFeatureCount = 3
        t.data.PatternFeatureArray = t.seeds[::-1]
        self.path = Path("copy.SLDPRT")
        t.doc.GetPathName = str(self.path)
        t.ctx.app.Visible = False
        t.ctx.app.GetDocumentCount = 1
        self.records = []

        def observe(*args):
            facts, handles = t.observe()
            handles[2].reference = b"outer"
            facts["faces"][2]["surface_geometry"]["cylinder"]["axis_point_mm"] = [2, 1, 0]
            return facts, handles

        def guard(*args, **kwargs):
            return dict(configuration="Default", modified=t.doc.GetSaveFlag, read_only=t.doc.IsOpenedReadOnly,
                        update_stamp=t.doc.GetUpdateStamp, path=t.doc.GetPathName)

        for module, key, fn in ((probe.radial, "observe_part_faces_with_handles", observe),
                                (probe.simple, "_guard", guard), (probe, "_scope", lambda *_: None)):
            p = patch.object(module, key, fn)
            p.start()
            self.addCleanup(p.stop)

    def exercise(self, read=False):
        t = self.host
        self.attempt = dict(action="private.mixed-pattern", cleanup_errors=[], mutation={})
        return probe._experiment(t.ctx.app, t.doc, self.path, read, self.attempt,
                                 lambda **row: self.records.append(row))

    def test_mixed_creation_and_readback(self):
        t = self.host
        created = self.exercise()
        self.assertEqual(created["seed_types"], ["Cut", "Cut", "SketchHole"])
        self.assertEqual(len(created["after"]["holes"]), 21)
        self.assertEqual(len(plan(created["after"])), 21)
        t.doc.IsOpenedReadOnly = True
        t.doc.GetSaveFlag = False
        self.assertEqual(self.exercise(True), created)
        t.manager.CreateFeature.assert_called_once()
        t.doc.ForceRebuild3.assert_called_once_with(False)
        self.assertEqual(t.data.ReleaseSelectionAccess.call_count, 2)
        self.assertEqual(t.selection, [])

    def test_public_write_does_not_accept_mixed_seeds(self):
        t = self.host
        t.values.pop("stationary_ids")
        t.values["seed_ids"] = [*t.values["seed_ids"], "f-000005"]
        result = t.invoke()
        self.assertFalse(result["ok"])
        self.assertFalse(any(result["mutation"].values()))
        t.manager.CreateFeature.assert_not_called()

    def test_hole_wizard_is_not_simple_hole(self):
        self.host.seeds[2].GetTypeName2 = "HoleWzd"
        with self.assertRaisesRegex(ValueError, "tree"):
            self.exercise()
        self.host.manager.CreateFeature.assert_not_called()

    def test_wrong_hole_position_before_selection(self):
        self.host.p["seeds"][2]["center_mm"][0] += 0.3
        with self.assertRaisesRegex(ValueError, "missing or ambiguous"):
            self.exercise()
        self.host.manager.CreateFeature.assert_not_called()

    def test_independent_copy_slot_check(self):
        facts = dict(self.host.p, holes=probe.expected(7))
        facts["holes"][19]["center_mm"][1] += 1
        with self.assertRaisesRegex(ValueError, "missing or ambiguous"):
            probe.check_geometry(facts, 1, True)

    def test_wrong_definition_stops_without_retry_and_releases(self):
        t = self.host
        t.data.PatternFeatureArray = [t.seeds[0], t.seeds[1], t.seeds[0]]
        with self.assertRaisesRegex(ValueError, "membership"):
            self.exercise()
        self.assertTrue(self.attempt["mutation"]["creation_returned"])
        t.manager.CreateFeature.assert_called_once()
        t.data.ReleaseSelectionAccess.assert_called_once()

    def test_unproven_hole_scope_stops_before_creation(self):
        with patch.object(probe, "_scope", side_effect=RuntimeError("missing scope")):
            with self.assertRaisesRegex(RuntimeError, "missing scope"):
                self.exercise()
        self.host.manager.CreateFeature.assert_not_called()
