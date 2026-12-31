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
