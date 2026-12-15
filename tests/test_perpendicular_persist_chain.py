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
        def resolve(ext, obj):
            reference = native._reference_bytes(ext.GetPersistReference3(obj))
            if reference == b"a":
                return self.a
            if reference == b"b":
                return self.b
            raise ValueError("unknown reference")
        self.stack.enter_context(mock.patch.object(native, "_persist_resolved", side_effect=resolve))
    def check(self):
        return native.relation_pair(self.f.app, self.f.sketch, self.relation, self.lines, self.objects)
    def test_closed_sketch_proxy_must_resolve_to_the_original(self):
        originals = {name: (self.lines[name], obj) for name, obj in self.objects.items()}
        def check(phase):
            native._check_original_line(self.f.app, "line_a", self.lines["line_a"], self.ca,
                                        originals, phase, sketch=self.f.sketch)
        check("after-sketch-exit")
        check("part-observation")
        with self.assertRaisesRegex(ValueError, "identity changed"):
            check("active-sketch")
        self.refs[id(self.ca)] = b"b"
        with self.assertRaisesRegex(ValueError, "persistent reference"):
            check("after-sketch-exit")
        self.refs[id(self.ca)] = b"a"
        self.ca.GetStartPoint2 = NS(**vars(self.a.GetStartPoint2))
        with self.assertRaisesRegex(ValueError, "endpoint"):
            check("part-observation")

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
        with mock.patch.object(native, "_persist_resolved", side_effect=RuntimeError("unknown status")):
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

class RelationGraphTests(unittest.TestCase):
    def run_case(self, codes=(2, 2), corrupt=None):
        f = Fixture()
        original = f.app.IsSame
        def add(entities, kind):
            census = f.add_binary(entities, kind)
            returned = NS(**vars(census))
            if corrupt == "duplicate":
                returned.GetEntities = (entities[0], entities[0])
            if corrupt == "suppressed":
                returned.Suppressed = True
            if corrupt == "definition":
                returned.GetDefinitionEntities2 = ()
            def same(a, b):
                if a is returned and b is census:
                    return codes[0]
                if b is returned and a is census:
                    return codes[1]
                return original(a, b)
            f.app.IsSame = same
            return returned
        f.manager.AddRelation.side_effect = add
        with f.patches(), mock.patch.object(native, "_persist_resolved",
                side_effect=lambda ext, obj: None if corrupt == "reference" else obj):
            result = f.issue()
        f.manager.AddRelation.assert_called_once()
        return result

    def test_unsupported_wrappers_need_both_exact_bindings(self):
        result = self.run_case()
        self.assertTrue(result["ok"], result)
        for change in ("duplicate", "suppressed", "definition", "reference"):
            with self.subTest(change=change):
                self.assertFalse(self.run_case(corrupt=change)["ok"])

    def test_only_symmetric_integer_unsupported_can_use_graph(self):
        for codes in ((0, 0), (1, 2), (2, 1), (2, 0), (True, True), (2., 2.), (None, None)):
            with self.subTest(codes=codes):
                self.assertFalse(self.run_case(codes)["ok"])

class OriginalLineDiagnosticTests(unittest.TestCase):
    def test_identity_failure_preserves_phase_and_rejects_even_if_refs_match(self):
        a, b = object(), object()
        app = NS(IsSame=lambda x, y: int(x is y), ActiveDoc=NS(Extension=object()))
        line = ((1, 2), False, (((1, 4), (0, 0, 0)), ((2, 4), (1, 1, 0))))
        with mock.patch.object(native, "_persist_resolved", return_value=b) as resolve:
            with self.assertRaisesRegex(ValueError, r"after-sketch-exit line_a .*direct=\(0, 0\)"):
                native._check_original_line(app, "line_a", line, b, {"line_a": (line, a)}, "after-sketch-exit")
            self.assertEqual(resolve.call_count, 2)
    def test_key_change_still_rejects_with_same_pointer(self):
        a = object()
        app = NS(IsSame=lambda x, y: int(x is y))
        line = ((1, 2), False, ())
        with self.assertRaisesRegex(ValueError, "identity changed"):
            native._check_original_line(app, "line_a", ((1, 3), False, ()), a,
                                        {"line_a": (line, a)}, "active-sketch")

class IndependentInspectionIdentityTests(unittest.TestCase):
    """Fake COM controls exercise the complete independent inspection graph."""
    def run_case(self, corrupt=None):
        f = Fixture()
        with f.patches():
            made = f.issue()
            self.assertTrue(made['ok'], made)
            originals = tuple(f.lines)
            enumerated = tuple(NS(**vars(obj)) for obj in originals)
            entities = tuple(NS(**vars(obj)) for obj in originals)
            definitions = tuple(NS(**vars(obj)) for obj in originals)
            f.sketch.segments = list(enumerated)
            relation = f.relations[0]
            relation.GetEntities = entities
            relation.GetDefinitionEntities2 = definitions
            mapping = {id(obj): originals[index] for group in (originals, enumerated, entities, definitions)
                       for index, obj in enumerate(group)}
            if corrupt == 'enum-reference': mapping[id(enumerated[0])] = originals[1]
            if corrupt == 'entity-reference': mapping[id(entities[0])] = originals[1]
            if corrupt == 'definition-reference': mapping[id(definitions[1])] = originals[0]
            if corrupt == 'missing-reference': mapping.pop(id(definitions[0]))
            if corrupt == 'foreign-sketch': definitions[1].GetSketch = object()
            if corrupt == 'wrong-endpoint': entities[0].GetStartPoint2 = NS(**vars(originals[0].GetStartPoint2))
            if corrupt == 'duplicate-relation': relation.GetDefinitionEntities2 = (definitions[0], definitions[0])
            if corrupt == 'duplicate-canonical': mapping[id(enumerated[1])] = originals[0]
            if corrupt == 'line-type': entities[1].GetType = 1
            original_same = f.app.IsSame
            if corrupt == 'direct-match-wrong-reference':
                mapping[id(entities[0])] = originals[1]
                def same(a, b):
                    if (a is entities[0] and b is originals[0]) or (b is entities[0] and a is originals[0]):
                        return 1
                    return original_same(a, b)
                f.app.IsSame = same
            if corrupt == 'unknown-identity':
                def same(a, b):
                    if a is originals[0] and b is originals[1]: return 2
                    return original_same(a, b)
                f.app.IsSame = same
            if corrupt == 'asymmetric-endpoint':
                x, y = originals[0].GetStartPoint2, originals[1].GetStartPoint2
                def same(a, b):
                    if a is x and b is y: return 0
                    if a is y and b is x: return 1
                    return original_same(a, b)
                f.app.IsSame = same
            f.document.IsOpenedReadOnly = True
            f.document.GetSaveFlag = False
            f.document.GetPathName = 'G19.SLDPRT'
            stamp = f.document.GetUpdateStamp
            def resolve(ext, obj):
                if id(obj) not in mapping: raise ValueError('missing reference')
                return mapping[id(obj)]
            with mock.patch.object(native, '_persist_resolved', side_effect=resolve):
                result = f.issue(native.INSPECT)
            self.assertEqual(f.document.GetUpdateStamp, stamp)
            self.assertFalse(result['modification_may_have_happened'])
            return result

    def test_independent_inspect_anchors_enumeration_and_both_relation_arrays(self):
        result = self.run_case()
        self.assertTrue(result['ok'], result)

    def test_ambiguous_or_foreign_graph_is_refused(self):
        for corrupt in ('enum-reference', 'entity-reference', 'definition-reference',
                        'missing-reference', 'foreign-sketch', 'wrong-endpoint',
                        'duplicate-relation', 'duplicate-canonical', 'line-type',
                        'unknown-identity', 'asymmetric-endpoint', 'direct-match-wrong-reference'):
            with self.subTest(corrupt=corrupt):
                result = self.run_case(corrupt)
                self.assertFalse(result['ok'], result)
