from dataclasses import replace

import unittest

from swcli.topology_face_relations import (
    FaceRelationRejected, FaceScope, PlanarFace, prove_face_merge, prove_face_rebind,
)


SCOPE = FaceScope(r"c:\proof\part.sldprt", "Default", "body-1",
                  (("assembly/part-1", "Default"),))
SOURCE = PlanarFace("original", SCOPE, ("y", 15, 1), (-20, 0, 20, 10))
LEFT = replace(SOURCE, identity="left", bounds=(-20, 0, -3, 10))
RIGHT = replace(SOURCE, identity="right", bounds=(3, 0, 20, 10))
NOTCH = (-3, 0, 3, 10)


class FaceRelationTests(unittest.TestCase):
    def test_notch_split_proves_partition_and_unique_witness(self):
        result = prove_face_rebind(SOURCE, (RIGHT, LEFT), (-10, 5), removed_bounds=NOTCH)
        self.assertEqual(result["relation"], "split")
        self.assertEqual(result["target_identity"], "left")
        self.assertEqual(result["scope"]["occurrence_path"], [["assembly/part-1", "Default"]])
        self.assertEqual(result["removed_bounds"], list(NOTCH))
        self.assertEqual([face["identity"] for face in result["targets"]], ["right", "left"])

    def test_split_rejects_wrong_or_ambiguous_matches(self):
        cases = [
            ((LEFT, RIGHT), (0, 5), NOTCH, "partition face interior"),
            ((LEFT, RIGHT), (-3, 5), NOTCH, "partition face interior"),
            ((LEFT, RIGHT), (-10, 5), None, "does not cover"),
            ((LEFT, replace(RIGHT, bounds=(-12, 0, 20, 10))), (-10, 5), None, "overlaps"),
            ((LEFT, replace(RIGHT, identity=LEFT.identity)), (-10, 5), NOTCH, "duplicate"),
            ((LEFT, replace(RIGHT, plane=("y", 9, 1))), (-10, 5), NOTCH, "oriented plane"),
            ((LEFT, replace(RIGHT, scope=replace(SCOPE, configuration="Alt"))),
             (-10, 5), NOTCH, "scope"),
            ((LEFT, replace(RIGHT, scope=replace(SCOPE, occurrence_path=(("part-2", "Default"),)))),
             (-10, 5), NOTCH, "scope"),
        ]
        for targets, witness, removed, error in cases:
            with self.subTest(error=error, witness=witness):
                with self.assertRaisesRegex(FaceRelationRejected, error):
                    prove_face_rebind(SOURCE, targets, witness, removed_bounds=removed)

    def test_merge_proves_inverse_notch_partition(self):
        result = prove_face_merge((LEFT, RIGHT), SOURCE, (10, 5), restored_bounds=NOTCH)
        self.assertEqual(result["relation"], "merge")
        self.assertEqual(result["source_identity"], "right")
        self.assertEqual(result["target_identity"], "original")
        self.assertEqual(result["restored_bounds"], list(NOTCH))

    def test_merge_rejects_witness_in_restored_region(self):
        with self.assertRaisesRegex(FaceRelationRejected, "partition face interior"):
            prove_face_merge((LEFT, RIGHT), SOURCE, (0, 5), restored_bounds=NOTCH)

    def test_merge_rejects_cross_instance_candidates(self):
        other = replace(SCOPE, occurrence_path=(("other-subassembly", "Default"),
                                                ("assembly/part-1", "Default")))
        with self.assertRaisesRegex(FaceRelationRejected, "scope"):
            prove_face_merge((LEFT, replace(RIGHT, scope=other)), SOURCE, (10, 5),
                             restored_bounds=NOTCH)

    def test_touching_rectangles_and_overlap_reject_for_split_and_merge(self):
        left = replace(LEFT, bounds=(-20, 0, 0, 10))
        right = replace(RIGHT, bounds=(0, 0, 20, 10))
        overlapping = replace(right, bounds=(-12, 0, 20, 10))
        for prove in (lambda members, point: prove_face_rebind(SOURCE, members, point),
                      lambda members, point: prove_face_merge(members, SOURCE, point)):
            with self.assertRaisesRegex(FaceRelationRejected, "partition face interior"):
                prove((left, right), (0, 5))
            with self.assertRaisesRegex(FaceRelationRejected, "overlaps"):
                prove((left, overlapping), (-10, 5))

    def test_same_parent_different_nested_leaf_rejects_both_directions(self):
        def scope_for(leaf):
            return replace(SCOPE, occurrence_path=(("nested-child-1", "Default"),
                                                  (leaf, "Default")))

        first, second = scope_for("box-1"), scope_for("box-2")
        whole = replace(SOURCE, scope=first)
        members = (replace(LEFT, scope=first), replace(RIGHT, scope=second))
        with self.assertRaisesRegex(FaceRelationRejected, "scope"):
            prove_face_rebind(whole, members, (-10, 5), removed_bounds=NOTCH)
        with self.assertRaisesRegex(FaceRelationRejected, "scope"):
            prove_face_merge(members, whole, (-10, 5), restored_bounds=NOTCH)
