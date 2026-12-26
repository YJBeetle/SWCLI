"""Ordinary process recovery with no real Windows or subprocess calls."""

import queue
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from swcli.daemon import server


class OwnedTimeoutTests(unittest.TestCase):
    def setUp(self):
        self.api = Mock()
        self.events = SimpleNamespace(WAIT_OBJECT_0=0, WAIT_TIMEOUT=258, WaitForSingleObject=Mock())
        flags = SimpleNamespace(PROCESS_QUERY_INFORMATION=1024, PROCESS_TERMINATE=1, SYNCHRONIZE=1048576)
        modules = patch.dict(sys.modules, dict(win32api=self.api, win32event=self.events, win32con=flags))
        modules.start()
        self.addCleanup(modules.stop)
        with patch.object(server.WorkerManager, "_start_worker"):
            self.manager = m = server.WorkerManager()
        m._start_worker = Mock(side_effect=AssertionError("unexpected automatic startup"))
        m.host = dict(process_id=1234, owned_by_daemon=True, shared_interactive=False)
        self.handle = Mock()
        m._owned_process = (1234, self.handle)
        self.proc = m._process = Mock()
        self.proc.is_alive.return_value = True
        self.proc.terminate.side_effect = lambda: setattr(self.proc.is_alive, "return_value", False)
        m._request_queue = Mock()
        m._response_queue = Mock()
        m._response_queue.get.side_effect = queue.Empty
        m._lifecycle_queue = queue.Queue()

    def timeout(self):
        result = self.manager.call(dict(request_id="first", operation="document.list", timeout_ms=1))
        self.assertEqual(result["error"]["code"], "WorkerTimeout")
        return result["error"]["message"]

    def assert_uncertain(self):
        m = self.manager
        expected = m.host.copy()
        self.assertIn("Could not verify", self.timeout())
        m._lifecycle_queue.put(dict(event="host-disconnected", error=dict(code="HostDisconnected")))
        state = m.health()
        self.assertEqual(state["host"], expected)
        self.assertFalse(state["host_connected"])
        self.assertTrue(state["recovery_required"])
        second = m.call(dict(request_id="second", operation="document.list", timeout_ms=1))
        self.assertEqual(second["error"]["code"], "OwnedHostRecoveryRequired")
        m._request_queue.put.assert_called_once()
        m._start_worker.assert_not_called()
        self.assertIsNone(m._owned_process)

    def test_creation_time_and_com_identity_checked_before_retaining(self):
        app = SimpleNamespace(_oleobj_=object(), GetProcessID=lambda: 1234)
        sample, retained = Mock(), Mock()
        self.api.OpenProcess.side_effect = [sample, retained]
        with patch.object(server, "_process_created", return_value=101):
            token = server._owned_creation_time(app, 1234)
            self.assertEqual(token, 101)
            self.assertEqual(server._retain_owned_process(1234, token), (1234, retained))
        sample.Close.assert_called_once()
        retained.Close.assert_not_called()

    def test_com_pid_changed(self):
        with patch.object(server, "_process_created", return_value=101):
            app = SimpleNamespace(_oleobj_=object(), GetProcessID=5678)
            self.assertIsNone(server._owned_creation_time(app, 1234))
        self.api.OpenProcess.return_value.Close.assert_called_once()

    def test_pid_reuse_before_binding_refuses_cleanup(self):
        with patch.object(server, "_process_created", return_value=102):
            self.manager._owned_process = server._retain_owned_process(1234, 101)
        self.api.OpenProcess.return_value.Close.assert_called_once()
        self.assert_uncertain()
        self.api.TerminateProcess.assert_not_called()

    def test_unavailable_binding_does_not_kill_by_pid(self):
        self.api.OpenProcess.side_effect = PermissionError()
        self.manager._owned_process = server._retain_owned_process(1234, 101)
        self.assert_uncertain()
        self.api.TerminateProcess.assert_not_called()

    def test_ready_host_pid_differs(self):
        self.manager.host["process_id"] = 1235
        self.assert_uncertain()
        self.api.TerminateProcess.assert_not_called()
        self.handle.Close.assert_called_once()

    def test_terminate_failed(self):
        self.events.WaitForSingleObject.return_value = 258
        self.api.TerminateProcess.side_effect = PermissionError()
        self.assert_uncertain()
        self.api.TerminateProcess.assert_called_once_with(self.handle, 1)
        self.handle.Close.assert_called_once()

    def test_termination_not_confirmed(self):
        self.events.WaitForSingleObject.side_effect = [258, 258]
        self.assert_uncertain()
        self.api.TerminateProcess.assert_called_once_with(self.handle, 1)
        self.handle.Close.assert_called_once()

    def test_worker_still_alive(self):
        self.proc.terminate.side_effect = None
        self.assert_uncertain()
        self.proc.kill.assert_called_once()
        self.api.TerminateProcess.assert_not_called()
        self.assertIs(self.manager._process, self.proc)

    def test_natural_host_exit(self):
        self.events.WaitForSingleObject.return_value = 0
        self.timeout()
        self.api.TerminateProcess.assert_not_called()
        self.handle.Close.assert_called_once()
        self.assertIsNone(self.manager._recovery_required)
        self.assertFalse(self.manager.host)

    def test_exit_confirmed_on_same_handle(self):
        self.events.WaitForSingleObject.side_effect = [258, 0]
        self.timeout()
        self.api.TerminateProcess.assert_called_once_with(self.handle, 1)
        self.events.WaitForSingleObject.assert_called_with(self.handle, 5000)
        self.handle.Close.assert_called_once()
        self.assertIsNone(self.manager._recovery_required)
        self.assertFalse(self.manager.host)

    def test_disconnect_releases_handle_without_terminating(self):
        self.manager._lifecycle_queue.put(dict(event="host-disconnected", error=dict(code="HostDisconnected")))
        self.manager.health()
        self.handle.Close.assert_called_once()
        self.api.TerminateProcess.assert_not_called()

    def test_release_failed(self):
        self.events.WaitForSingleObject.return_value = 0
        self.handle.Close.side_effect = OSError()
        self.assert_uncertain()
        self.api.TerminateProcess.assert_not_called()

    def test_missing_ownership_not_treated_as_successful_exit(self):
        self.manager.host.pop("owned_by_daemon")
        self.assert_uncertain()
        self.api.TerminateProcess.assert_not_called()

    def test_startup_records_private_binding_without_disclosing_handle(self):
        for created in (101, None):
            with self.subTest(created=created):
                ctx = Mock()
                events = queue.Queue()
                ctx.Queue.side_effect = [Mock(), Mock(), events]
                host = self.manager.host
                events.put(dict(ok=True, phase="host-acquired", host=host, owned_created=created))
                events.put(dict(ok=True, phase="ready", host=host))
                reporter = Mock()
                with patch.object(server.multiprocessing, "get_context", return_value=ctx), \
                        patch.object(server, "_process_created", return_value=101):
                    manager = server.WorkerManager(startup_reporter=reporter)
                self.assertEqual(manager.health()["host"], dict(host, platform="windows"))
                reporter.assert_called_once_with(dict(host, platform="windows"))
                if created:
                    self.assertEqual(manager._owned_process, (1234, self.api.OpenProcess.return_value))
                else:
                    self.assertIsNone(manager._owned_process)
                ctx.Process.return_value.is_alive.return_value = False
                manager.close()
                self.assertIsNone(manager._owned_process)
                self.api.TerminateProcess.assert_not_called()
