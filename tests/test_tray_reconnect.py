import sys
import unittest
from unittest import mock

from swcli import windows_tray as tray
from swcli.daemon import main, server


class DesktopTests(unittest.TestCase):
    def setUp(self):
        self.gui = mock.Mock()
        self.api = mock.Mock()
        self.events = mock.Mock(WAIT_TIMEOUT=258)
        self.events.WaitForSingleObject.return_value = 258
        self.gui.MessageBox.return_value = 6
        modules = mock.patch.dict(sys.modules, win32gui=self.gui, win32api=self.api,
                                  win32event=self.events, win32con=mock.Mock(
                                      IDYES=6, MB_YESNO=4, MB_ICONWARNING=48, MB_DEFBUTTON2=256))
        modules.start()
        self.addCleanup(modules.stop)

    def test_unique_pid_confirmation_defaults_to_no_and_pins_handle(self):
        connect = mock.Mock()
        with mock.patch.object(tray, "_candidate", return_value=42):
            tray._confirm_target(connect)
        self.assertIn("PID 42", self.gui.MessageBox.call_args.args[1])
        self.assertTrue(self.gui.MessageBox.call_args.args[3] & 256)
        self.assertEqual(connect.call_args.args[0], 42)
        self.api.OpenProcess.return_value.Close.assert_called_once()

    def test_cancel_or_replacement_never_launches(self):
        connect, launch = mock.Mock(), mock.Mock()
        with mock.patch.object(tray, "_candidate", return_value=42):
            self.gui.MessageBox.return_value = 7
            self.assertIsNone(tray._confirm_target(connect, launch=launch))
            self.gui.MessageBox.return_value = 6
            self.events.WaitForSingleObject.side_effect = [258, 0]
            with self.assertRaises(RuntimeError):
                tray._confirm_target(connect, launch=launch)
        connect.assert_not_called()
        launch.assert_not_called()

    def test_no_target_only_desktop_start_can_launch(self):
        launch, connect = mock.Mock(), mock.Mock()
        with mock.patch.object(tray, "_candidate", return_value=None):
            tray._confirm_target(connect, launch=launch)
            with self.assertRaises(RuntimeError):
                tray._confirm_target(connect)
        launch.assert_called_once_with()
        connect.assert_not_called()

    def test_session_filter_and_ambiguous_target(self):
        with mock.patch("swcli.host_processes.solidworks_process_ids", return_value=[1, 2]), \
                mock.patch.object(tray, "_session", side_effect=[5, 5, 6, 5, 5, 5]):
            self.assertEqual(tray._candidate(), 1)
            with self.assertRaises(RuntimeError):
                tray._candidate()

    def test_live_status(self):
        controller = tray.TrayController("127.0.0.1:18495", manager_factory=mock.Mock())
        controller._view = mock.Mock()
        controller._supervisor = mock.Mock()
        controller._allow_reconnect = True
        controller._supervisor.health.side_effect = [
            {"host_connected": True}, {"recovery_error": {"code": "HostDisconnected"}},
            {"recovery_error": {"code": "SharedHostRecoveryRequired"}}]
        controller._closed.wait = mock.Mock(side_effect=[False, False, True])
        with mock.patch.object(controller._closed, "is_set", side_effect=[False] * 6 + [True]):
            controller._monitor()
        self.assertEqual(controller._view.post.call_args_list, [
            mock.call("health", ("已连接", False)), mock.call("health", ("已断开", True)),
            mock.call("health", ("连接异常", False))])

    def test_stale_daemon_does_not_report_start_success(self):
        with mock.patch.object(main.sys, "platform", "win32"), mock.patch.object(
                main, "call_daemon", return_value={"success": True, "result": {
                    "worker_alive": True, "host_connected": False}}):
            self.assertEqual(main.start_daemon()["error"]["code"], "HostNotReady")


class ReconnectTests(unittest.TestCase):
    def setUp(self):
        with mock.patch.object(server.WorkerManager, "_start_worker"):
            self.manager = server.WorkerManager()
        self.manager._recovery_required = {"code": "HostDisconnected"}
        self.manager._start_worker = mock.Mock(side_effect=self.start)
        self.pid = 42

    def start(self):
        self.assertTrue(self.manager.attach_existing)
        self.manager._process = mock.Mock()
        self.manager.host = {"owned_by_daemon": False, "process_id": self.pid, "shared_interactive": True}

    def test_reconnect_and_refuse_second_attach(self):
        verify = mock.Mock()
        self.manager.reconnect_existing(42, verify)
        self.assertEqual(verify.call_count, 2)
        self.assertTrue(self.manager.health()["host_connected"])
        with self.assertRaises(RuntimeError):
            self.manager.reconnect_existing(42, verify)
        self.manager._start_worker.assert_called_once()

    def test_wrong_com_pid_retains_recovery(self):
        with mock.patch.object(server.subprocess, "run") as taskkill, self.assertRaises(RuntimeError):
            self.manager.reconnect_existing(99, mock.Mock())
        taskkill.assert_not_called()
        self.assertFalse(self.manager.health()["host_connected"])
        self.assertTrue(self.manager.health()["recovery_required"])

    def test_stop_and_unknown_outcome_block_reconnect(self):
        for code in ("SharedHostRecoveryRequired", "WorkerExited", "NativeCommandRestoreFailed"):
            self.manager._recovery_required = {"code": code}
            with self.assertRaises(RuntimeError):
                self.manager.reconnect_existing(42, mock.Mock())
        self.manager._recovery_required = {"code": "HostDisconnected"}
        self.manager.shutdown({"request_id": "stop"})
        with self.assertRaises(RuntimeError):
            self.manager.reconnect_existing(42, mock.Mock())
        self.manager._start_worker.assert_not_called()
