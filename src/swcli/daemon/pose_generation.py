"""Worker-local provenance, derived solely from successful public calls.

Unrelated operations can never be rejected by this passive recorder. They
discard a partial recipe. Only a previewed generated pair can survive a close cycle.
"""
from hashlib import sha256
import os
from pathlib import Path
import stat


def _identity(info):
    # Windows path and handle views can differ in ctime and permission bits.
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= 8 * 1024 * 1024
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("expected a local regular generated file")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _path_identity(path):
    if not path.is_absolute() or path.resolve(strict=True) != path or path.is_symlink() or path.drive.startswith("\\\\"):
        raise ValueError("expected a local regular generated file")
    return _identity(path.stat())


def fingerprint(path):
    expected = _path_identity(path)
    dev, ino, size, mtime = expected
    with path.open("rb") as stream:
        if _identity(os.fstat(stream.fileno())) != expected:
            raise ValueError("generated file changed before reading")
        data = stream.read(size + 1)
        digest = sha256(data).hexdigest()
        if (len(data) != size or _identity(os.fstat(stream.fileno())) != expected
                or _path_identity(path) != expected):
            raise ValueError("generated file changed during reading")
    return path, dev, ino, mtime, digest


_SEQUENCE = ("document.create", "sketch.circle", "feature.extrude", "document.save-as",
             "document.close", "document.open", "document.create", "assembly.add-component",
             "assembly.add-component", "document.save-as")


def pending(state, request):
    """Verify the part before opening it too, never trust caller-supplied hashes."""
    if state and state.get("reopening") == "source" and request["operation"] == "document.list":
        return state
    if state and state.get("reopening") in ("source", "assembly"):
        try:
            expected = state[state["reopening"] + "_file"][0]
            if (request["operation"] != "document.open" or Path(request["parameters"]["path"]) != expected
                    or not _unchanged(state)):
                return None
        except (KeyError, TypeError, OSError, RuntimeError, ValueError):
            return None
    if state and state["step"] == 5 and request["operation"] == "document.open":
        try:
            path = Path(request["parameters"]["path"])
            if path != state["source_file"][0] or fingerprint(path) != state["source_file"]:
                return None
        except (KeyError, TypeError, OSError, RuntimeError, ValueError):
            return None
    return state


def record(state, request, result):
    op, p = request["operation"], request["parameters"]
    if result.get("ok") is not True:
        return None
    session = request.get("session_id")
    if not session:
        return None
    if op == "document.create" and p == {"type": "part"} and not result["document"]["path"]:
        return dict(session=session, part=result["document"]["document_id"], step=1)
    if not state or session != state["session"]:
        return None
    if state.get("reopening") and state["reopening"] != "ready":
        return _reopen(state, request, result)
    if op in ("document.list", "document.lease.acquire", "document.lease.release"):
        return state
    i = state["step"]
    doc = result.get("document", {})
    if (i == 10 and not state.get("reopening") and state.get("baseline") and op == "document.close"
            and request["document_id"] == doc["document_id"] == state["assembly"]
            and doc["modified"] is False and doc["update_stamp"] == state["stamp"]
            and Path(doc["path"]) == state["assembly_file"][0] and result["closed"] is True
            and result["discard"] is False and _unchanged(state)):
        return dict(state, reopening="closed")
    if i >= len(_SEQUENCE) or op != _SEQUENCE[i]:
        return None
    if i in (1, 2, 3, 4, 7, 8, 9):
        expected = state["part" if i < 5 else "assembly"]
        if request.get("document_id") != expected or doc.get("document_id") != expected:
            return None
    if i == 1:
        if p["plane"] != "front" or p["radius_mm"] != 4 or p.get("center_x_mm", 0) or p.get("center_y_mm", 0):
            return None
        state["sketch"] = result["sketch"]["sketch_id"]
    elif i == 2:
        if p["sketch_id"] != state["sketch"] or p["depth_mm"] != 10 or p.get("reverse") or not p.get("merge", True):
            return None
    elif i in (3, 9):
        path = Path(doc["path"])
        if (not result["api_saved"] or result["save_errors"] or result["save_warnings"]
                or doc["modified"] or path != Path(p["output"])):
            return None
        state["source_file" if i == 3 else "assembly_file"] = fingerprint(path)
        state["stamp"] = doc["update_stamp"]
    elif i == 5:
        mode = result["open_mode"]
        if (p.get("read_only") is not True or mode["actual_read_only"] is not True
                or mode["actual"] != "resolved" or mode["view_only"] or result["api_errors"] or doc["modified"]
                or fingerprint(Path(doc["path"])) != state["source_file"] or doc["document_id"] == state["part"]):
            return None
        state.update(source=doc["document_id"], part_stamp=doc["update_stamp"])
    elif i == 6:
        if p != {"type": "assembly"} or doc["path"]:
            return None
        state.update(assembly=doc["document_id"], names=[])
    elif i in (7, 8):
        if (Path(p["path"]) != state["source_file"][0] or p.get("x_mm", 0) or p.get("y_mm", 0)
                or p.get("z_mm", 0) != 30*(i-7) or result["component_count_after"] != i-6):
            return None
        name = result["component"]["name"]
        if name in state["names"] or Path(result["component"]["path"]) != state["source_file"][0]:
            return None
        state["names"].append(name)
    state["step"] += 1
    return state


def advance(state, request, result):
    try:
        return record(state, request, result)
    except (KeyError, TypeError, AttributeError, OSError, ValueError, RuntimeError):
        return None


def _reopen(state, request, result):
    """One clean close cycle only, and only after a verified native preview."""
    phase = state["reopening"]
    op, p = request["operation"], request["parameters"]
    doc = result.get("document", {})
    if phase == "closed":
        if op == "document.close":
            if (state.get("source_closed") or request["document_id"] != state["source"]
                    or doc["document_id"] != state["source"] or doc["modified"] is not False
                    or result["closed"] is not True or result["discard"] is not False):
                return None
            return dict(state, source_closed=True)
        if op == "document.list" and result["documents"] == [] and result["count"] == 0:
            return dict(state, reopening="source")
        if (op == "document.list" and not state.get("source_closed") and result["count"] == 1
                and len(result["documents"]) == 1 and result["documents"][0]["document_id"] == state["source"]):
            return state
        return None
    if phase == "source" and op == "document.list" and result["documents"] == [] and result["count"] == 0:
        return state
    if phase not in ("source", "assembly") or op != "document.open":
        return None
    source = phase == "source"
    path = state[phase + "_file"][0]
    mode = result["open_mode"]
    if (p.get("mode") != "resolved" or p.get("read_only") is not source or p.get("configuration")
            or set(p) - {"mode", "read_only", "configuration", "path"}
            or Path(p["path"]) != path or Path(doc["path"]) != path
            or result["api_errors"] != 0 or result["read_only"] is not source
            or mode["actual"] != "resolved" or mode["actual_read_only"] is not source
            or mode["view_only"] is not False or doc["modified"] is not False or doc["active"] is not True
            or doc["type"] != (1 if source else 2) or type(doc["update_stamp"]) is not int
            or doc["document_id"] in (state["assembly"], state["source"], state["part"], state.get("closed_source"))
            or not _unchanged(state)):
        return None
    if source:
        return dict(state, reopening="assembly", closed_source=state["source"],
                    source=doc["document_id"], part_stamp=doc["update_stamp"])
    if mode["resolved_count"] != 2 or mode["suppressed_count"] or mode["lightweight_count"]:
        return None
    return dict(state, reopening="ready", assembly=doc["document_id"], stamp=doc["update_stamp"])


def _unchanged(state):
    return all(fingerprint(state[key][0]) == state[key] for key in ("source_file", "assembly_file"))
