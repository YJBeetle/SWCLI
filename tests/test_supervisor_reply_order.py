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
        self.assertTrue(self.m.shutdown({"request_id": "confirm"})["result"]["stopping"])
        self.m._request_queue.put.assert_called_once()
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
