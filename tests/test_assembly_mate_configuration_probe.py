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
