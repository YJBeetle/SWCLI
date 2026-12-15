"""Synthetic negative controls for G19's strict same-sketch reference fallback."""
from contextlib import ExitStack
from types import SimpleNamespace as NS
import unittest
from unittest import mock
from swcli.hosts import windows_perpendicular_lines as native
from test_perpendicular_lines import Fixture

class PersistentRelationIdentityTests(unittest.TestCase):
    def setUp(self):
        self.f = Fixture()
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(self.f.patches())
        self.assertTrue(self.f.issue()["ok"])
        self.a, self.b = self.f.lines
        self.ca, self.cb = NS(**vars(self.a)), NS(**vars(self.b))
        self.relation = self.f.relations[0]
        self.relation.GetEntities = (self.cb, self.ca)
        self.relation.GetDefinitionEntities2 = (self.cb, self.ca)
        self.objects = {"line_a": self.a, "line_b": self.b}
        self.lines = {k: native._line(self.f.app, self.f.sketch, v) for k, v in self.objects.items()}
        self.refs = {id(self.a): b"a", id(self.b): b"b", id(self.ca): b"a", id(self.cb): b"b"}
        self.f.document.Extension.GetPersistReference3 = lambda obj: self.refs[id(obj)]
        self.stack.enter_context(mock.patch.object(native, "resolve_verified_reference", side_effect=lambda ext, ref: self.a if ref == b"a" else self.b))
    def check(self):
        return native.relation_pair(self.f.app, self.f.sketch, self.relation, self.lines, self.objects)
    def test_strict_evidence_and_both_arrays(self):
        self.check()
    def test_foreign_owner_and_different_endpoint(self):
        self.cb.GetSketch = object()
        with self.assertRaises(Exception): self.check()
        self.cb.GetSketch = self.f.sketch
        self.cb.GetStartPoint2 = NS(**vars(self.b.GetStartPoint2))
        with self.assertRaisesRegex(ValueError, "endpoint"): self.check()
    def test_wrong_or_missing_reference_and_duplicates(self):
        self.refs[id(self.cb)] = b"a"
        with self.assertRaisesRegex(ValueError, "persistent reference"): self.check()
        self.refs[id(self.cb)] = b"b"
        self.f.document.Extension.GetPersistReference3 = lambda obj: None
        with self.assertRaises(Exception): self.check()
        self.f.document.Extension.GetPersistReference3 = lambda obj: self.refs[id(obj)]
        self.relation.GetDefinitionEntities2 = (self.ca, self.ca)
        with self.assertRaises(Exception): self.check()
    def test_unavailable_resolution_and_ambiguous_original(self):
        with mock.patch.object(native, "resolve_verified_reference", side_effect=RuntimeError("unknown status")):
            with self.assertRaisesRegex(ValueError, "unknown status"): self.check()
        original = self.f.app.IsSame
        def same(x, y):
            if (x is self.a and y is self.b) or (x is self.b and y is self.a): return 1
            return original(x, y)
        self.f.app.IsSame = same
        with self.assertRaisesRegex(ValueError, "uniquely distinct"): self.check()
    def test_unknown_or_asymmetric_direct_identity_never_falls_back(self):
        original = self.f.app.IsSame
        for first, second in ((2, 0), (True, 0), (0, 1)):
            with self.subTest(first=first, second=second):
                def same(x, y):
                    if x is self.cb and y is self.b: return first
                    if x is self.b and y is self.cb: return second
                    return original(x, y)
                self.f.app.IsSame = same
                with mock.patch.object(native, "_strict_relation_fallback", wraps=native._strict_relation_fallback) as fallback:
                    with self.assertRaises(Exception): self.check()
                    fallback.assert_not_called()
    def test_reverse_sketch_identity_is_required(self):
        owner = object();self.cb.GetSketch = owner
        original = self.f.app.IsSame
        def same(x, y):
            if x is owner and y is self.f.sketch: return 1
            if x is self.f.sketch and y is owner: return 0
            return original(x, y)
        self.f.app.IsSame = same
        with self.assertRaisesRegex(ValueError, "owning sketch"): self.check()

if __name__ == '__main__': unittest.main()
