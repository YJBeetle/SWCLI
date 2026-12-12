"""Synthetic native observations only. No Windows host or private writer."""

import json
import math
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch

import test_contour_native
import test_windows_feature_depth_profiles
from swcli.hosts.windows_feature_depth_edits import set_extrusion_depth_windows

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    from gate_support.contour_depth import observe_capsule_depth


class CapsuleDepthTests(unittest.TestCase):
    def setUp(self):
        fixture = self.part = test_windows_feature_depth_profiles.DepthProfileGuardTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.document.identity = object()
        fixture.app.ActiveDoc = fixture.document
        fixture.sketch = test_contour_native.fixture()
        fixture.sketch.ModelToSketchTransform = fixture.transform
        self.plane_data = list(fixture.transform.ArrayData)
        fixture.plane.GetSpecificFeature2 = SimpleNamespace(Transform=SimpleNamespace(ArrayData=self.plane_data))
        self.args = dict(app=fixture.app, document=fixture.document, boss=fixture.feature, profile=fixture.profile)
        self.depth(10)

    def depth(self, mm):
        self.part.fixture.definition.GetDepth.return_value = mm / 1000
        self.properties = [0, 0, mm / 2000, 278.539816339745 * mm / 1e9,
                           (557.07963267949 + 71.415926535898 * mm) / 1e6] + [0] * 7
        self.part.body.GetMassProperties = lambda density: self.properties

    def observe(self, phase="before", previous=None):
        return observe_capsule_depth(**self.args, phase=phase, previous=previous)

    def test_simulated_transition_and_fresh_read_only_identity(self):
        before = self.observe()
        self.depth(15)
        self.part.fixture.stamp += 1
        self.part.fixture.modified = True
        edited = self.observe("edited", before)
        self.assertAlmostEqual(edited["metrics"]["volume_mm3"] - before["metrics"]["volume_mm3"],
                               5 * (200 + 25 * math.pi))
        self.part.document.IsOpenedReadOnly.return_value = True
        self.part.fixture.modified = False
        self.part.feature.GetID = lambda: 81
        self.part.profile.GetID = lambda: 82
        self.part.sketch.GetSketchSegments.reverse()
        reopened = self.observe("reopened", edited)
        self.assertEqual(reopened["frame"]["profile_id"], 82)
        self.assertFalse(reopened["full_acceptance_eligible"])
        json.dumps([before, edited, reopened], allow_nan=False)

    def test_existing_writer_refuses_capsule_before_selection_or_commit(self):
        result = set_extrusion_depth_windows(app=self.part.app, document=self.part.document,
                                              feature=self.part.feature, depth_mm=15)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["type"], "UnsupportedDepthProfile")
        self.assertEqual(result["mutation"], dict(staging_attempted=False, configuration_scope_applied=False,
                                                   commit_attempted=False, committed=False))

    def test_wrong_profile_and_swapped_owner(self):
        self.args["profile"] = self.part.plane
        with self.assertRaisesRegex(ValueError, "different absorbed"):
            self.observe()
        self.args["profile"] = self.part.profile
        self.part.profile.GetOwnerFeature = lambda: self.part.plane
        with self.assertRaisesRegex(RuntimeError, "not absorbed"):
            self.observe()

    def test_wrong_plane_and_missing_parent(self):
        self.plane_data[8] = 0
        with self.assertRaisesRegex(ValueError, "primary front"):
            self.observe()
        self.plane_data[8] = 1
        self.part.parents.pop()
        with self.assertRaisesRegex(ValueError, "primary front"):
            self.observe()

    def test_live_ids_must_remain_stable(self):
        before = self.observe()
        self.depth(15)
        self.part.profile.GetID = lambda: 54
        with self.assertRaisesRegex(ValueError, "live capsule"):
            self.observe("edited", before)

    def test_wrong_arc_or_off_plane_even_if_solid_metrics_match(self):
        arc = self.part.sketch.GetSketchSegments[0]
        with patch.object(arc, "GetRotationDir", 1), self.assertRaises(ValueError):
            self.observe()
        self.part.transform.ArrayData[11] = 0.001
        with self.assertRaisesRegex(ValueError, "front sketch"):
            self.observe()

    def test_each_metric_is_required(self):
        for index in range(5):
            self.depth(10)
            self.properties[index] += 0.000001
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, "mass properties"):
                self.observe()

    def test_stage_order_and_definition(self):
        before = self.observe()
        with self.assertRaisesRegex(ValueError, "prior"):
            self.observe("reopened", before)
        with self.assertRaisesRegex(ValueError, "forward blind"):
            self.observe("edited", before)
        self.depth(15)
        self.part.fixture.definition.ReverseDirection = True
        with self.assertRaisesRegex(ValueError, "forward blind"):
            self.observe("edited", before)

    def test_refuse_writable_dirty_or_geometry_drift_on_reopen(self):
        before = self.observe()
        self.depth(15)
        edited = self.observe("edited", before)
        with self.assertRaisesRegex(ValueError, "controls"):
            self.observe("reopened", edited)
        self.part.document.IsOpenedReadOnly.return_value = True
        self.part.fixture.modified = True
        with self.assertRaisesRegex(ValueError, "clean reopen"):
            self.observe("reopened", edited)
        self.part.fixture.modified = False
        self.part.sketch.GetSketchSegments[0].GetRadius = 0.006
        with self.assertRaises(ValueError):
            self.observe("reopened", edited)

    def test_read_drift_blocks_measurement_acceptance(self):
        self.part.body.GetMassProperties = self.change_stamp
        with self.assertRaisesRegex(ValueError, "document changed"):
            self.observe()

    def change_stamp(self, density):
        self.part.fixture.stamp += 1
        return self.properties
