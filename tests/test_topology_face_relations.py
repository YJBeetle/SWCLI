from dataclasses import replace

import unittest

from swcli.topology_face_relations import (
    FaceRelationRejected, FaceScope, PlanarFace, prove_face_rebind,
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
            ((LEFT, RIGHT), (0, 5), NOTCH, "boundary or in a removed"),
            ((LEFT, RIGHT), (-3, 5), NOTCH, "boundary or in a removed"),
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
