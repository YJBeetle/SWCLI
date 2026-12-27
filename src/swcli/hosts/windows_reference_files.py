"""Opt-in bounded hints for local references. Never invoke a resolver or Git."""

import os
from pathlib import Path
import re
import stat

_LIMIT = 1024
_LFS = re.compile(
    rb"version https://git-lfs\.github\.com/spec/v1\r?\n"
    rb"(?:ext-[0-9]+-[^\r\n]+\r?\n)*"
    rb"oid sha256:[0-9a-f]{64}\r?\nsize (?:0|[1-9][0-9]*)\r?\n?"
)


def _classify(data, size):
    if not size:
        return "empty"
    if size == len(data) and _LFS.fullmatch(data):
        return "lfs_pointer"
    if b"\0" not in data and re.search(rb"(?m)^<<<<<<< ", data.removeprefix(b"\xef\xbb\xbf")):
        return "conflict_marker"
    return "present"


def _local(path):
    if (not path.is_absolute() or ".." in path.parts or ":" in str(path)[len(path.anchor):]
            or "\0" in str(path)):
        return False
    if os.name == "nt":
        import ctypes
        if (not re.fullmatch("[a-zA-Z]:", path.drive)
                or any(part.endswith((".", " ")) for part in path.parts[1:])
                or getattr(os.path, "isreserved", lambda p: p.is_reserved())(path)):
            return False
        return ctypes.windll.kernel32.GetDriveTypeW(str(path.anchor)) == 3
    return True


def _ordinary(info):
    return not getattr(info, "st_file_attributes", 0) & (
        stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_OFFLINE)


def _version(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def observe_file(assembly, reported):
    """Check one sibling only. The private version tuple is never exported."""
    outside = ("out_of_scope", None)
    if not assembly or not reported:
        return outside
    reference, parent = Path(reported), Path(assembly)
    if (reference.parent != parent.parent or reference == parent
            or reference.suffix.lower() not in (".sldprt", ".sldasm")
            or parent.suffix.lower() != ".sldasm" or not _local(parent) or not _local(reference)):
        return outside
    try:
        for directory in reversed(reference.parents):
            meta = directory.lstat()
            if not stat.S_ISDIR(meta.st_mode) or not _ordinary(meta):
                return outside
        try:
            first = reference.lstat()
        except FileNotFoundError:
            return "missing", None
        if not stat.S_ISREG(first.st_mode) or not _ordinary(first) or first.st_nlink != 1:
            return outside
        version = _version(first)
        with reference.open("rb", buffering=0) as source:
            if version != _version(os.fstat(source.fileno())):
                return "unreadable", None
            data = source.read(_LIMIT)
            if (len(data) != min(first.st_size, _LIMIT) or version != _version(os.fstat(source.fileno()))
                    or version != _version(reference.lstat())):
                return "unreadable", None
        return _classify(data, first.st_size), version
    except (OSError, ValueError):
        return "unreadable", None
