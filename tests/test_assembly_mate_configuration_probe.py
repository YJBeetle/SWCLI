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


class PeerSuppressionTests(unittest.TestCase):
    @staticmethod
    def row(suppressed, pose, linked):
        from gate_support.assembly_mate_configuration_probe import MATE_NAME

        return dict(mates=[dict(name=MATE_NAME, type="MateParallel", suppressed=suppressed)],
                    instances={"fixture": dict(transform=pose, fixed=False,
                                               associations=[["fixed", "fixture"]] if linked else [])})

    def test_only_peer_suppression_and_association_can_change(self):
        from gate_support.assembly_mate_configuration_probe import verify_suppression

        baseline = self.row(False, [0, 1, 2], True)
        peer = self.row(True, [0, 1, 2], False)
        verify_suppression(baseline, baseline, baseline, peer)
        with self.assertRaisesRegex(RuntimeError, "unexpected suppression matrix"):
            verify_suppression(baseline, baseline, peer, peer)
        with self.assertRaisesRegex(RuntimeError, "peer pose"):
            verify_suppression(baseline, baseline, baseline, self.row(True, [0, 0, 2], False))


class NamedSuppressionTests(unittest.TestCase):
    def test_named_reads_keep_active_context_and_match_exact_bits(self):
        from gate_support.assembly_mate_configuration_probe import observe_named_suppression

        snapshots = {"active": "A", "update_stamp": 8, "modified": False}
        query = Mock(side_effect=[(False,), (True,)])
        keep = Mock()
        observe_named_suppression({"A": False, "B": True}, lambda: snapshots.copy(), query, keep)
        self.assertEqual([call.args for call in query.call_args_list], [("A",), ("B",)])
        self.assertEqual(keep.call_args.args[1]["before"], keep.call_args.args[1]["after"])

    def test_dirty_change_is_recorded_and_rejected(self):
        from gate_support.assembly_mate_configuration_probe import observe_named_suppression

        state = Mock(side_effect=[{"modified": False}, {"modified": True}])
        keep = Mock()
        with self.assertRaisesRegex(RuntimeError, "changed assembly state"):
            observe_named_suppression({"A": False}, state, lambda name: (False,), keep)
        self.assertTrue(keep.call_args.args[1]["after"]["modified"])

    def test_ambiguous_result_is_rejected(self):
        from gate_support.assembly_mate_configuration_probe import observe_named_suppression

        with self.assertRaisesRegex(RuntimeError, "differs"):
            observe_named_suppression({"A": False}, lambda: {}, lambda name: (0,), Mock())
