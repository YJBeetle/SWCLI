"""Identity and geometry controls for mixed native cut wall witnesses."""
import math
from copy import deepcopy
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from swcli.hosts import windows_pattern_witness as witness


class PatternWitness(unittest.TestCase):
    def setUp(self):
        self.target = NS(GetFaces=[])
        self.other = NS(GetFaces=[])
        self.face(self.other, 5)
        self.stock = self.face(self.target, 20)
        self.hits = []
        self.features = [NS(GetTypeName2="ICE", GetTypeName="Cut", GetFaces=[]),
                         NS(GetTypeName2="BlendCut", GetFaces=[])]
        self.pattern = NS(GetTypeName2="CirPattern", GetFaces=[])
        self.origin = [1, 2, 3]
        self.points = [[[[4, y, 3], [4, y+1, 3]], [[6, y, 3]]] for y in (5, 10)]
        for i in range(3):
            for feature, group in zip(self.features, self.points):
                for j, wall in enumerate(group):
                    face = self.face(self.target, 2+j)
                    (self.pattern if i else feature).GetFaces.append(face)
                    c, s = math.cos(2*math.pi*i/3), math.sin(2*math.pi*i/3)
                    for x, y, z in wall:
                        self.hits.append((face, [1+(x-1)*c, y, 3-(x-1)*s], [c, 0, -s]))
        self.target.GetFaces.reverse()
        for item in [self.target, self.other, self.pattern, *self.features]:
            item.GetFaceCount = lambda owner=item: len(owner.GetFaces)
        self.document = NS(GetType=1, GetUpdateStamp=12, GetSaveFlag=False,
                           ConfigurationManager=NS(ActiveConfiguration=NS(Name="Default")),
                           SketchManager=NS(ActiveSketch=None),
                           GetBodies2=lambda kind, _: [self.other, self.target] if kind == 0 else [])
        self.app = NS(IsSame=lambda a, b: int(a is b), ActiveDoc=self.document)
        sampler = patch.object(witness, "sample_faces", side_effect=self.sample)
        self.sampler = sampler.start()
        self.addCleanup(sampler.stop)

    def face(self, body, area):
        face = NS(GetBody=body, GetArea=area/1e6)
        body.GetFaces.append(face)
        return face

    def sample(self, bodies, points, *, normals):
        assert normals and len(bodies) == 1 and bodies[0].body is self.target
        for point in points:
            face, nearest, normal = min(self.hits, key=lambda hit: math.dist(hit[1], point))
            yield dict(face_index=next(i for i, member in enumerate(bodies[0].faces) if member is face),
                       tied_faces=1, input_mm=point, point_mm=nearest, outward_normal=normal,
                       distance_mm=math.dist(nearest, point))

    def observe(self, *, seed_only=False, **change):
        return witness.observe(self.app, self.document, self.features, None if seed_only else self.pattern,
                               **dict(dict(axis_origin_mm=self.origin, axis_direction=[0, 1, 0], total_instances=3,
                                           seed_wall_points_mm=self.points, wall_tolerance_mm=.001,
                                           target_body=self.target), **change))

    def test_mixed_seed_and_pattern_ownership_is_independent_of_census_order(self):
        baseline = self.observe(seed_only=True)
        self.assertEqual(len(baseline["instances"]), 1)
        self.assertEqual(baseline["seed_kinds"], ["Cut", "BlendCut"])
        self.assertEqual([len(indices) for indices in baseline["seed_face_indices"]], [2, 2])
        # Native pattern arrays may include other faces. Preserve that fact separately.
        self.pattern.GetFaces.insert(0, self.stock)
        proven = self.observe()
        self.assertEqual([row["instance"] for row in proven["instances"]], [0, 1, 2])
        self.assertEqual(proven["instances"][0], baseline["instances"][0])
        self.assertEqual(len(proven["copied_face_indices"]), 8)
        self.assertEqual(len(proven["pattern_face_indices"]), 9)
        self.assertEqual(proven["unwitnessed_pattern_face_indices"], [12])
        self.assertEqual(proven["update_stamp"], 12)

    def test_wrong_seed_group_or_reused_wall_rejects(self):
        for points in (self.points[::-1], [self.points[0], self.points[0]]):
            with self.subTest(points=points), self.assertRaisesRegex(ValueError, "own native seed"):
                self.observe(seed_wall_points_mm=points)

    def test_unwitnessed_seed_wall_and_wrong_pattern_owner_reject(self):
        with self.assertRaisesRegex(ValueError, "own native seed"):
            self.observe(seed_wall_points_mm=[self.points[0][:1], self.points[1]])
        self.pattern.GetFaces.pop()
        with self.assertRaisesRegex(ValueError, "native circular pattern"):
            self.observe()

    def test_equal_area_face_with_wrong_normal_rejects(self):
        face, point, normal = self.hits[-1]
        self.hits[-1] = face, point, [-x for x in normal]
        with self.assertRaisesRegex(ValueError, "wall normal"):
            self.observe()

    def test_shifted_area_rejects(self):
        self.pattern.GetFaces[0].GetArea *= 1.1
        with self.assertRaisesRegex(ValueError, "wall area"):
            self.observe()

    def test_tie_and_split_reject_even_with_native_member_faces(self):
        def invalid(bodies, points, *, normals):
            rows = list(self.sample(bodies, points, normals=normals))
            rows[1].update(change)
            return rows

        self.sampler.side_effect = invalid
        for change in (dict(tied_faces=2), dict(face_index=0), dict(distance_mm=.01)):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "split or ambiguous"):
                self.observe()

    def test_foreign_face_and_missing_target_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "specify a target"):
            self.observe(target_body=None)
        self.features[0].GetFaces[0] = self.other.GetFaces[0]
        with self.assertRaisesRegex(ValueError, "another body"):
            self.observe()

    def test_asymmetric_native_identity_rejects(self):
        original = self.features[0].GetFaces[0]
        wrapper = NS(GetBody=self.target)
        self.features[0].GetFaces[0] = wrapper
        self.app.IsSame = lambda a, b: int(a is b or (a is wrapper and b is original))
        with self.assertRaisesRegex(ValueError, "asymmetric object identity"):
            self.observe()

    def test_document_stamp_drift_rejects(self):
        def dirty(*args, **kwargs):
            self.document.GetUpdateStamp += 1
            return self.sample(*args, **kwargs)

        self.sampler.side_effect = dirty
        with self.assertRaisesRegex(ValueError, "document changed"):
            self.observe()

    def test_duplicate_and_nonfinite_points_reject_before_native_sampling(self):
        points = deepcopy(self.points)
        points[0][0][0][0] = math.nan
        for invalid in (points, [[[self.points[0][0][0]]*2, self.points[0][1]], self.points[1]]):
            with self.assertRaisesRegex(ValueError, "distinct finite witness points"):
                self.observe(seed_wall_points_mm=invalid)
        self.sampler.assert_not_called()
