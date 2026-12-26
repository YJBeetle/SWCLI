"""A delayed control reply must never be returned to an ordinary RPC."""
import queue
import unittest
from unittest.mock import patch

from swcli.daemon import server
import test_experiment_timeout as trial


class SupervisorReplyTests(unittest.TestCase):
    def setUp(self):
        self.case = trial.ExperimentRecoveryTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.m = self.case.manager

    def timeout_shutdown(self):
        with patch.object(self.m._response_queue, "get", side_effect=queue.Empty), \
                patch.object(server.time, "monotonic", side_effect=[0.0, 16.0, 16.0]):
            first = self.m.shutdown({"request_id": "stop"})
        self.assertEqual(first["error"]["code"], "ShutdownTimeout")
        self.assertEqual(self.m.health()["recovery_error"]["code"], "ShutdownPending")

    def test_no_dispatch_until_correlated_refusal_even_for_same_id(self):
        self.timeout_shutdown()
        m = self.m
        self.assertEqual(m.call(trial.request("stop"))["error"]["code"], "ShutdownPending")
        self.assertEqual(m.shutdown({"request_id": "stop2"})["error"]["code"], "ShutdownPending")
        m._request_queue.put.assert_called_once()
        m._response_queue.put(server._error_response("stop", "ActiveDocument", "still open"))
        for rid in ("stop", "next2"):
            m._response_queue.put(trial.inventory(rid))
            self.assertEqual(m.call(trial.request(rid)), trial.inventory(rid))
        self.assertTrue(m.health()["host_connected"])
        self.assertEqual(m._request_queue.put.call_count, 3)
        self.assertTrue(m._response_queue.empty())
        self.case.kill.assert_not_called()

    def test_late_success_cannot_be_cached_or_accepted_as_an_inventory(self):
        self.timeout_shutdown()
        self.m._response_queue.put(server._success_response("stop", {"stopping": True}))
        response = self.m.call(trial.request("next"))
        self.assertFalse(response["success"])
        self.assertEqual(response["request_id"], "next")
        self.assertNotIn("result", response)
        self.assertFalse(self.m.health()["host_connected"])
        self.case.proc.join.side_effect = lambda **_: setattr(self.case.proc.is_alive, "return_value", False)
        self.assertTrue(self.m.shutdown({"request_id": "confirm"})["result"]["stopping"])
        self.case.proc.join.assert_called_once_with(timeout=15.0)
        self.m._request_queue.put.assert_called_once()
        self.m.close()
        self.case.proc.terminate.assert_not_called()
        self.case.kill.assert_not_called()

    def test_late_shutdown_ack_while_worker_is_finalizing_preserves_host_on_close(self):
        self.timeout_shutdown()
        self.m._response_queue.put(server._success_response("stop", {"stopping": True}))
        delayed = self.m.shutdown({"request_id": "confirm"})
        self.assertEqual(delayed["error"]["code"], "ShutdownTimeout")
        self.assertFalse(self.m.call(trial.request("next"))["success"])
        self.m._request_queue.put.assert_called_once()
        self.m.close()
        self.case.kill.assert_not_called()

    def test_immediate_ack_and_slow_exit_can_finish_without_second_dispatch(self):
        self.m._response_queue.put(server._success_response("stop", {"stopping": True}))
        delayed = self.m.shutdown({"request_id": "stop"})
        self.assertEqual(delayed["error"]["code"], "ShutdownTimeout")
        self.case.proc.is_alive.return_value = False
        self.assertTrue(self.m.shutdown({"request_id": "confirm"})["success"])
        self.m._request_queue.put.assert_called_once()
        self.m.close()
        self.case.kill.assert_not_called()

    def test_late_mismatched_id_does_not_reopen_worker(self):
        self.timeout_shutdown()
        self.m._response_queue.put(server._error_response("unrelated", "ActiveDocument", "still open"))
        self.assertEqual(self.m.call(trial.request("next"))["error"]["code"], "WorkerResponseMismatch")
        self.m._request_queue.put.assert_called_once()
        self.case.kill.assert_not_called()

    def test_business_reply_does_not_authorize_shutdown(self):
        self.m._response_queue.put(trial.inventory("stop"))
        response = self.m.shutdown({"request_id": "stop"})
        self.assertEqual(response["error"]["code"], "WorkerResponseMismatch")
        self.assertFalse(self.m.health()["host_connected"])
        self.case.kill.assert_not_called()

    def test_unknown_business_outcome_replays_only_the_correlated_failure(self):
        self.m._response_queue.put(trial.inventory("unrelated"))
        request = trial.request("one")
        failure = self.m.call(request)
        self.assertEqual(failure["error"]["code"], "WorkerResponseMismatch")
        self.assertNotIn("unrelated", str(self.m._request_cache))
        self.assertEqual(failure["request_id"], "one")
        self.assertEqual(self.m.call(request), dict(failure, replayed=True))
        self.assertFalse(self.m.call(trial.request("next"))["success"])
        self.m._request_queue.put.assert_called_once_with(request)
        self.case.kill.assert_not_called()

    def test_stopping_result_is_not_a_business_reply_even_with_the_same_id(self):
        self.m._response_queue.put(server._success_response("one", {"stopping": True}))
        self.assertEqual(self.m.call(trial.request("one"))["error"]["code"], "WorkerResponseMismatch")
        self.case.kill.assert_not_called()

    def test_restore_failure_fences_queue_before_lifecycle_event(self):
        req = trial.request("trial", trial.experiments.PREVIEW)
        failed = server._error_response("trial", "NativeModelFailure", "first error")
        failed["result"] = {"ok": False, "mutation": {"may_have_changed": True}}
        self.m._response_queue.put(server._worker_reply(
            failed, command_failed=False, trial_failed=True,
        ))
        self.assertEqual(self.m.call(req), failed)
        self.assertEqual(self.m.call(req), dict(failed, replayed=True))
        second = self.m.call(trial.request("next"))
        self.assertEqual(second["error"]["code"], "ExperimentHostUncertain")
        self.m._lifecycle_queue.put({"event": "host-disconnected", "error": failed["error"]})
        self.assertEqual(self.m.health()["recovery_error"]["code"], "ExperimentHostUncertain")
        self.m._request_queue.put.assert_called_once_with(req)
        self.m.close()
        self.case.kill.assert_not_called()

    def test_legacy_cleanup_failure_on_attached_process_never_ends_cad(self):
        self.m.host["owned_by_daemon"] = False
        req = dict(trial.request("preview"), operation="document.preview-variables")
        failed = server._error_response("preview", "PreviewCleanupFailed", "first")
        failed["result"] = {"cleanup_errors": ["close failed"]}
        self.m._response_queue.put(failed)
        self.assertEqual(self.m.call(req), failed)
        self.assertFalse(self.m.call(trial.request("next"))["success"])
        self.m._request_queue.put.assert_called_once_with(req)
        self.case.kill.assert_not_called()

    def test_unmarked_experiment_cleanup_failure_cannot_dispatch_again(self):
        req = trial.request("trial", trial.experiments.PREVIEW)
        failed = server._error_response("trial", "ExperimentCleanupFailed", "uncertain")
        failed["result"] = {"cleanup_errors": ["unknown snapshot"]}
        self.m._response_queue.put(failed)
        self.assertEqual(self.m.call(req), failed)
        self.assertFalse(self.m.call(trial.request("next"))["success"])
        self.m._request_queue.put.assert_called_once_with(req)
        self.case.kill.assert_not_called()

    def test_late_retirement_is_not_permission_to_inspect(self):
        req = trial.request("trial", trial.experiments.PREVIEW)
        self.assertEqual(self.m.call(req)["error"]["code"], "WorkerTimeout")
        self.m._response_queue.put(server._worker_reply(
            server._error_response("trial", "BusinessError", "first"),
            command_failed=False, trial_failed=True,
        ))
        self.assertEqual(self.m.call(trial.request("next"))["error"]["code"], "ExperimentHostUncertain")
        self.m._request_queue.put.assert_called_once_with(req)
        self.case.kill.assert_not_called()

    def test_restore_flag_overrules_success_and_never_leaks_internal_control(self):
        response = server._worker_reply(
            trial.inventory("test"), command_failed=True, trial_failed=False,
        )
        self.m._response_queue.put(response)
        failed = self.m.call(trial.request("test"))
        self.assertFalse(failed["success"])
        self.assertEqual(failed["result"], trial.inventory("test")["result"])
        self.assertNotIn("_worker_retirement", failed)
        self.assertNotIn("_worker_retirement", str(self.m._request_cache))
        self.assertFalse(self.m.call(trial.request("next"))["success"])
        self.m._request_queue.put.assert_called_once()
        self.case.kill.assert_not_called()
