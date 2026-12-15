"""Private provenance of a B10 fixture opened by an isolated resident worker.

Document discovery, matching geometry, public IDs and paths alone never grant a
write. The open operation itself is unaffected when provenance cannot be proved.
"""
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import stat
import sys

from ..boolean_subtract import require, SubtractError
from ..runtime_state import native_inventory
from .windows import _com_value as read
from .windows_entity_observation import _identical


MODEL = "0bab7da39e2ea3c3ae061dba6710b60acf02f42639d7dc5d025e0145d76b6090"
MODEL_SIZE = 76130
_INSTALL = {
    "SLDWORKS.exe": "911309f7494e806f22914bab40aa65531c01b45888ec482ac555fbd8b4f0a18b",
    "sldworks.tlb": "585e008c1322754e313dfb23d34b681b40fe4664a9c32d2c00f6250cb8741159",
    "swconst.tlb": "95e36f79890b9dcfb6048218af1f46e2244df60e689a7fba62091e37d47005d6",
}


@dataclass(frozen=True)
class Source:
    session: str
    process: tuple
    path: Path
    file_id: tuple


def _digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _file_id(info):
    require(stat.S_ISREG(info.st_mode) and info.st_size == MODEL_SIZE and info.st_nlink == 1
            and info.st_ino > 0 and info.st_mode & stat.S_IWUSR, "fixture file is not writable and unique")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _source_id(path):
    require(path.is_absolute() and path.suffix.lower() == ".sldprt" and path.resolve(strict=True) == path,
            "a direct saved part path is required")
    expected = _file_id(path.stat())
    with path.open("rb") as stream:
        require(_file_id(os.fstat(stream.fileno())) == expected and
                hashlib.sha256(stream.read(MODEL_SIZE + 1)).hexdigest() == MODEL,
                "unrecognized B10 source bytes")
    require(_file_id(path.stat()) == expected, "fixture changed while reading")
    return expected


def _native_process(pid):
    import ctypes as c
    from ctypes import wintypes as w
    kernel = c.WinDLL("kernel32", use_last_error=True)

    def api(name, result, *args):
        fn = getattr(kernel, name)
        fn.argtypes, fn.restype = args, result
        return fn

    open_process = api("OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
    close = api("CloseHandle", w.BOOL, w.HANDLE)
    machine = api("IsWow64Process2", w.BOOL, w.HANDLE, c.POINTER(w.WORD), c.POINTER(w.WORD))
    times = api("GetProcessTimes", w.BOOL, w.HANDLE, *([c.POINTER(w.FILETIME)] * 4))
    image = api("QueryFullProcessImageNameW", w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD))
    handle = open_process(0x1000, False, pid)
    require(handle, "native process identity unavailable")
    try:
        process, native = w.WORD(), w.WORD()
        require(machine(handle, c.byref(process), c.byref(native)) and
                (process.value, native.value) == (0, 0x8664), "native AMD64 Windows required")
        records = [w.FILETIME() for _ in range(4)]
        require(times(handle, *(c.byref(f) for f in records)), "process creation time unavailable")
        size = w.DWORD(32768)
        text = c.create_unicode_buffer(size.value)
        require(image(handle, 0, text, c.byref(size)), "process image unavailable")
        return pid, (records[0].dwHighDateTime << 32) | records[0].dwLowDateTime, Path(text.value).resolve(strict=True)
    finally:
        close(handle)


def _host(app, owner):
    require(sys.platform == "win32" and owner is app and app is not None,
            "worker did not acquire an isolated hidden host")
    from .windows_document_preferences_guard import require_native_windows
    require_native_windows()
    pid = read(app, "GetProcessID")
    require(type(pid) is int and pid > 0 and read(app, "Visible") is False
            and read(app, "RevisionNumber") == "33.5.0", "unsupported host or visibility")
    inventory = native_inventory()
    require(inventory["pid_namespace"] == "windows" and inventory["errors"] == []
            and inventory["processes"] == [dict(process_id=pid, visible=False)],
            "SOLIDWORKS process is not uniquely hidden")
    worker, cad = _native_process(os.getpid()), _native_process(pid)
    folder = Path(read(app, "GetExecutablePath")).resolve(strict=True)
    if folder.suffix.lower() == ".exe":
        folder = folder.parent
    require(cad[2] == folder / "SLDWORKS.exe", "unexpected active executable")
    for name, digest in _INSTALL.items():
        file = folder / name
        require(file.resolve(strict=True) == file and _digest(file) == digest, "installation hash mismatch")
    return worker, cad


def _local_path(path):
    if not path.is_absolute() or path.suffix.lower() != ".sldprt" or len(path.drive) != 2:
        return False
    import ctypes
    from ctypes import wintypes
    drive = ctypes.WinDLL("kernel32").GetDriveTypeW
    drive.argtypes, drive.restype = [wintypes.LPCWSTR], wintypes.UINT
    return drive(str(path.anchor)) == 3


def begin_open(app, registry, session, values):
    """Observe only this exact file on an explicit resolved, writable open."""
    try:
        if (sys.platform != "win32" or registry is None or registry.subtract_owner is not app
                or values.get("mode") != "resolved" or values.get("read_only", False) is not False
                or values.get("configuration")):
            return None
        path = Path(values["path"])
        if not _local_path(path):
            return None
        file_id = _source_id(path)
        require(read(app, "GetDocumentCount") == 0 and read(app, "ActiveDoc") is None,
                "fixture must be opened in an empty instance")
        return Source(session, _host(app, registry.subtract_owner), path, file_id)
    except Exception:
        return None


def verify(app, registry, entry, session, source, *, after=False):
    """Require the original worker, on-disk file and live document generation."""
    try:
        require(isinstance(source, Source) and source is entry.subtract_source and session == source.session,
                "no matching recorded B10 open")
        require(_host(app, registry.subtract_owner) == source.process, "host changed")
        doc = entry.document
        active = read(app, "ActiveDoc")
        require(read(app, "GetDocumentCount") == 1 and _identical(app, doc, active)
                and _identical(app, active, doc) and read(doc, "IsOpenedReadOnly") is False
                and read(doc, "IsOpenedViewOnly") is False and read(doc, "GetType") == 1
                and Path(read(doc, "GetPathName")) == source.path and _source_id(source.path) == source.file_id,
                "B10 fixture no longer current")
        stamp = read(doc, "GetUpdateStamp")
        require(read(doc, "GetSaveFlag") is after and type(stamp) is int and stamp == (151 if after else 144),
                "unexpected fixture stamp or dirty state")
    except Exception as error:
        raise SubtractError("SubtractNativeCalibrationRequired",
                            "expected the verified saved B10 fixture on its isolated native x64 host") from error


def finish_open(app, registry, entry, session, source, result):
    entry.subtract_source = None
    if source is None:
        return
    try:
        mode = result["open_mode"]
        require(mode["actual"] == "resolved" and mode["matches_request"] is True
                and mode["actual_read_only"] is False and mode["view_only"] is False
                and result["api_errors"] == result["api_warnings"] == 0, "unqualified fixture open")
        entry.subtract_source = source
        verify(app, registry, entry, session, source)
    except Exception:
        entry.subtract_source = None
