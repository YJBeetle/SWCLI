"""Portable controls for one-shot selection ownership at the COM boundary."""

from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock

from swcli.hosts.windows_owned_selection import OwnedSelection


class OwnedSelectionTests(unittest.TestCase):
    def setUp(self):
        self.rows = []
        self.doc = NS(ClearSelection2=Mock(side_effect=lambda _: self.rows.clear()))
        self.app = NS(ActiveDoc=self.doc, IsSame=lambda a, b: int(a is b))
        self.manager = NS(
            GetSelectedObjectCount2=lambda mark: sum(mark in (-1, m) for m, _ in self.rows),
            GetSelectedObjectMark=lambda i: self.rows[i - 1][0],
            GetSelectedObject6=lambda i, mark: [obj for m, obj in self.rows if m == mark][i - 1],
        )
        self.selection = OwnedSelection(self.app, self.doc, self.manager)
        self.edge = object()
        self.selection.append(1, self.edge, lambda: self.rows.append((1, self.edge)) is None)

    def test_created_feature_may_replace_consumed_input(self):
        created = object()
        self.rows[:] = [(0, created)]
        self.selection.clear(created)
        self.doc.ClearSelection2.assert_called_once_with(True)
        self.rows.append((1, self.edge))
        self.selection.clear()
        self.assertEqual(self.rows, [(1, self.edge)])

    def test_unmarked_impostor_is_preserved(self):
        self.rows[:] = [(0, object())]
        with self.assertRaises(RuntimeError):
            self.selection.clear(object())
        self.doc.ClearSelection2.assert_not_called()

    def test_failed_append_does_not_claim_partial_result(self):
        seed = object()
        self.assertFalse(self.selection.append(4, seed, lambda: self.rows.append((4, seed)) is not None))
        with self.assertRaises(RuntimeError):
            self.selection.clear()
        self.doc.ClearSelection2.assert_not_called()

    def test_native_consumption_needs_no_clear(self):
        self.rows.clear()
        self.selection.clear()
        self.doc.ClearSelection2.assert_not_called()

    def test_asymmetric_identity_blocks_clear(self):
        proxy = object()
        self.rows[:] = [(1, proxy)]
        self.app.IsSame = lambda a, b: int(a is b or a is proxy)
        with self.assertRaises(RuntimeError):
            self.selection.clear()
        self.doc.ClearSelection2.assert_not_called()

    def test_clear_error_is_not_retried(self):
        self.doc.ClearSelection2.side_effect = RuntimeError("unknown outcome")
        with self.assertRaisesRegex(RuntimeError, "unknown outcome"):
            self.selection.clear()
        self.selection.clear()
        self.doc.ClearSelection2.assert_called_once_with(True)
