"""Bounded, passive shutdown diagnostics for an exclusive SOLIDWORKS 2025 trial."""
import hashlib
import os
from pathlib import Path
import re
import stat

_LIMIT = 2 * 1024 * 1024
_MARKERS = (
    b"System.StubHelpers.StubHelpers.GetCOMIPFromRCW(",
    b"MS.Win32.Penimc.IPimcContext2.ShutdownComm(",
    b"System.Windows.Input.PenThreadWorker.RemovePenContext(",
    b"System.Windows.Input.PenThreadWorker.ThreadProc(",
)


def _pen_stack(block):
    for marker in _MARKERS:
        _, found, block = block.partition(marker)
        if not found:
            return False
    return True


def summarize(data, start, stop):
    """Only emit fixed labels. The log is shared, has second precision and no reliable PID."""
    # The installed builds use ASCII field names even for localized exception text.
    lines = data.replace(b"\r", b"").split(b"\n")
    blocks = [i for i, line in enumerate(lines) if line.startswith(b"<BEGIN_SHUTDOWN>")]
    if not blocks:
        return {"status": "no_shutdown_record"}
    tail = b"\n".join(lines[blocks[-1]:])
    times = re.findall(rb"(?m)^<FT>(.*)$", tail)
    if not times or not all(re.fullmatch(rb"[0-9]{9,11}[ \t]*", t)
                            and int(start) <= int(t) <= int(stop) for t in times):
        return {"status": "outside_exit_window"}
    sections = re.split(rb"(?m)^<EXCEPTION>", tail)[1:]
    stack = any(_pen_stack(re.split(rb"(?m)^<", item, maxsplit=1)[0]) for item in sections)
    return {"status": "time_correlated", "exceptions": len(sections),
            "pen_shutdown_rcw": stack, "sha256": hashlib.sha256(data).hexdigest()}


def observe(start, stop):
    """Best effort only. Never change the trial outcome or expose log lines or paths."""
    try:
        root = Path(os.environ["APPDATA"])
        path = root / "SOLIDWORKS" / "SOLIDWORKS 2025" / "SolidWorksPerformance.log"
        if not root.is_absolute() or path.resolve(strict=True) != path or start > stop:
            return {"status": "unavailable"}
        before = path.stat()
        if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= _LIMIT:
            return {"status": "unsupported_file"}
        if not int(start) <= int(before.st_mtime) <= int(stop):
            return {"status": "stale_file"}
        with path.open("rb") as handle:
            data = handle.read(_LIMIT + 1)
            after = os.fstat(handle.fileno())
        current = path.stat()
        if len(data) != before.st_size or any(
                not os.path.samestat(before, snapshot) or before.st_mtime_ns != snapshot.st_mtime_ns
                or before.st_size != snapshot.st_size for snapshot in (after, current)):
            return {"status": "unstable_file"}
        return summarize(data, start, stop)
    except (KeyError, OSError, RuntimeError, ValueError, OverflowError):
        return {"status": "unavailable"}
