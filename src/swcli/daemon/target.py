"""Bind an explicitly requested native Windows instance through startup."""

from contextlib import contextmanager
import os
import sys
from typing import NamedTuple

from .. import windows_tray


class SharedTarget(NamedTuple):
    pid: int
    created: int

    def arguments(self):
        # Keep the original FILETIME across process and task-scheduler boundaries.
        return ["--attach-pid", str(self.pid), "--attach-filetime", str(self.created)]


def check_options(pid, *, attach_existing, host, platform, delegated=False):
    if type(pid) is not int or not 0 < pid <= 0xFFFFFFFF or attach_existing is not True:
        raise ValueError("--attach-pid requires a positive Windows PID and --attach-existing")
    if (host != "127.0.0.1" or delegated or platform != "windows"
            or sys.platform != "win32" or windows_tray.is_wine()):
        raise ValueError("--attach-pid requires local native Windows on 127.0.0.1 without a host launcher")


def _creation_time(pid):
    import win32api
    from .server import _process_created

    handle = win32api.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    try:
        return _process_created(handle)
    finally:
        handle.Close()


@contextmanager
def pin(pid, expected_created=None):
    """Hold a synchronization handle and check the caller's desktop inventory."""
    session = windows_tray._session(os.getpid())
    if not session:
        raise RuntimeError("Select SOLIDWORKS from its interactive Windows session")
    candidates = windows_tray._candidates()
    if pid not in candidates:
        raise RuntimeError(f"SOLIDWORKS PID {pid} not found in Windows session {session}")
    with windows_tray._pinned_target(pid, candidates) as verify:
        created = _creation_time(pid)
        if type(created) is not int or created <= 0 or (expected_created is not None and expected_created != created):
            raise RuntimeError(f"SOLIDWORKS PID {pid} creation time changed or is unavailable")
        verify()
        yield SharedTarget(pid, created), verify
