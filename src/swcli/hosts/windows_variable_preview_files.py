"""Short-lived disk identity and ownership checks for variable previews."""
import ctypes
from dataclasses import dataclass, replace
import hashlib
import os
import stat
from typing import Optional

from .windows_parametric_edits import require


@dataclass(frozen=True)
class FileVersion:
    identity: tuple
    changed: int
    written: int
    size: int
    attributes: Optional[int]
    links: int


@dataclass(frozen=True)
class Snapshot:
    version: FileVersion
    digest: str


def _file_info(stream, kind, info, *, write=False):
    import msvcrt
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    call = kernel.SetFileInformationByHandle if write else kernel.GetFileInformationByHandleEx
    call.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
    call.restype = wintypes.BOOL
    if not call(msvcrt.get_osfhandle(stream.fileno()), kind, ctypes.byref(info), ctypes.sizeof(info)):
        raise ctypes.WinError(ctypes.get_last_error())


class _FileIdInfo(ctypes.Structure):
    _fields_ = [("volume", ctypes.c_uint64), ("number", ctypes.c_ubyte * 16)]


class _FileBasicInfo(ctypes.Structure):
    _fields_ = [("created", ctypes.c_int64), ("accessed", ctypes.c_int64),
                ("written", ctypes.c_int64), ("changed", ctypes.c_int64), ("attributes", ctypes.c_uint32)]


def _windows_version(stream, size, links):
    # A 64-bit file index can collide on ReFS. Include creation and change
    # times as well because a file ID can be reused after deletion.
    key, basic = _FileIdInfo(), _FileBasicInfo()
    _file_info(stream, 18, key)  # FileIdInfo
    _file_info(stream, 0, basic)  # FileBasicInfo
    require(key.volume and any(key.number) and basic.created > 0 and basic.changed > 0
            and basic.attributes and not basic.attributes & 0x0400, "file identity unavailable")
    return FileVersion((key.volume, bytes(key.number), basic.created), basic.changed, basic.written,
                       size, basic.attributes, links)


def version(stream):
    info = os.fstat(stream.fileno())
    require(stat.S_ISREG(info.st_mode), "expected a regular part file")
    if os.name == "nt":
        return _windows_version(stream, info.st_size, info.st_nlink)
    require(info.st_ino > 0 and info.st_ctime_ns > 0, "file identity unavailable")
    return FileVersion((info.st_dev, info.st_ino), info.st_ctime_ns, info.st_mtime_ns,
                       info.st_size, None, info.st_nlink)


def differences(prior, current):
    """Report which fields differed without revealing host or file identifiers."""
    fields = []
    for i, name in enumerate(("VolumeSerialNumber", "FileId", "CreationTime")):
        if prior.identity[i:i+1] != current.identity[i:i+1]:
            fields.append(name)
    for name, key in (("ChangeTime", "changed"), ("LastWriteTime", "written"), ("Size", "size"),
                      ("FileAttributes", "attributes"), ("Links", "links")):
        old, new = getattr(prior, key), getattr(current, key)
        if old != new:
            fields.append(f"{name}={old}->{new}")
    return ", ".join(fields) or "unchanged"


def _capture(path, stream, output=None, expected=None, *, stage="file", copy_transition=False):
    before = version(stream)
    if copy_transition:
        # Only a verified, single-link temporary part crosses this boundary.
        # Accept forward ChangeTime alone between two stable, full reads.
        prior = expected.version
        require(before.links == prior.links == 1, "preview file has other links")
        if (prior.attributes is not None and before.changed > prior.changed
                and before == replace(prior, changed=before.changed)):
            expected = replace(expected, version=before)
    if expected is not None and before != expected.version:
        message = "file identity or version changed"
        # Keep the existing refusal for a different object at the original
        # path on reopen. Report unexpected version drift independently.
        if stage != "apply reopen" or before.identity == expected.version.identity:
            message += f" ({stage}: {differences(expected.version, before)})"
        raise ValueError(message)
    sha = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        sha.update(block)
        if output is not None:
            output.write(block)
    after = version(stream)
    if stream.tell() != before.size or after != before:
        raise ValueError(f"file changed while reading ({stage}: {differences(before, after)}, read={stream.tell()})")
    if os.name != "nt":
        require(os.path.samestat(path.lstat(), os.fstat(stream.fileno())), "file identity changed")
    snapshot = Snapshot(before, sha.hexdigest())
    require(expected is None or snapshot == expected, f"file contents changed ({stage})")
    return snapshot


def capture(path, *, output=None, expected=None, stage="file"):
    with path.open("rb") as stream:
        return _capture(path, stream, output, expected, stage=stage)


def capture_after_copy_transition(path, *, expected, stage):
    require(expected is not None and not path.is_symlink(), "preview file ownership unavailable")
    with path.open("rb") as stream:
        return _capture(path, stream, expected=expected, stage=stage, copy_transition=True)


def _open_for_discard(path):
    import msvcrt
    import win32con
    import win32file

    # Open the entry itself with DELETE access and no sharing. Never close
    # the checked handle and then resolve the name again to delete it.
    handle = win32file.CreateFile(str(path), win32con.GENERIC_READ | 0x10000, 0, None,
                                  win32con.OPEN_EXISTING, 0x00200000, None)
    try:
        fd = msvcrt.open_osfhandle(int(handle), os.O_RDONLY | os.O_BINARY)
    except BaseException:
        handle.Close()
        raise
    handle.Detach()
    try:
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise


def discard_copy(path, expected, *, stage="copy cleanup"):
    require(expected is not None and not path.is_symlink(), "preview file ownership unavailable")
    if os.name == "nt":
        with _open_for_discard(path) as stream:
            require(os.fstat(stream.fileno()).st_nlink == 1, "preview file has other links")
            _capture(path, stream, expected=expected, stage=stage)
            _file_info(stream, 4, ctypes.c_ubyte(1), write=True)  # FileDispositionInfo
    else:
        with path.open("rb") as stream:
            require(os.fstat(stream.fileno()).st_nlink == 1, "preview file has other links")
            _capture(path, stream, expected=expected, stage=stage)
            path.unlink()
