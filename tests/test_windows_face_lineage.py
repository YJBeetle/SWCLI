import unittest
from types import SimpleNamespace
from unittest.mock import patch

from swcli.hosts.windows_face_lineage import trace_face_references
from swcli.topology_references import _b64
from swcli.topology_face_relations import FaceScope, PlanarFace


def face(key):
    return PlanarFace(_b64(key), FaceScope("part", "default", "body"), ("y", 1, 1), (0, 0, 4, 5))


class FaceTraceTests(unittest.TestCase):
    def trace(self, old, current, status=0, same=lambda x, y: int(x == y)):
        with patch("swcli.hosts.windows_face_lineage.resolve_verified_reference",
                   side_effect=lambda ext, ref: ref), patch(
                   "swcli.hosts.windows_face_lineage._resolve_native",
                   side_effect=lambda ext, ref: (b"a", status)):
            return trace_face_references(SimpleNamespace(IsSame=same), None, list(map(face, old)),
                                         list(map(face, current)))

    def test_trace_is_not_geometric_partition(self):
        self.assertEqual(self.trace([b"x"], [b"b", b"a"])[0]["match"], 1)
        self.assertEqual([r["match"] for r in self.trace([b"x", b"y"], [b"a"])], [0, 0])
        self.assertIsNone(self.trace([b"x"], [b"b"])[0]["match"])
        self.assertEqual(self.trace([b"x"], [b"a"], 4)[0],
                         dict(match=None, status=4, present=True, pairs=[]))

    def test_ambiguous_or_unreadable(self):
        for same in (lambda x, y: True, lambda x, y: 2, lambda x, y: int(x < y)):
            with self.assertRaises(ValueError):
                self.trace([b"x"], [b"b"], same=same)
        with self.assertRaises(ValueError):
            self.trace([b"x"], [b"a", b"a"])
        with self.assertRaises(ValueError):
            self.trace([b"x"], [b"a"], False)
