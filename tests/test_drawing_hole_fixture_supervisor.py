import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch


folder = Path(__file__).resolve().parents[1] / "scripts/ci"
spec = importlib.util.spec_from_file_location("hole_fixture_supervisor", folder / "run-drawing-hole-table-fixture.py")
gate = importlib.util.module_from_spec(spec)
with patch.object(sys, "path", [str(folder), *sys.path]):
    spec.loader.exec_module(gate)


class HoleFixtureSupervisorTests(unittest.TestCase):
    def setUp(self):
        self.daemon = Mock()
        self.daemon.poll.return_value = None
        self.daemon.wait.return_value = 0
        self.lease = (Mock(), {"pid": 47})
        self.bind = Mock(return_value=self.lease)
        self.drive = Mock(return_value=0)
        self.stop = Mock(return_value=0)
        self.cleanup = Mock(return_value={"cad_exit_code": 0, "cad_signaled_before_cleanup": True})
        self.checkpoint = Mock()

    def run_supervisor(self):
        return gate.supervise(self.daemon, bind=self.bind, drive=self.drive,
                              stop=self.stop, cleanup=self.cleanup, checkpoint=self.checkpoint)

    def test_natural_exit(self):
        self.assertTrue(self.run_supervisor()["ok"])
        self.cleanup.assert_called_once_with(self.lease, False)
        self.daemon.kill.assert_not_called()

    def test_bound_timeout_only_cleans_retained_cad(self):
        self.drive.side_effect = TimeoutError("fixture time exceeded")
        self.assertEqual(self.run_supervisor()["first_error"]["stage"], "fixture")
        self.cleanup.assert_called_once_with(self.lease, True)
        self.daemon.kill.assert_called_once()

    def test_unbound_timeout_does_not_touch_cad(self):
        self.bind.side_effect = TimeoutError("no owned PID")
        self.assertEqual(self.run_supervisor()["first_error"]["stage"], "bind")
        self.cleanup.assert_not_called()
        self.drive.assert_not_called()

    def test_admission_persistence_failure_prevents_driver(self):
        self.checkpoint.side_effect = [OSError("cannot persist admission"), None]
        self.assertEqual(self.run_supervisor()["first_error"]["stage"], "persist-admission")
        self.drive.assert_not_called()
        self.cleanup.assert_called_once_with(self.lease, True)
