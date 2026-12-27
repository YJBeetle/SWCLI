"""A missing notification icon must not reconnect, stop or probe SOLIDWORKS."""

import sys
import threading
import unittest
from unittest.mock import Mock, call, patch

from swcli import windows_tray as tray


class ShellRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.controller = Mock(endpoint="127.0.0.1:18495", _closed=threading.Event())
        self.view = view = tray.Win32TrayView(self.controller)
        view.hwnd = 512
        view.icon = 88
        view.gui = Mock(NIF_MESSAGE=1, NIF_TIP=4, NIF_ICON=2, NIM_ADD=0, NIM_MODIFY=1, NIM_DELETE=2)
        self.shell = view.gui.Shell_NotifyIcon
        view._icon_added = True
        timer = patch.object(tray, "_shell_timer")
        self.timer = timer.start()
        self.addCleanup(timer.stop)
        diagnostic = patch.object(tray, "diagnostic")
        self.diagnostic = diagnostic.start()
        self.addCleanup(diagnostic.stop)

    def tearDown(self):
        self.controller.request.assert_not_called()
        self.controller._manager.assert_not_called()
        self.assertFalse(self.controller._manager.method_calls)
        self.assertFalse(self.controller._supervisor.method_calls)

    def test_registered_callback_recovers_without_new_health_message(self):
        view = self.view
        view.hwnd = None
        view._icon_added = False
        gui = view.gui
        gui.RegisterWindowMessage.return_value = 0xc001
        gui.CreateWindow.return_value = 512
        gui.LoadImage.return_value = 88
        self.shell.side_effect = [None, None, OSError("Explorer starting"), False, None, None, None]
        con = Mock(WM_TIMER=275, WM_CLOSE=16, WM_DESTROY=2)

        def pump():
            callbacks = gui.WNDCLASS.return_value.lpfnWndProc
            self.assertEqual(callbacks[0xc001](512, 0xc001, 0, 0), 0)
            self.timer.assert_called_once_with(512, 1, 250)
            self.assertEqual(callbacks[275](512, 275, 1, 0), 0)
            self.assertEqual(self.timer.call_args, call(512, 1, 0))
            callbacks[2](512, 2, 0, 0)

        gui.PumpMessages.side_effect = pump
        with patch.dict(sys.modules, win32api=Mock(), win32gui=gui, win32con=con):
            view.run(threading.Event(), self.controller._closed)
        self.assertEqual([a.args[0] for a in self.shell.call_args_list], [0, 4, 0, 1, 0, 4, 2])
        self.assertTrue(all(a.args[1][:2] == (512, 1) for a in self.shell.call_args_list))
        self.diagnostic.assert_not_called()

    def test_pending_update_preserves_latest_pid_and_reconnect_permission(self):
        self.shell.side_effect = [False, False, None, None]
        self.view._restore()
        for health in (("已断开", True), ("已连接 · PID 77", False)):
            self.view.post("health", health)
            self.view._update()
            self.assertIs(self.view._can_reconnect, health[1])
        self.view._restore()  # Duplicate broadcast must not queue another timer.
        self.timer.assert_called_once_with(512, 1, 250)
        self.view._timer(512, 275, 1, 0)
        self.assertIn("PID 77", self.shell.call_args_list[-2].args[1][5])
        self.assertIsNone(self.view._timer_id)

    def test_repeated_broadcast_repairs_existing_icon_without_new_id(self):
        self.shell.side_effect = [False, None, None]
        self.view._restore()
        self.assertEqual([c.args[0] for c in self.shell.call_args_list], [0, 1, 4])
        self.assertTrue(all(c.args[1][:2] == (512, 1) for c in self.shell.call_args_list))
        self.timer.assert_not_called()

    def test_modify_failure_recovers_latest_status_without_broadcast(self):
        self.shell.side_effect = [OSError("missing"), None, None]
        self.view.post("health", ("已断开", True))
        self.view._update()
        self.assertTrue(self.view._can_reconnect)
        self.assertEqual([c.args[0] for c in self.shell.call_args_list], [1, 0, 4])
        self.assertIn("已断开", self.shell.call_args_list[1].args[1][5])

    def test_stale_timer_close_and_hide_never_resurrect_icon(self):
        self.shell.side_effect = [False] * 4 + [None]
        self.view._restore()
        self.view._timer(512, 275, 1, 0)
        self.view._timer(512, 275, 1, 0)
        self.view._timer(513, 275, 2, 0)
        self.assertEqual(self.view._timer_id, 2)
        self.view._destroy()
        self.view._timer(512, 275, 2, 0)
        self.view._restore()
        self.assertEqual(self.timer.call_args, call(512, 2, 0))
        self.assertEqual(self.shell.call_args, call(2, (512, 1)))
        self.assertEqual(self.shell.call_count, 5)

    def test_close_requested_before_timer(self):
        self.shell.return_value = False
        self.view._restore()
        self.controller._closed.set()
        self.view._timer(512, 275, 1, 0)
        self.assertIsNone(self.view._timer_id)
        self.assertEqual(self.shell.call_count, 2)

    def test_recovery_is_bounded_and_later_broadcast_can_recover(self):
        self.shell.return_value = False
        self.view._restore()
        for timer_id, delay in enumerate(self.view.RETRY_MS, 1):
            self.assertEqual(self.timer.call_args, call(512, timer_id, delay))
            self.view._timer(512, 275, timer_id, 0)
        self.assertEqual(self.timer.call_count, 10)
        self.assertIsNone(self.view._timer_id)
        self.diagnostic.assert_called_once()
        self.shell.return_value = None
        self.view._restore()
        self.assertEqual(self.shell.call_args.args[0], 4)

    def test_timer_setup_failure_does_not_escape_window_callback(self):
        self.timer.side_effect = OSError("no timer")
        self.shell.return_value = False
        self.assertEqual(self.view._restore(), 0)
        self.assertIsNone(self.view._timer_id)
        self.assertEqual(self.diagnostic.call_count, 2)

    def test_first_registration_still_fails_without_retry(self):
        self.shell.return_value = False
        with self.assertRaises(OSError):
            self.view._icon(0)
        self.timer.assert_not_called()


@unittest.skipUnless(sys.platform == "win32", "requires an interactive Windows Shell")
class NativeShellRecoveryTests(unittest.TestCase):
    def test_remove_own_icon_then_restore_on_real_window_timer(self):
        import win32gui
        if tray.is_wine() or not win32gui.FindWindow("Shell_TrayWnd", None):
            self.skipTest("No native interactive Windows taskbar")
        restored = threading.Event()
        timer_threads = []

        class View(tray.Win32TrayView):
            injected = False
            reject = False

            def _restore(self, *args):
                if not self.injected:
                    self.injected = True
                    self.reject = True
                    win32gui.Shell_NotifyIcon(win32gui.NIM_DELETE, (self.hwnd, 1))
                return super()._restore(*args)

            def _icon(self, op):
                if self.reject:
                    raise OSError("simulated unavailable Shell")
                return super()._icon(op)

            def _timer(self, *args):
                self.reject = False
                timer_threads.append(threading.get_ident())
                result = super()._timer(*args)
                if self._timer_id is None and self.hwnd is not None:
                    restored.set()
                return result

        manager = Mock()
        controller = tray.TrayController("127.0.0.1:19495", view_factory=View, manager_factory=lambda **kw: manager)
        try:
            controller.start()
            assert controller._view is not None and controller._thread is not None
            hwnd = controller._view.hwnd
            win32gui.PostMessage(hwnd, win32gui.RegisterWindowMessage("TaskbarCreated"), 0, 0)
            self.assertTrue(restored.wait(6))
            self.assertEqual(set(timer_threads), {controller._thread.ident})
            win32gui.Shell_NotifyIcon(win32gui.NIM_MODIFY, (hwnd, 1, win32gui.NIF_TIP, 0, 0, "SWCLI recovery test"))
        finally:
            controller.close()
        self.assertFalse(manager.method_calls)
