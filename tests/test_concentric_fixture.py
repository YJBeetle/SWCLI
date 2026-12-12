"""Simulate both native source lifetime outcomes without opening CAD."""
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest import TestCase, mock

from swcli.hosts.windows_assembly_target_observation import AssemblyTargetObservationError

with mock.patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts/ci"), *sys.path]):
    from gate_support.concentric_fixture import _close_pair


class CloseFixtureTests(TestCase):
    def setUp(self):
        self.source = Path("cylinder.SLDPRT").absolute()
        self.assembly = SimpleNamespace(GetTitle="aligned")
        self.part = object()  # Never read from the original proxy after closing ASM.
        self.current = SimpleNamespace(GetPathName=str(self.source), IsOpenedReadOnly=True,
                                       GetSaveFlag=False, GetTitle="cylinder")
        self.live = {"document": self.assembly}
        self.frame = {}
        self.app = SimpleNamespace(GetDocumentCount=mock.Mock(spec=[]), GetDocuments=(self.current,),
                                   CloseDoc=mock.Mock(), IsSame=mock.Mock(return_value=1))

    def close(self, *counts):
        self.live["document"] = self.assembly
        self.app.GetDocumentCount.side_effect = counts
        try:
            _close_pair(self.app, self.assembly, self.part, self.source,
                        lambda name, operation: operation(), self.live, self.frame)
        finally:
            self.assertIsNone(self.live["document"])

    def test_source_already_closed(self):
        self.close(0)
        self.assertEqual(self.frame["remaining_after_assembly_close"], 0)
        self.app.CloseDoc.assert_called_once_with("aligned")
        self.app.IsSame.assert_not_called()

    def test_remaining_source_verified_and_closed(self):
        self.close(1, 0)
        self.assertEqual(self.frame["remaining_after_assembly_close"], 1)
        self.assertEqual(self.app.IsSame.call_args_list,
                         [mock.call(self.current, self.part), mock.call(self.part, self.current)])
        self.assertEqual(self.app.CloseDoc.call_args_list, [mock.call("aligned"), mock.call("cylinder")])

    def test_unverified_remainder_is_never_closed(self):
        for obj, field, value in (
            (self.app, "GetDocuments", ()),
            (self.app, "GetDocuments", (self.current, self.current)),
            (self.app, "IsSame", lambda left, right: 0),
            (self.current, "GetPathName", str(self.source.with_name("other.SLDPRT"))),
            (self.current, "GetSaveFlag", True),
            (self.current, "IsOpenedReadOnly", False),
            (self.current, "GetTitle", ""),
        ):
            self.app.CloseDoc.reset_mock()
            with self.subTest(field=field), mock.patch.object(obj, field, value):
                with self.assertRaises(AssemblyTargetObservationError):
                    self.close(1)
                self.app.CloseDoc.assert_called_once_with("aligned")

    def test_unexpected_counts_and_failed_close(self):
        for counts in ((2,), (False,), (1, 1)):
            with self.subTest(counts=counts), self.assertRaises(AssemblyTargetObservationError):
                self.close(*counts)
