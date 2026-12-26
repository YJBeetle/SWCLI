"""Pierce definitions must bind a unique point and crossing line despite two internal points."""
from copy import copy
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

import test_sketch_pierce_members as fixtures
from swcli.hosts import windows_constraint_selection as selection
from swcli.hosts import windows_pierce as pierce
from swcli.hosts import windows_segment_edit as segments
from swcli.hosts import windows_sketch_constraints as host


class NoInterface(Exception):
    hresult = -2147467262


class PiercePair(unittest.TestCase):
    def setUp(self):
        fixtures.PierceMembers.setUp(self)
        self.target, self.guide = self.profiles
        self.target.frame = [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0]
        self.guide.frame = [1, 0, 0, 0, 0, 1, 0, -1, 0, 0, 0, 0, 1, 0, 0, 0]
        self.circle = NS(_oleobj_=True, GetSketch=self.target.sketch, GetID=(1, 2), GetType=1,
                         GetCenterPoint2=self.center, IsCircle=1, GetRadius=.001, ConstructionGeometry=False)
        self.center.Type = 0
        for p, obj, roles in ((self.target, self.circle, ["center"]), (self.guide, self.line, ["start", "end"])):
            p.sketch.GetSketchSegments = [obj]
            row = host._segment(obj, 0, profile=True)
            row["references"] = dict.fromkeys(roles)
            p.rows = {(obj.GetType, *obj.GetID): row}
            p.refresh()
        self.definition, self.actual = copy(self.center), copy(self.center)
        self.internal = fixtures.point(self.target.sketch, 9)
        self.internal.Type = -1
        self.relation.GetEntitiesType = (2, 2)
        self.relation.GetDefinitionEntities2 = [self.line, self.definition]
        self.relation.GetEntities = [self.internal, self.actual]
        self.native = {b"point": self.center, b"line": self.line, b"circle": self.circle}
        self.refs = {id(p): b"point" for p in (self.center, self.definition, self.actual)}
        self.refs.update({id(self.line): b"line", id(self.circle): b"circle"})
        self.doc = NS(Extension=NS(GetPersistReference3=lambda obj: self.refs[id(obj)]))

        def bind(obj, name):
            if name in getattr(obj, "interfaces", ()):
                return obj
            raise NoInterface()

        self.line.interfaces = ("ISketchLine", "ISketchSegment")
        for point in (self.definition, self.actual, self.internal):
            point.interfaces = ("ISketchPoint",)
        for mock in (patch.object(pierce, "OfficialInterfaces", return_value=NS(bind_dispatch=bind)),
                     patch.object(selection, "resolve_verified_reference", lambda ext, value: self.native[value]),
                     patch.object(segments, "resolve_verified_reference", lambda ext, value: self.native[value])):
            mock.start()
            self.addCleanup(mock.stop)
        self.bound = selection.bind_inputs(self.app, self.doc, self.target, {self.expected[1][0]: self.center})

    def check(self, **options):
        return host._signature(self.profiles, self.relation, self.doc, "Default", False, **options)[0]

    def test_write_and_reopen_with_independently_reordered_arrays(self):
        for i in range(2):
            self.relation.GetDefinitionEntities2.reverse()
            for j in range(2):
                self.relation.GetEntities.reverse()
                self.assertEqual(self.check(pierce_inputs=(self.center, self.line), pierce_refs=self.bound),
                                 self.expected)
                graph, handles = host._graph(self.profiles, self.doc, "Default", True)
                self.assertEqual(handles, {self.expected: self.relation})
                host._verify_change({}, graph, self.expected, "add")

    def test_duplicate_or_missing_external_relation_count_is_rejected(self):
        for count, external, reason in ((2, 1, "duplicate relation"), (1, 0, "external relation mismatch")):
            self.target.sketch.RelationManager = NS(
                GetRelationsCount=lambda index: (count, 0, 0, external)[index],
                GetRelations=lambda _: [self.relation] * count)
            with self.assertRaisesRegex(ValueError, reason):
                host._graph(self.profiles, self.doc, "Default", True)

    def test_same_key_and_coordinates_do_not_authorize_a_different_point(self):
        for point in (self.definition, self.actual):
            self.refs[id(point)] = b"other"
            self.native[b"other"] = copy(self.center)
            with self.assertRaisesRegex(ValueError, "resolved point differs"):
                self.check()
            self.refs[id(point)] = b"point"

    def test_post_add_center_wrapper_is_checked_against_pre_write_point(self):
        current = copy(self.center)
        self.circle.GetCenterPoint2 = current
        self.refs[id(current)] = b"point"
        options = dict(pierce_inputs=(self.center, self.line), pierce_refs=self.bound)
        self.assertEqual(self.check(**options), self.expected)
        self.refs[id(current)] = b"other"
        self.native[b"other"] = current
        with self.assertRaisesRegex(ValueError, "differs from original"):
            self.check(**options)

    def test_input_binding_is_required_and_must_still_match(self):
        for obj in (None, self.bound):
            if obj:
                self.bound.points[(0, 1)] = ((1, 1, 2), "start", b"point")
            with self.assertRaises(ValueError):
                self.check(pierce_inputs=(self.center, self.line), pierce_refs=obj)

    def test_endpoint_alias_and_guide_substitution(self):
        line = copy(self.line)
        self.relation.GetDefinitionEntities2[0] = line
        self.refs[id(line)] = b"line"
        with self.assertRaisesRegex(ValueError, "guide line identity"):
            self.check()
        self.app.IsSame = lambda a, b: int(a is b or {id(a), id(b)} == {id(line), id(self.line)})
        line.GetEndPoint2 = copy(self.line.GetEndPoint2)
        with self.assertRaisesRegex(ValueError, "point identity"):
            self.check()

    def test_unknown_asymmetric_point_and_foreign_owners(self):
        for code in (2, True, 1):
            self.app.IsSame = lambda a, b: code if a is self.actual and b is self.center else int(a is b)
            with self.assertRaisesRegex(ValueError, "unsupported or asymmetric"):
                self.check()
        self.app.IsSame = lambda a, b: int(a is b)
        self.actual.GetSketch = self.guide.sketch
        with self.assertRaisesRegex(ValueError, "foreign pierce point"):
            self.check()

    def test_bad_internal_witness_and_interfaces(self):
        for obj, name, value in ((self.internal, "X", .0031), (self.internal, "Z", float("nan")),
                                 (self.internal, "Type", 0), (self.definition, "Type", False),
                                 (self.actual, "Type", -1), (self.internal, "GetID", self.center.GetID),
                                 (self.line, "interfaces", ("ISketchSegment",)),
                                 (self.actual, "interfaces", ("ISketchSegment", "ISketchPoint")),
                                 (self.relation, "GetEntities", [self.actual])):
            with self.subTest(name=name, value=value), patch.object(obj, name, value):
                with self.assertRaises(ValueError):
                    self.check()

    def test_local_point_cleanup_does_not_prove_external_line(self):
        point, line = self.expected[1]
        selection.verify_selected(self.app, self.doc, self.target, point, self.actual, self.center, self.bound)
        with self.assertRaisesRegex(ValueError, "without a verified local segment binding"):
            selection.verify_selected(self.app, self.doc, self.guide, line, copy(self.line), self.line, self.bound)

    def test_model_intersection_and_unique_role(self):
        with patch.object(self.guide, "frame", self.target.frame):
            with self.assertRaisesRegex(ValueError, "cross sketch plane"):
                self.check()
        self.target.membership[(1, 3, 5), "center"] = self.center.GetID
        with self.assertRaisesRegex(ValueError, "unique point role"):
            self.check()
