"""The temporary volume census has its own per-part budget and ordered large-face checks."""
from types import SimpleNamespace
from unittest import TestCase, mock

from swcli.hosts import windows_multibody_references as refs
from swcli.hosts.windows_topology_references import PersistentReferenceTopologyChanged as Changed


class VolumeFacesTests(TestCase):
    def setUp(self):
        self.solids = []
        self.doc = SimpleNamespace(GetBodies2=lambda kind, visible: self.solids if kind == 0 else [])
        self.calls = 0
        self.app = SimpleNamespace(IsSame=self.same)
        self.read = mock.Mock(side_effect=lambda obj, method: getattr(obj, method)())
        patcher = mock.patch.object(refs, "_volume_member", self.read)
        patcher.start()
        self.addCleanup(patcher.stop)

    def same(self, a, b):
        self.calls += 1
        return int(a is b)

    def add(self, n):
        body = SimpleNamespace(GetFaceCount=lambda: n, GetFirstFace=lambda: chain[0],
                               GetFaces=lambda: body.array)
        chain = [SimpleNamespace(GetBody=lambda: body) for _ in range(n)]
        for i, face in enumerate(chain):
            face.GetNextFace = lambda i=i: chain[i + 1] if i + 1 < n else None
        body.array = chain.copy()
        self.solids.append(body)
        return body

    def observe(self):
        return refs.observe_volume_census(self.app, self.doc)

    def test_linear_budget_and_unchanged_snapshot_limit(self):
        for n in (65, 128, 129, 463, 762, 2048):
            with self.subTest(n=n):
                self.solids.clear()
                self.calls = 0
                self.add(n)
                refs.confirm_volume_census(self.app, self.observe(), self.observe())
                self.assertLessEqual(self.calls, 10 * n + 2)
                with self.assertRaisesRegex(refs.PersistentReferenceUnsupportedScope, "limit=64"):
                    refs.observe_census(self.app, self.doc, faces_only=True)

    def test_total_rejected_before_either_face_array(self):
        for sizes in ((2049,), (1024, 1025), (64, 1985)):
            with self.subTest(sizes=sizes):
                self.solids.clear()
                for n in sizes:
                    self.add(n).GetFaces = self.fail
                with self.assertRaisesRegex(refs.PersistentReferenceUnsupportedScope, "actual=2049, limit=2048"):
                    self.observe()
                self.read.assert_not_called()

    def test_mixed_sizes_permit_body_and_small_face_reordering(self):
        small = self.add(64)
        for n in (65, 463, 1456):
            self.add(n)
        before = self.observe()
        self.solids.reverse()
        small.array.reverse()
        refs.confirm_volume_census(self.app, before, self.observe())

    def test_malformed_enumerations(self):
        body = self.add(65)
        faces = body.array
        for array, reason in ((faces[:-1], "incomplete"), (faces[:-1] + faces[:1], "chain disagrees"),
                              (faces[::-1], "chain disagrees")):
            with self.subTest(reason=reason), self.assertRaisesRegex(Changed, reason):
                body.array = array
                self.observe()
        body.array = faces
        faces[-1].GetNextFace = lambda: faces[0]
        with self.assertRaisesRegex(Changed, "chain exceeds"):
            self.observe()
        faces[22].GetNextFace = lambda: None
        with self.assertRaisesRegex(Changed, "chain disagrees"):
            self.observe()

    def test_foreign_owner_even_when_forward_identity_appears_valid(self):
        body = self.add(65)
        foreign = object()
        body.array[-1].GetBody = lambda: foreign
        self.app.IsSame = lambda a, b: int(a is b or (a is body and b is foreign))
        with self.assertRaisesRegex(Changed, "owner"):
            self.observe()

    def test_replacement_and_asymmetry_between_passes(self):
        body = self.add(65)
        before = self.observe()
        old = body.array[-1]
        new = SimpleNamespace(GetNextFace=lambda: None, GetBody=lambda: body)
        body.array[-2].GetNextFace = lambda: new
        body.array[-1] = new
        after = self.observe()
        for forward in (False, True):
            self.app.IsSame = lambda a, b: int(a is b or (forward and a is old and b is new))
            with self.assertRaisesRegex(Changed, "changed at index 64"):
                refs.confirm_volume_census(self.app, before, after)

    def test_count_drift_across_paths(self):
        body = self.add(65)
        before = self.observe()
        body.array.pop()
        body.GetFaceCount = lambda: 64
        with self.assertRaisesRegex(Changed, "count changed"):
            refs.confirm_volume_census(self.app, before, self.observe())
