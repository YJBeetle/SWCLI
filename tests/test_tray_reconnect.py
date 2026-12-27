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
                                      IDYES=6, IDNO=7, MB_YESNOCANCEL=3, MB_YESNO=4, MB_ICONWARNING=48, MB_DEFBUTTON2=256))
        modules.start()
        self.addCleanup(modules.stop)

    def test_unique_pid_confirmation_defaults_to_no_and_pins_handle(self):
        connect = mock.Mock()
        with mock.patch.object(tray, "_candidates", return_value=(42,)):
            tray._confirm_target(connect)
        self.assertIn("PID 42", self.gui.MessageBox.call_args.args[1])
        self.assertTrue(self.gui.MessageBox.call_args.args[3] & 256)
        self.assertEqual(connect.call_args.args[0], 42)
        self.api.OpenProcess.return_value.Close.assert_called_once()

    def test_cancel_or_replacement_never_launches(self):
        connect, launch = mock.Mock(), mock.Mock()
        with mock.patch.object(tray, "_candidates", return_value=(42,)):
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
        with mock.patch.object(tray, "_candidates", return_value=()):
            tray._confirm_target(connect, launch=launch)
            with self.assertRaises(RuntimeError):
                tray._confirm_target(connect)
        launch.assert_called_once_with()
        connect.assert_not_called()

    def test_session_filter_and_ambiguous_target(self):
        with mock.patch("swcli.host_processes.solidworks_process_ids", return_value=[1, 2]), \
                mock.patch.object(tray, "_session", side_effect=[5, 5, 6, 5, 5, 5]):
            self.assertEqual(tray._candidates(), (1,))
            self.assertEqual(tray._candidates(), (1, 2))

    def test_choose_second_or_cancel(self):
        connect, launch = mock.Mock(), mock.Mock()
        with mock.patch.object(tray, "_candidates", return_value=(42, 77)):
            self.gui.MessageBox.side_effect = [2, 7, 6]
            self.assertIsNone(tray._confirm_target(connect, launch=launch))
            connect.assert_not_called()
            tray._confirm_target(connect, launch=launch)
        self.assertEqual(connect.call_args.args[0], 77)
        self.assertEqual(self.api.OpenProcess.return_value.Close.call_count, 3)
        launch.assert_not_called()

    def test_live_status(self):
        controller = tray.TrayController("127.0.0.1:18495", manager_factory=mock.Mock())
        controller._view = mock.Mock()
        controller._supervisor = mock.Mock()
        controller._allow_reconnect = True
        controller._supervisor.health.side_effect = [
            {"host_connected": True, "host": {"process_id": 42}}, {"recovery_error": {"code": "HostDisconnected"}},
            {"recovery_error": {"code": "SharedHostRecoveryRequired"}}]
        controller._closed.wait = mock.Mock(side_effect=[False, False, True])
        with mock.patch.object(controller._closed, "is_set", side_effect=[False] * 6 + [True]):
            controller._monitor()
        self.assertEqual(controller._view.post.call_args_list, [
            mock.call("health", ("已连接 · PID 42", False)), mock.call("health", ("已断开", True)),
            mock.call("health", ("连接异常", False))])

    def test_stale_daemon_does_not_report_start_success(self):
        with mock.patch.object(main.sys, "platform", "win32"), mock.patch.object(
                main, "call_daemon", return_value={"success": True, "result": {
                    "worker_alive": True, "host_connected": False}}):
            self.assertEqual(main.start_daemon()["error"]["code"], "HostNotReady")


    def test_select_non_default_instance(self):
        com, client, entry = mock.Mock(), mock.Mock(), mock.Mock()
        table = com.GetRunningObjectTable.return_value
        entry.GetDisplayName.return_value = "SolidWorks_PID_77"
        client.GetActiveObject.return_value.GetProcessID = 42
        client.Dispatch.return_value.GetProcessID = 77
        with mock.patch.dict(sys.modules, pythoncom=com):
            for batches in ([(entry,), ()], [(entry,), (entry,), ()], [()]):
                table.EnumRunning.return_value.Next.side_effect = batches
                if len(batches) == 2:
                    app, owned = server.acquire_resident_app(
                        client, visible=True, attach_existing=True, target_pid=77)
                    self.assertIs(app, client.Dispatch.return_value)
                    self.assertFalse(owned)
                else:
                    with self.assertRaises(server.ExistingHostNotFound):
                        server.acquire_resident_app(client, visible=True, attach_existing=True, target_pid=77)
            table.GetObject.assert_called_once_with(entry)
            client.Dispatch.return_value.GetProcessID = 42
            table.EnumRunning.return_value.Next.side_effect = [(entry,), ()]
            with self.assertRaises(server.ExistingHostNotFound):
                server.acquire_resident_app(client, visible=True, attach_existing=True, target_pid=77)
        client.DispatchEx.assert_not_called()

class ReconnectTests(unittest.TestCase):
    def setUp(self):
        with mock.patch.object(server.WorkerManager, "_start_worker"):
            self.manager = server.WorkerManager()
        self.manager._recovery_required = {"code": "HostDisconnected"}
        self.manager._start_worker = mock.Mock(side_effect=self.start)
        self.pid = 42

    def start(self, *, target_pid):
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
        self.manager._start_worker.assert_called_once_with(target_pid=42)

    def test_confirmed_host_never_restarts_on_the_default_instance(self):
        self.manager.reconnect_existing(42, mock.Mock())
        self.manager._process = None
        result = self.manager.call({"request_id": "test", "operation": "document.list", "timeout_ms": 30})
        self.assertEqual(result["error"]["code"], "HostChanged")
        self.manager._start_worker.assert_called_once_with(target_pid=42)

    def test_wrong_com_pid_retains_recovery(self):
        with mock.patch.object(server.subprocess, "run") as taskkill, self.assertRaises(RuntimeError):
            self.manager.reconnect_existing(99, mock.Mock())
        self.manager._start_worker.assert_called_once_with(target_pid=99)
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
