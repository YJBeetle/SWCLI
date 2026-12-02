"""Process-only controls for the bounded native supervisor."""
import importlib.util
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/ci/supervise-revolve-angle-edit-native.py"
SPEC = importlib.util.spec_from_file_location("revolve_angle_supervisor", SCRIPT)
gate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gate)


class SupervisorTests(unittest.TestCase):
    def exercise(self, live, inventory, worker, timeout):
        child = Mock()
        states = iter((*live,))
        child.poll.side_effect = lambda: next(states, 0)
        child.wait.return_value = 0 if worker.get("success") else 1
        handle = Mock()
        owner = Mock()
        identity = {"pid": 23}
        owner.capture.return_value = (handle, identity)
        owner.process_identity.return_value = identity
        owner.exited.side_effect = lambda handle: bool(worker.get("success") or owner.terminate.called)
        result = {}
        with patch.object(gate, "candidates", side_effect=worker["snapshots"]), \
                patch.object(gate, "solidworks_process_ids", side_effect=inventory), \
                patch.object(gate.time, "monotonic", side_effect=timeout), \
                patch.object(gate.time, "sleep"):
            gate.supervise(child, None, owner, "exe", 0, Mock(), result, 5, lambda handle: 0)
        return child, owner, result

    def test_unbound_timeout_does_not_terminate_discovered_process(self):
        child, owner, result = self.exercise(
            [None, None], [[23]], {"snapshots": [{}]}, [0, 6, 6])
        child.kill.assert_called_once()
        owner.terminate.assert_not_called()
        self.assertFalse(result["success"])
        self.assertEqual(result["pids_after"], [23])

    def test_bound_timeout_terminates_only_the_retained_handle(self):
        snapshot = {"writer": {"capture_observation": {"observed_identity": {"pid": 23}}}}
        child, owner, result = self.exercise(
            [None, None, None, None], [[23], []], {"snapshots": [snapshot, {}, {}]}, [0, 1, 6, 6])
        child.kill.assert_called_once()
        owner.terminate.assert_called_once_with(owner.capture.return_value[0], {"pid": 23})
        self.assertEqual(result["forced_termination"], ["writer"])
        self.assertEqual(result["first_error"]["type"], "TimeoutError")
        self.assertFalse(result["success"])

    def test_clean_writer_and_reader_exits(self):
        writer = {"writer": {"capture_observation": {"observed_identity": {"pid": 23}}}}
        reader = {"reader": writer["writer"]}
        child, owner, result = self.exercise(
            [None, None, None, 0, 0, 0], [[23], [23], []],
            {"success": True, "snapshots": [writer, {}, {}, reader, {"success": True}]}, [0, 1, 2])
        self.assertTrue(result["success"])
        child.kill.assert_not_called()
        owner.terminate.assert_not_called()

    def test_persistence_failure_after_binding_stops_worker_before_cad(self):
        identity = {"pid": 23}
        handle = Mock()
        calls = []
        child = Mock()
        child.poll.return_value = None
        child.kill.side_effect = lambda: calls.append("kill-worker")
        child.wait.side_effect = lambda **kwargs: calls.append("wait-worker") or 7
        owner = Mock()
        owner.capture.return_value = (handle, identity)
        owner.process_identity.return_value = identity
        owner.exited.side_effect = lambda _: "terminate-cad" in calls
        owner.terminate.side_effect = lambda *_: calls.append("terminate-cad")
        handle.Close.side_effect = lambda: calls.append("close-handle")
        snapshot = {"writer": {"capture_observation": {"observed_identity": identity}}}
        result = {}
        with patch.object(gate, "candidates", return_value=snapshot), \
                patch.object(gate, "solidworks_process_ids", side_effect=[[23], []]), \
                patch.object(gate.sys, "stderr"):
            gate.supervise(child, None, owner, "exe", 0, Mock(side_effect=OSError("disk full")),
                           result, 5, lambda _: 1)
        self.assertEqual(calls, ["kill-worker", "wait-worker", "terminate-cad", "close-handle"])
        self.assertEqual(result["first_error"], {"type": "OSError", "message": "disk full"})
        self.assertEqual(result["native_exit_codes"], {"writer": 1})
        self.assertFalse(result["success"])
