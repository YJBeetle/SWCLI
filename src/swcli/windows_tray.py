"""Optional Windows notification icon. Only the supervisor manages host connections.

The UI owns no COM object or SW process. Destroying its window only removes the
icon. Windows imports stay inside the backend so Wine/off and POSIX clients do
not acquire GUI dependencies.
"""

import ctypes
from contextlib import contextmanager
import json
from importlib.resources import as_file, files
import os
import queue
import sys
import threading
import uuid
from typing import Any, Optional

MODES = ("auto", "on", "off")


def validate_mode(mode):
    if mode not in MODES:
        raise ValueError("tray must be auto, on or off")
    return mode


def is_wine():
    if sys.platform != "win32":
        return False
    try:
        return getattr(ctypes.WinDLL("ntdll"), "wine_get_version", None) is not None
    except (AttributeError, OSError):
        return False


def tray_enabled(mode, host_platform="windows"):
    validate_mode(mode)
    if mode == "off":
        return False
    if mode == "on":
        if sys.platform != "win32":
            raise RuntimeError("the tray requires a Windows execution runtime")
        return True
    return sys.platform == "win32" and not host_platform.endswith("-wine") and not is_wine()


def diagnostic(error):
    print(json.dumps({"event": "tray.unavailable", "code": type(error).__name__,
                      "message": str(error)}, ensure_ascii=True), file=sys.stderr, flush=True)


def status_text(response, endpoint):
    if not response.get("success"):
        error = response.get("error") or {}
        return "状态查询失败\n" + str(error.get("message", error.get("code", "unknown")))
    state = response.get("result") or {}
    def yes_no(value):
        return {True: "是", False: "否", None: "未知"}.get(value, "未知")
    names = {"ready": "就绪", "starting": "启动中", "degraded": "连接异常",
             "stopped": "已停止", "unknown": "未知"}
    owned = state.get("daemon_sw_owned")
    owner = "daemon 专属" if owned is True else "附加的用户宿主" if owned is False else "未知"
    return "\n".join(("Endpoint: " + endpoint, "Daemon PID: " + str(os.getpid()),
                       "Daemon: " + names.get(state.get("daemon_state") or "", "未知"),
                       "SOLIDWORKS 已连接: " + yes_no(state.get("host_connected")),
                       "SOLIDWORKS PID: " + str(state.get("daemon_sw_pid") or "未知"),
                       "宿主归属: " + owner,
                       "SW 窗口可见: " + yes_no(state.get("daemon_sw_visible")),
                       "用户 SW 正在运行: " + yes_no(state.get("user_sw_running"))))


class TrayController:
    def __init__(self, endpoint, *, view_factory=None, manager_factory=None):
        from .daemon_manager import DaemonManager
        self.endpoint = endpoint
        self._manager = (manager_factory or DaemonManager)(endpoint=endpoint)
        self._view_factory = view_factory or Win32TrayView
        self._view = None
        self._created = threading.Event()
        self._closed = threading.Event()
        self._ready = threading.Event()
        self._busy = threading.Lock()
        self._startup_error = None
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._run, name="swcli-tray", daemon=True)
        self._thread.start()
        if not self._created.wait(5):
            self.close()
            raise RuntimeError("notification icon did not initialize within five seconds")
        if self._startup_error is not None:
            raise self._startup_error
        return self

    def _run(self):
        try:
            self._view = self._view_factory(self)
            self._view.run(self._created, self._closed)
        except Exception as exc:
            self._startup_error = exc
            if self._created.is_set():
                diagnostic(exc)
        finally:
            self._closed.set()
            self._created.set()

    def ready(self, supervisor=None, *, allow_reconnect=False):
        self._supervisor = supervisor
        self._allow_reconnect = allow_reconnect and supervisor is not None
        self._ready.set()
        if self._view is not None:
            if supervisor is None:
                self._view.post("ready", None)
            else:
                threading.Thread(target=self._monitor, name="swcli-tray-health", daemon=True).start()

    def _monitor(self):
        previous = None
        while not self._closed.is_set():
            try:
                health = self._supervisor.health()
                disconnected = (health.get("recovery_error") or {}).get("code") == "HostDisconnected"
                if health.get("host_connected"):
                    pid = (health.get("host") or {}).get("process_id")
                    label = f"已连接 · PID {pid}" if pid else "已连接"
                elif disconnected:
                    label = "已断开"
                else:
                    label = "连接异常"
                state = (label, self._allow_reconnect and disconnected and not health.get("worker_alive"))
            except Exception:
                state = ("状态未知", False)
            if previous != state and not self._closed.is_set() and self._view is not None:
                self._view.post("health", state)
                previous = state
            self._closed.wait(2)

    def _reconnect(self, pid, verify):
        if self._closed.is_set():
            return None
        self._supervisor.reconnect_existing(pid, verify)
        return {"success": True, "pid": pid}

    def close(self):
        # This never calls manager.stop(), closes documents or terminates SW.
        self._closed.set()
        if self._view is not None:
            self._view.close()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=2)

    def request(self, action):
        if action not in ("status", "stop", "reconnect"):
            raise ValueError("unknown tray action")
        if action == "reconnect" and not getattr(self, "_allow_reconnect", False):
            return False
        if not self._ready.is_set() or self._closed.is_set() or not self._busy.acquire(False):
            return False
        def perform():
            try:
                if action == "reconnect":
                    result = _confirm_target(self._reconnect)
                    if result is None:
                        return
                else:
                    result = self._manager.status() if action == "status" else self._manager.stop()
            except Exception as exc:
                result = {"success": False, "error": {"code": type(exc).__name__, "message": str(exc)},
                          "outcome_unknown": action == "stop"}
            finally:
                self._busy.release()
            if not self._closed.is_set() and self._view is not None:
                self._view.post(action, result)
        try:
            threading.Thread(target=perform, name="swcli-tray-request", daemon=True).start()
        except BaseException:
            self._busy.release()
            raise
        return True


def start_tray(mode, *, endpoint, host_platform="windows"):
    if not tray_enabled(mode, host_platform):
        return None
    try:
        return TrayController(endpoint).start()
    except Exception as exc:
        if mode == "on":
            raise RuntimeError("requested Windows tray is unavailable: " + str(exc)) from exc
        diagnostic(exc)
        return None


def _shell_timer(hwnd: int, timer_id: int, delay_ms: int) -> None:
    """Schedule WM_TIMER on the existing tray window. Zero cancels the timer."""
    from ctypes import wintypes
    user = ctypes.WinDLL("user32", use_last_error=True)
    if delay_ms:
        start = user.SetTimer
        start.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
        start.restype = ctypes.c_size_t
        ok = start(hwnd, timer_id, delay_ms, None)
    else:
        cancel = user.KillTimer
        cancel.argtypes = [wintypes.HWND, ctypes.c_size_t]
        cancel.restype = wintypes.BOOL
        ok = cancel(hwnd, timer_id)
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())


class Win32TrayView:
    """One window/message pump on its own thread; native calls stay on that thread."""
    CALLBACK = 0x8001
    UPDATE = 0x8002
    RETRY_MS = (250, 500, 1000, 2000, 4000)
    STATUS, STOP, HIDE, RECONNECT = 1001, 1002, 1003, 1004

    def __init__(self, controller):
        self.controller = controller
        self.hwnd = None
        self._messages: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._timer_id: Optional[int] = None
        self._next_id = 1
        self._retry = 0
        self._icon_added = False
        self._can_reconnect = False
        self._tip = "SWCLI · 启动中"

    def post(self, action, value):
        self._messages.put((action, value))
        if self.hwnd is not None:
            try:
                self.gui.PostMessage(self.hwnd, self.UPDATE, 0, 0)
            except Exception:
                if not self.controller._closed.is_set():
                    raise

    def close(self):
        if self.hwnd is not None:
            try:
                self.gui.PostMessage(self.hwnd, 0x10, 0, 0)  # WM_CLOSE
            except Exception:
                if not self.controller._closed.is_set():
                    raise

    def _icon(self, operation):
        flags = self.gui.NIF_ICON | self.gui.NIF_MESSAGE | self.gui.NIF_TIP | 0x80  # NIF_SHOWTIP
        value = self.gui.Shell_NotifyIcon(operation, (self.hwnd, 1, flags, self.CALLBACK, self.icon, self._tip))
        if value is False:
            raise OSError("Windows notification area rejected the icon")
        if operation == self.gui.NIM_ADD:
            self._icon_added = True
            self._set_version()

    def _set_version(self):
        # NOTIFYICONDATA's timeout/version union is tuple item 7.
        if self.gui.Shell_NotifyIcon(4, (self.hwnd, 1, 0, 0, 0, "", "", 4)) is False:
            raise OSError("Windows notification area rejected icon version 4")

    def _cancel_retry(self):
        timer_id, self._timer_id = self._timer_id, None
        if timer_id is not None and self.hwnd is not None:
            try:
                _shell_timer(self.hwnd, timer_id, 0)
            except Exception as exc:
                diagnostic(exc)

    def _restore(self, *_):
        if (self.hwnd is None or not self._icon_added or self.controller._closed.is_set()
                or self._timer_id is not None):
            return 0
        try:
            try:
                self._icon(self.gui.NIM_ADD)
            except Exception:
                # A duplicate broadcast or a failed SETVERSION can leave the
                # same (HWND, icon ID) registered. Never create another ID.
                self._icon(self.gui.NIM_MODIFY)
                self._set_version()
        except Exception as exc:
            if self._retry < len(self.RETRY_MS):
                try:
                    _shell_timer(self.hwnd, self._next_id, self.RETRY_MS[self._retry])
                    self._timer_id = self._next_id
                    self._next_id += 1
                    self._retry += 1
                    return 0
                except Exception as timer_error:
                    diagnostic(timer_error)
            diagnostic(exc)
        self._retry = 0
        return 0

    def _timer(self, hwnd, message, timer_id, unused):
        # A previously posted WM_TIMER can survive KillTimer.
        if self._timer_id is not None and self.hwnd == hwnd and self._timer_id == timer_id:
            self._cancel_retry()
            self._restore()
        return 0

    def _refresh_icon(self):
        # While Explorer is unavailable keep the latest tip and menu state.
        if self._timer_id is None and self.hwnd is not None and not self.controller._closed.is_set():
            try:
                self._icon(self.gui.NIM_MODIFY)
            except Exception:
                self._restore()

    def _menu(self):
        g, c = self.gui, self.con
        menu = g.CreatePopupMenu()
        try:
            g.AppendMenu(menu, c.MF_STRING | c.MF_GRAYED, 0, self._tip)
            g.AppendMenu(menu, c.MF_SEPARATOR, 0, "")
            disabled = c.MF_GRAYED if not self.controller._ready.is_set() or self.controller._busy.locked() else 0
            g.AppendMenu(menu, c.MF_STRING | disabled, self.STATUS, "查看状态")
            if self._can_reconnect:
                g.AppendMenu(menu, c.MF_STRING | disabled, self.RECONNECT, "重新连接 SOLIDWORKS…")
            g.AppendMenu(menu, c.MF_STRING | disabled, self.STOP, "停止 daemon…")
            g.AppendMenu(menu, c.MF_SEPARATOR, 0, "")
            g.AppendMenu(menu, c.MF_STRING, self.HIDE, "隐藏图标（保持运行）")
            x, y = g.GetCursorPos()
            g.SetForegroundWindow(self.hwnd)
            selected = g.TrackPopupMenu(menu, c.TPM_LEFTALIGN | c.TPM_RIGHTBUTTON | c.TPM_RETURNCMD,
                                       x, y, 0, self.hwnd, None)
            if selected == self.STATUS:
                self.controller.request("status")
            elif selected == self.RECONNECT:
                self.controller.request("reconnect")
            elif selected == self.STOP:
                answer = g.MessageBox(self.hwnd,
                    "停止将影响连接到此 daemon 的所有客户端。\n专属 SW 中有打开的文档时会拒绝停止；附加的用户 SW 会保留。\n\n现在停止 daemon？",
                    "SWCLI", c.MB_YESNO | c.MB_ICONWARNING | c.MB_DEFBUTTON2)
                if answer == c.IDYES:
                    self.controller.request("stop")
            elif selected == self.HIDE:
                g.DestroyWindow(self.hwnd)
        finally:
            g.DestroyMenu(menu)
            if self.hwnd is not None:
                g.PostMessage(self.hwnd, c.WM_NULL, 0, 0)

    def _update(self, *_):
        while True:
            try:
                action, value = self._messages.get_nowait()
            except queue.Empty:
                return 0
            if action == "ready":
                self._tip = "SWCLI · 正在运行 · " + self.controller.endpoint
                self._refresh_icon()
            elif action == "health":
                label, self._can_reconnect = value
                self._tip = f"SWCLI · 服务运行中 · SOLIDWORKS {label} · {self.controller.endpoint}"
                self._refresh_icon()
            elif action == "reconnect":
                message = (f"已连接 SOLIDWORKS（PID {value['pid']}）" if value.get("success")
                           else str(value["error"]["message"]))
                self.gui.MessageBox(self.hwnd, message, "SWCLI 重连", self.con.MB_OK)
            elif action == "status":
                self.gui.MessageBox(self.hwnd, status_text(value, self.controller.endpoint), "SWCLI 状态", self.con.MB_OK)
            elif action == "stop" and not value.get("success"):
                error = value.get("error") or {}
                message = str(error.get("code", "ShutdownFailed")) + ": " + str(error.get("message", "停止未完成"))
                if value.get("outcome_unknown"):
                    message += "\n结果未知；请先查询状态，不要重复停止。"
                self.gui.MessageBox(self.hwnd, message, "SWCLI 停止结果", self.con.MB_OK | self.con.MB_ICONWARNING)

    def _notify(self, hwnd, message, wparam, lparam):
        event = lparam & 0xffff
        if event in (self.con.WM_RBUTTONUP, self.con.WM_CONTEXTMENU):
            self._menu()
        return 0

    def _destroy(self, *_):
        self.controller._closed.set()
        self._cancel_retry()
        if self._icon_added:
            try:
                self.gui.Shell_NotifyIcon(self.gui.NIM_DELETE, (self.hwnd, 1))
            except Exception as exc:
                diagnostic(exc)
            finally:
                self._icon_added = False
        self.hwnd = None
        self.gui.PostQuitMessage(0)
        return 0

    def run(self, created, closed):
        import win32api
        import win32con
        import win32gui
        self.gui, self.con = win32gui, win32con
        instance = win32api.GetModuleHandle(None)
        name = "SWCLI-Tray-" + uuid.uuid4().hex
        taskbar_created = win32gui.RegisterWindowMessage("TaskbarCreated")
        window_class = win32gui.WNDCLASS()
        window_class.hInstance = instance
        window_class.lpszClassName = name
        window_class.lpfnWndProc = {
            win32con.WM_DESTROY: self._destroy,
            win32con.WM_CLOSE: lambda hwnd, *_: win32gui.DestroyWindow(hwnd) or 0,
            self.CALLBACK: self._notify,
            self.UPDATE: self._update,
            taskbar_created: self._restore,
            win32con.WM_TIMER: self._timer,
        }
        win32gui.RegisterClass(window_class)
        try:
            self.hwnd = win32gui.CreateWindow(name, "SWCLI", 0, 0, 0, 0, 0, 0, 0, instance, None)
            icon_resource = files("swcli").joinpath("assets").joinpath("swcli.ico")
            with as_file(icon_resource) as icon_path:
                self.icon = win32gui.LoadImage(None, str(icon_path), win32con.IMAGE_ICON,
                    win32api.GetSystemMetrics(win32con.SM_CXSMICON),
                    win32api.GetSystemMetrics(win32con.SM_CYSMICON), win32con.LR_LOADFROMFILE)
            if closed.is_set():
                return
            self._icon(win32gui.NIM_ADD)
            created.set()
            win32gui.PumpMessages()
        finally:
            if self.hwnd is not None:
                win32gui.DestroyWindow(self.hwnd)
            if getattr(self, "icon", None) is not None:
                win32gui.DestroyIcon(self.icon)
                self.icon = None
            win32gui.UnregisterClass(name, instance)


def _session(pid):
    session = ctypes.c_ulong()
    if not ctypes.windll.kernel32.ProcessIdToSessionId(pid, ctypes.byref(session)):
        raise ctypes.WinError()
    return session.value


def _candidates():
    from .host_processes import solidworks_process_ids
    current = _session(os.getpid())
    matches = [pid for pid in solidworks_process_ids() if _session(pid) == current]
    return tuple(sorted(set(matches)))


def _confirm_target(connect, *, launch=None):
    """Pin each offered process through consent and COM startup."""
    import win32con as c
    import win32gui

    candidates = _candidates()
    if not candidates:
        if launch is not None:
            return launch()
        raise RuntimeError("请先在当前桌面会话打开 SOLIDWORKS。")
    for index, pid in enumerate(candidates, 1):
        with _pinned_target(pid, candidates) as verify:
            last = index == len(candidates)
            message = (f"连接当前桌面会话的 SOLIDWORKS（PID {pid}）？\n"
                       "所有连接此服务的客户端都能操作该实例，包括修改或关闭文档。停止服务会保留此实例。")
            if not last:
                message += "\n选择“否”查看下一个实例，选择“取消”退出。"
            answer = win32gui.MessageBox(
                0, message, f"SWCLI ({index}/{len(candidates)})",
                (c.MB_YESNO if last else c.MB_YESNOCANCEL) | c.MB_ICONWARNING | c.MB_DEFBUTTON2)
            if answer == c.IDYES:
                verify()
                return connect(pid, verify)
            if last or answer != c.IDNO:
                return None


@contextmanager
def _pinned_target(pid, candidates):
    import win32api
    import win32con as c
    import win32event

    handle = win32api.OpenProcess(c.SYNCHRONIZE, False, pid)
    try:
        def verify():
            if _candidates() != candidates or win32event.WaitForSingleObject(handle, 0) != win32event.WAIT_TIMEOUT:
                raise RuntimeError("SOLIDWORKS 实例已变化，请重新确认。")
        verify()
        yield verify
    finally:
        handle.Close()


def desktop_main():
    """Interactive Windows launcher. CLI and MCP never enter this path."""
    if sys.platform != "win32" or is_wine():
        raise SystemExit("swcli-tray requires native Windows")
    import argparse
    import win32gui
    from .daemon.main import configure_parser, run
    parser = argparse.ArgumentParser()
    configure_parser(parser)
    args = parser.parse_args(["serve", "--tray", "on", "--visible", "--host-platform", "windows"])
    try:
        result = run(args, desktop=True)
    except Exception as exc:
        win32gui.MessageBox(0, str(exc), "SWCLI 启动失败", 0x10)
        return 1
    if result:
        win32gui.MessageBox(0, "启动失败，请检查端口占用和 SOLIDWORKS 状态。已有服务请从原托盘查看。", "SWCLI", 0x10)
    return result
