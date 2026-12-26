"""Offline pierce relation checks with distinct native sketch owners."""
from copy import copy
from types import SimpleNamespace as NS
import unittest

from swcli.hosts import windows_sketch_constraints as host


def point(sketch, local_id, y=0.0):
    return NS(_oleobj_=True, GetSketch=sketch, GetID=(0, local_id), X=.003, Y=y, Z=0.0)


class PierceMembers(unittest.TestCase):
    def setUp(self):
        self.app = NS(IsSame=lambda a, b: int(a is b))
        self.profiles = [object.__new__(host.Profile) for _ in range(2)]
        for item in self.profiles:
            item.app, item.sketch, item.segment_refs = self.app, NS(), False
        target, guide = self.profiles
        self.center = point(target.sketch, 1)
        self.line = NS(_oleobj_=True, GetSketch=guide.sketch, GetID=(0, 1), GetType=0,
                       ConstructionGeometry=False, GetLength=.010,
                       GetStartPoint2=point(guide.sketch, 2, -.005),
                       GetEndPoint2=point(guide.sketch, 3, .005))
        target.points = {(0, 1): (3., 0.)}
        guide.live = {(0, 0, 1): self.line}
        guide.rows = {(0, 0, 1): host._segment(self.line, 0, profile=True)}
        self.relation = NS(_oleobj_=True, GetRelationType=40, GetEntitiesCount=2, Suppressed=False,
                           GetEntitiesType=[2, 3], GetDefinitionEntities2=[self.line, self.center])
        self.expected = (40, ((0, 2, (0, 1)), (1, 3, (0, 0, 1))), 0)
        target.sketch.RelationManager = NS(GetRelationsCount=lambda i: [1, 0, 0, 1][i],
                                           GetRelations=lambda _: [self.relation])

    def signature(self):
        return host._signature(self.profiles, self.relation, None, "Default", False)[0]

    def test_definition_order_independent_of_types_for_add_and_readback(self):
        for types in ([2, 3], [3, 2]):
            self.relation.GetEntitiesType = types
            for definitions in ([self.line, self.center], [self.center, self.line]):
                self.relation.GetDefinitionEntities2 = definitions
                self.assertEqual(self.signature(), self.expected)
                graph, handles = host._graph(self.profiles, None, "Default", True)
                self.assertEqual(handles, {self.expected: self.relation})
                host._verify_change({}, graph, self.expected, "add")
                host._verify_change(graph, {}, self.expected, "remove")
                host._verify_change(graph, graph, self.expected, "verify")

    def test_reject_wrong_type_census(self):
        for types in ([2, 2], [2, 4], [2, True], [2.0, 3], [3], [3, 2, 3]):
            self.relation.GetEntitiesType = types
            with self.assertRaises(ValueError):
                self.signature()

    def test_missing_duplicate_wrong_owner_and_swapped_roles(self):
        wrong = copy(self.line)
        wrong.GetSketch = self.center.GetSketch
        for pair in ([self.center, self.center], [self.line, self.line], [self.line, point(NS(), 1)],
                     [wrong, point(self.line.GetSketch, 1)], [self.line, point(None, 1)]):
            self.relation.GetDefinitionEntities2 = pair
            with self.assertRaises(ValueError):
                self.signature()

    def test_ambiguous_or_asymmetric_identity(self):
        for code in (True, 2, 1):
            self.app.IsSame = lambda a, b: code
            with self.assertRaises(ValueError):
                self.signature()
        self.app.IsSame = lambda a, b: int(a is b or a is self.line.GetSketch)
        with self.assertRaises(ValueError):
            self.signature()

    def test_same_local_id_is_not_enough(self):
        bad = copy(self.line)
        bad.GetLength = .011
        for pair in ([self.line, point(self.center.GetSketch, 1, .001)], [bad, self.center],
                     [self.line, point(self.center.GetSketch, 3)]):
            self.relation.GetDefinitionEntities2 = pair
            with self.assertRaisesRegex(ValueError, "pierce GetDefinitionEntities2"):
                self.signature()

    def test_wrong_local_identity_rejected_by_target_comparison(self):
        self.profiles[0].points[(0, 8)] = (3., 0.)
        self.relation.GetDefinitionEntities2 = [self.line, point(self.center.GetSketch, 8)]
        graph, _ = host._graph(self.profiles, None, "Default", True)
        with self.assertRaises(ValueError):
            host._verify_change({}, graph, self.expected, "add")
