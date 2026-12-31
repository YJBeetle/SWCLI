"""Exercise sampled correspondence independently of native reference matches."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from swcli import face_trace as trace
from swcli.hosts import windows_surface_trace as native


def frame(split):
    return dict(path=r"c:\p.sldprt", configuration="Default", stamp=10, body="Yg",
                indices=[0, int(split)], faces=["YQ", "Yw"] if split else ["ZA"],
                witness_mm=[[-10, 15.75, 5], [10, 15.75, 5]], bridge_mm=[0, 16, 5],
                surface_evidence=dict(normals=[[0, 1, 0], [0, 1, 0]],
                                      areas_mm2=[150, 170] if split else [400],
                                      bridge_distance_mm=3 if split else 0))


class SurfaceProof(TestCase):
    def test_inverse(self):
        before, after = [trace.decode(trace.encode(frame(split))) for split in (False, True)]
        self.assertEqual(trace.prove(before, after)[0], "sampled-split")
        self.assertEqual(trace.prove(after, before)[0], "sampled-merge")
        with self.assertRaises(ValueError):
            trace.prove(before, before)

    def test_scope_and_sample_drift(self):
        for update in (dict(configuration="Other"), dict(path=r"c:\q.sldprt"),
                       dict(bridge_mm=[0, 15, 4]), dict(witness_mm=[[0, 0, 5], [1, 0, 5]])):
            with self.subTest(update=update), self.assertRaises(ValueError):
                trace.prove(frame(False), dict(frame(True), **update))
        for update in (dict(normals=[[0, -1, 0], [0, 1, 0]]), dict(areas_mm2=[220, 180])):
            changed = frame(True)
            changed["surface_evidence"].update(update)
            with self.assertRaises(ValueError):
                trace.prove(frame(False), changed)

    def test_reject_invalid_envelope(self):
        for update in (dict(normals=[[0, 0, 0], [0, 1, 0]]), dict(areas_mm2=[True, 9]),
                       dict(bridge_distance_mm=0), dict(areas_mm2=[100])):
            changed = frame(True)
            changed["surface_evidence"].update(update)
            with self.assertRaises(ValueError):
                trace.decode(trace.encode(changed))
        with self.assertRaises(ValueError):
            trace.validate_request(dict(witness_mm=frame(False)["witness_mm"], reference=trace.encode(frame(False))))

    def observe(self, *, first=None, second=None, bridge=None, kind="unclassified"):
        owner = object()
        census = [SimpleNamespace(body=owner, faces=[object(), object()])]
        hit = dict(distance_mm=0, tied_faces=1, face_index=0, outward_normal=[0, 1, 0])
        samples = [dict(hit, **(first or {})), dict(hit, **(second or {}))]
        with patch.object(native, "observe_census", return_value=census), \
             patch.object(native, "confirm_census"), \
             patch.object(native, "sample_faces", side_effect=[samples, [dict(hit, **(bridge or {}))]]), \
             patch.object(native, "_com_value", return_value=1e-5), \
             patch.object(native, "classify_surface", return_value=(None, kind)), \
             patch.object(native, "_identical", side_effect=lambda _, x, y: x is y):
            return native.observe_surface_samples(None, None, [], [])

    def test_native_samples_require_unique_interior(self):
        self.assertEqual(self.observe()[2], [0, 0])
        self.assertEqual(self.observe(second=dict(face_index=1), bridge=dict(distance_mm=2))[2], [0, 1])
        for kwargs in (dict(first=dict(tied_faces=2)), dict(second=dict(distance_mm=.01)),
                       dict(bridge=dict(face_index=1)), dict(second=dict(face_index=1)),
                       dict(bridge=dict(tied_faces=2)), dict(kind="plane")):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.observe(**kwargs)


class PrincipalCurvature(TestCase):
    @staticmethod
    def measured(raw, sense=False, kind=4006, torus=False):
        surface = SimpleNamespace(Identity=kind, IsSphere=False, IsTorus=torus, EvaluateAtPoint=lambda *args: raw)
        face = SimpleNamespace(GetSurface=lambda: surface, FaceInSurfaceSense=sense)
        return native._principal(face, dict(point_mm=[0, 0, 0], outward_normal=[0, 0, 1]))[1]

    def test_units_and_normal_orientation(self):
        values = [0, 0, 1, 1, 0, 0, 0, 1, 0, 2000, -300]
        self.assertEqual(self.measured(values), [-.3, 2.])
        values[2] = -1
        self.assertEqual(self.measured(values, True), [-2., .3])
        with self.assertRaises(ValueError):
            self.measured(values)

    def test_reject_invalid_principal_frame_or_developable_patch(self):
        for i, value in ((9, 0), (10, 1e-6), (3, 0), (5, 1), (6, 1), (7, 2)):
            values = [0, 0, 1, 1, 0, 0, 0, 1, 0, 2000, -300]
            values[i] = value
            with self.subTest(i=i), self.assertRaises(ValueError):
                self.measured(values)

    def test_reject_mode_and_curvature_changes(self):
        whole, split = frame(False), frame(True)
        pairs = [[-.35, 2.], [-.35, 2.]]
        whole["surface_evidence"][trace.SURFACE_TYPES] = [4006, 4006]
        whole["surface_evidence"][trace.CURVATURE] = pairs
        params = dict(reference=trace.encode(whole), bridge_mm=whole["bridge_mm"], witness_mm=whole["witness_mm"])
        with self.assertRaises(ValueError):
            trace.validate_request(params)
        trace.validate_request(dict(params, require_double_curvature=True))
        with self.assertRaises(ValueError):
            trace.prove(whole, split)
        split["surface_evidence"][trace.SURFACE_TYPES] = [4006, 4006]
        split["surface_evidence"][trace.CURVATURE] = pairs
        self.assertEqual(trace.prove(whole, split)[0], "sampled-split")
        self.assertEqual(trace.prove(split, whole)[0], "sampled-merge")
        split["surface_evidence"][trace.CURVATURE] = [[-.35, 2.], [-.35, 2.1]]
        with self.assertRaisesRegex(ValueError, "curvature changed"):
            trace.prove(whole, split)
        for k in ([1, -2], [0, 2], [True, 2], [.1]):
            split["surface_evidence"][trace.CURVATURE] = [pairs[0], k]
            with self.assertRaises(ValueError):
                trace.decode(trace.encode(split))

    def test_native_type_disagreement(self):
        raw = [0, 0, 1, 1, 0, 0, 0, 1, 0, 2000, -300]
        for kind, torus in ((4006, True), (4002, False), (True, False), (None, False)):
            with self.assertRaises(ValueError):
                self.measured(raw, kind=kind, torus=torus)
        whole, split = frame(False), frame(True)
        for data in (whole, split):
            data["surface_evidence"].update(native_surface_types=[4006, 4006],
                principal_curvatures_per_mm=[[-.3, 2.], [-.3, 2.]])
        split["surface_evidence"][trace.SURFACE_TYPES] = [4006, 4005]
        with self.assertRaisesRegex(ValueError, "surface type changed"):
            trace.prove(whole, split)
        for bad in ([4006, 4005], [4006], [4006.0, 4006], [True, True], [4001, 4001]):
            whole["surface_evidence"][trace.SURFACE_TYPES] = bad
            with self.assertRaises(ValueError):
                trace.decode(trace.encode(whole))

    def test_local_drift_precedes_unchanged_topology_and_identifies_sample(self):
        old, new = frame(False), frame(False)
        for state in old, new:
            state["surface_evidence"].update(native_surface_types=[4006, 4006],
                principal_curvatures_per_mm=[[.01, .3], [.01, .2]])
        new["surface_evidence"][trace.CURVATURE][1][0] = .015
        with self.assertRaisesRegex(ValueError, "curvature changed: witness_index=1 before_per_mm=.*after_per_mm="):
            trace.prove(old, new)
        new["surface_evidence"][trace.CURVATURE][1][0] = .01
        new["surface_evidence"]["normals"][0] = [1, 0, 0]
        with self.assertRaisesRegex(ValueError, "normals changed: witness_index=0"):
            trace.prove(old, new)
        with self.assertRaisesRegex(ValueError, "expected a sampled split or merge"):
            trace.prove(old, old)
