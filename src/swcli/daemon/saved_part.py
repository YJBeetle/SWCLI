"""File identity check shared by explicit edits of reopened parts."""
from .operations import DocumentUpdateConflict


def saved_file(document, expected):
    import hashlib
    from pathlib import Path
    from ..hosts.windows import _com_value

    path = Path(_com_value(document, "GetPathName"))
    if (not path.is_absolute() or path.suffix.lower() != ".sldprt" or not path.is_file()
            or _com_value(document, "IsOpenedReadOnly") is not False):
        raise DocumentUpdateConflict("expected writable saved part")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != expected:
        raise DocumentUpdateConflict("saved part SHA-256 differs from request")
    return path, expected
