"""One outstanding trial must not terminate or silently reuse its source process."""
import queue
import threading
import unittest
from unittest.mock import Mock, patch

from swcli import experiments
from swcli.daemon import server
from tests.test_experiments import IDS, PLAN


def request(rid, op="document.list", session="owner"):
    data = dict(api_version="swcli/v1", request_id=rid, timeout_ms=1, session_id=session,
                operation=op, parameters={})
    if op in experiments.OPERATIONS:
        data.update(IDS)
        data["parameters"] = dict(PLAN, **({"preview_id": "xp-" + "a"*32} if op == experiments.APPLY else {}))
    return server.validate_request(data)


def inventory(rid, session="owner"):
    return server._success_response(
        rid, dict(ok=True, action="document.list", session_id=session,
                  documents=[], count=0, current_document_id=None))


class ExperimentRecoveryTests(unittest.TestCase):
    def setUp(self):
        mock_run = patch.object(server, "_end_owned_process")
        self.kill = mock_run.start()
        self.addCleanup(mock_run.stop)
        self.manager = m = object.__new__(server.WorkerManager)
        self.proc = m._process = Mock()
        self.proc.is_alive.return_value = True
        self.proc.terminate.side_effect = lambda: setattr(self.proc.is_alive, "return_value", False)
        self.handle = Mock()
        m._owned_process = (1234, self.handle)
        m.host = dict(process_id=1234, owned_by_daemon=True, shared_interactive=False)
        m.host_platform = "windows"
        m._lock = threading.Lock()
        m._recovery_required = None
        m._lifecycle_queue = queue.Queue()
        m._request_queue = Mock()
        m._response_queue = queue.Queue()
        m._start_worker = Mock()

    def timeout(self, op=experiments.PREVIEW):
        original = request("trial", op)
        failure = self.manager.call(original)
        self.assertEqual(failure["error"]["code"], "WorkerTimeout")
        self.assertNotIn("result", failure)
        self.assertTrue(self.manager.health()["recovery_required"])
        self.proc.terminate.assert_not_called()
        self.kill.assert_not_called()
        return original

    def test_timeout_waits_for_settlement_and_its_own_fresh_inventory(self):
        m = self.manager
        original = self.timeout()
        self.assertEqual(m.call(request("early"))["error"]["code"], "ExperimentRecoveryRequired")
        self.assertEqual(m.call(request("another-write", experiments.APPLY))["error"]["code"],
                         "ExperimentRecoveryRequired")
        late = server._success_response("trial", {"preview_id": "private", "cleanup_errors": []})
        m._response_queue.put(late)
        self.assertFalse(m.shutdown({"request_id": "shutdown"})["success"])
        self.assertFalse(m.call(request("other-user", session="foreign"))["success"])
        self.assertTrue(m.call(original)["replayed"])
        self.assertEqual(m._response_queue.qsize(), 1)
        m._request_queue.put.assert_called_once_with(original)
        m._response_queue.put(inventory("fresh"))
        self.assertEqual(m.call(request("fresh")), inventory("fresh"))
        self.assertTrue(m.health()["host_connected"])
        self.assertFalse(m.health()["recovery_required"])
        self.assertEqual(m.call(original)["error"]["code"], "WorkerTimeout")
        self.assertNotIn("private", str(m._request_cache))
        m._response_queue.put(inventory("normal", "foreign"))
        self.assertTrue(m.call(request("normal", session="foreign"))["success"])
        self.assertEqual(m._request_queue.put.call_count, 3)
        self.proc.terminate.assert_not_called()
        m._start_worker.assert_not_called()
        self.kill.assert_not_called()

    def test_timed_out_inspection_keeps_the_same_worker_and_drains_that_reply_once(self):
        m = self.manager
        self.timeout(experiments.APPLY)
        m._response_queue.put(server._error_response("trial", "OperationFailed", "business error"))
        self.assertEqual(m.call(request("lagged"))["error"]["code"], "WorkerTimeout")
        self.assertFalse(m.call(request("early"))["success"])
        m._response_queue.put(inventory("lagged"))
        m._response_queue.put(server._error_response("busy", "HostBusy", "try later"))
        self.assertEqual(m.call(request("busy"))["error"]["code"], "HostBusy")
        self.assertTrue(m.health()["recovery_required"])
        m._response_queue.put(inventory("ok"))
        self.assertTrue(m.call(request("ok"))["success"])
        self.assertFalse(m.health()["recovery_required"])
        self.proc.terminate.assert_not_called()
        self.kill.assert_not_called()

    def test_cleanup_failure_cannot_become_a_successful_inspection(self):
        self.timeout()
        m = self.manager
        late = server._error_response("trial", "ExperimentCleanupFailed", "uncertain")
        late["result"] = {"cleanup_errors": ["unknown directory"]}
        m._response_queue.put(late)
        self.assertEqual(m.call(request("check"))["error"]["code"], "ExperimentHostUncertain")
        m._request_queue.put.assert_called_once()
        m.close()
        self.kill.assert_not_called()

    def test_late_wrong_id_never_authorizes_recovery(self):
        self.timeout()
        m = self.manager
        m._response_queue.put(inventory("unrelated"))
        self.assertEqual(m.call(request("check"))["error"]["code"], "ExperimentHostUncertain")
        m._request_queue.put.assert_called_once()
        self.kill.assert_not_called()

    def test_wrong_session_inventory_remains_uncertain(self):
        self.timeout()
        m = self.manager
        m._response_queue.put(server._success_response("trial", {}))
        m._response_queue.put(inventory("check", session="other"))
        failure = m.call(request("check"))
        self.assertEqual(failure["error"]["code"], "ExperimentHostUncertain")
        self.assertNotIn("result", failure)
        self.kill.assert_not_called()

    def test_unexpected_worker_exit_does_not_replace_the_lost_session(self):
        self.timeout()
        self.proc.is_alive.return_value = False
        self.assertEqual(self.manager.call(request("check"))["error"]["code"], "ExperimentHostUncertain")
        self.manager._start_worker.assert_not_called()
        self.kill.assert_not_called()

    def test_external_shutdown_while_pending_does_not_force_kill_cad(self):
        self.timeout()
        self.manager.close()
        self.kill.assert_not_called()

    def test_terminal_restore_failure_preserves_the_source(self):
        m = self.manager
        response = server._error_response("trial", "NativeCommandRestoreFailed", "failed to restore")
        m._response_queue.put(response)
        self.assertEqual(m.call(request("trial", experiments.APPLY)), response)
        self.assertFalse(m.call(request("stop-reuse"))["success"])
        self.kill.assert_not_called()
        m._request_queue.put.assert_called_once()

    def test_ordinary_owned_worker_timeout_policy_is_unchanged(self):
        self.assertEqual(self.manager.call(request("ordinary"))["error"]["code"], "WorkerTimeout")
        self.proc.terminate.assert_called_once()
        self.kill.assert_called_once_with((1234, self.handle), 1234)
        self.handle.Close.assert_called_once_with()
