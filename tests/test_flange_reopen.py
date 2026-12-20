import math
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

from test_flange_chamfer_probe import finished, rim

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    import probe_flange_chamfer as writer
    import probe_flange_reopen as case


class ReopenTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.a, self.b = [Path(folder.name)/(n+".SLDPRT") for n in "ab"]
        self.a.write_bytes(b"pristine")
        self.b.write_bytes(b"saved")
        self.sha = case.digest(self.b)
        self.definition = Obj(Type=2, EqualDistance=False, TangentPropagation=False,
                              GetEdgeChamferDistance=lambda i: .002)
        self.feature = Obj(Name="倒角1", GetTypeName2="Chamfer", GetNextFeature=None,
                           GetDefinition=self.definition, GetFaces=["cone"], GetFaceCount=1)
        self.doc = Obj(Extension=Obj(NeedsRebuild2=0), FirstFeature=self.feature)
        self.app = Obj(IsSame=lambda a, b: int(a == b))
        self.events = []
        self.state = dict(modified=False, update_stamp=247)
        self.guard = Mock(side_effect=[self.state, self.state])

    def exercise(self):
        with patch.multiple(case, SHA=case.digest(self.a), _supported_chamfer_host=lambda a: True,
                            _healthy=Mock(), _guard=self.guard), patch.object(
                writer, "_volume", return_value=4157.027332), patch.object(
                writer, "_boundary"), patch.object(writer, "observe_part_edges_with_handles", return_value=(
                    dict(ok=True, edges=[rim(15, 0), rim(15, 4), rim(13, 6)]),
                    [Obj(edge=i) for i in range(3)])), patch.object(
                writer, "observe_part_faces_with_handles", return_value=(
                    dict(ok=True, faces=finished()), [Obj(face=i) for i in range(18)]+[Obj(face="cone")])):
            return case.run(self.app, self.doc, self.a, self.b, self.sha, lambda probe: self.events.append(probe))

    def test_passive_read_only(self):
        result = self.exercise()
        self.assertTrue(result["ok"])
        self.assertEqual(result["before"], result["after"])
        self.assertEqual(result["settings"]["second_distance_mm"], 2)
        self.assertEqual(self.guard.call_count, 2)
        for call in self.guard.call_args_list:
            self.assertTrue(call.kwargs["read_only"])

    def test_digest_before_and_after(self):
        self.b.write_bytes(b"wrong")
        with self.assertRaisesRegex(ValueError, "digest"):
            self.exercise()
        self.guard.assert_not_called()
        self.b.write_bytes(b"saved")

        def distance(i):
            self.b.write_bytes(b"modified")
            return .002

        self.definition.GetEdgeChamferDistance = distance
        with self.assertRaisesRegex(ValueError, "postcheck"):
            self.exercise()
        self.assertEqual(self.events[-1]["cleanup_errors"][0]["stage"], "files")

    def test_wrong_native_owner(self):
        self.feature.GetFaces = ["unrelated"]
        with self.assertRaisesRegex(ValueError, "own the cone"):
            self.exercise()

    def test_ambiguous_feature(self):
        self.feature.GetNextFeature = Obj(GetTypeName2="Chamfer", GetNextFeature=None)
        with self.assertRaisesRegex(ValueError, "complete tree"):
            self.exercise()

    def test_primary_failure_survives_stamp_change(self):
        self.definition.GetEdgeChamferDistance = lambda i: (.002, math.nan)[i]
        self.guard.side_effect = [self.state, dict(self.state, update_stamp=249)]
        with self.assertRaisesRegex(ValueError, "side 1"):
            self.exercise()
        self.assertEqual(self.events[-1]["cleanup_errors"][0]["stage"], "state")
        self.assertFalse(self.events[-1]["ok"])

    def test_dirty_or_needs_rebuild(self):
        self.doc.Extension.NeedsRebuild2 = 1
        with self.assertRaisesRegex(ValueError, "pending rebuild"):
            self.exercise()
        self.doc.Extension.NeedsRebuild2 = 0
        self.state["modified"] = True
        with self.assertRaisesRegex(ValueError, "dirty part"):
            self.exercise()
