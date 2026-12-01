"""Offline controls for the private configuration switch receipts."""
import sys
from pathlib import Path
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "ci"))
from gate_support.assembly_mate_configuration_probe import select_configuration


class ConfigurationSwitchTests(unittest.TestCase):
    def test_select_records_both_configurations_and_native_return(self):
        names = ("original", "peer")
        for before, returned, after in (("peer", None, "peer"), ("original", True, "peer"),
                                        ("original", False, "original")):
            with self.subTest(before=before, returned=returned, after=after):
                current = Mock(side_effect=[(before, names), (after, names)])
                show = Mock(return_value=returned)
                persist = Mock()
                args = ("peer", set(names), current, show, persist)
                if returned is False:
                    with self.assertRaisesRegex(RuntimeError, "configuration switch failed"):
                        select_configuration(*args)
                else:
                    select_configuration(*args)
                if returned is None:
                    show.assert_not_called()
                else:
                    show.assert_called_once_with("peer")
                self.assertEqual(current.call_count, 2)
                persist.assert_called_once_with(dict(
                    before=before, requested="peer", attempted=returned is not None,
                    returned=returned, after=after, names_after=list(names),
                ))


class ConfigurationIdentityTests(unittest.TestCase):
    @staticmethod
    def check(active_id, peer_id=2, expected=None):
        from types import SimpleNamespace
        from gate_support.assembly_mate_configuration_probe import configuration_ids

        native = {"original": SimpleNamespace(Name="original", GetID=1),
                  "peer": SimpleNamespace(Name="peer", GetID=peer_id)}
        active = SimpleNamespace(Name="original", GetID=active_id)
        return configuration_ids(active, tuple(native), native.get, getattr, expected)

    def test_same_id_with_distinct_wrappers(self):
        self.assertEqual(self.check(1), ("original", {"original": 1, "peer": 2}))

    def test_named_lookup_has_different_id(self):
        with self.assertRaisesRegex(RuntimeError, "active and named configuration IDs differ"):
            self.check(9)

    def test_distinct_names_cannot_share_id(self):
        with self.assertRaisesRegex(RuntimeError, "configuration IDs collide"):
            self.check(1, peer_id=1)

    def test_reopen_id_drift_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "persisted configuration IDs changed"):
            self.check(1, peer_id=3, expected={"original": 1, "peer": 2})
