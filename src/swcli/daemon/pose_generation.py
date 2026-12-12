"""Worker-local provenance, derived solely from successful public calls.

Unrelated operations can never be rejected by this passive recorder. They
discard a partial recipe. A loaded assembly cannot enter the recipe.
"""
from hashlib import sha256
from pathlib import Path


def fingerprint(path):
    info = path.stat()
    if (not path.is_absolute() or path.resolve(strict=True) != path or path.is_symlink()
            or not path.is_file() or info.st_nlink != 1 or not 0 < info.st_size <= 8 * 1024 * 1024
            or getattr(info, "st_file_attributes", 0) & 1024 or path.drive.startswith("\\\\")):
        raise ValueError("expected a local regular generated file")
    return path, info.st_dev, info.st_ino, info.st_mtime_ns, sha256(path.read_bytes()).hexdigest()


_SEQUENCE = ("document.create", "sketch.circle", "feature.extrude", "document.save-as",
             "document.close", "document.open", "document.create", "assembly.add-component",
             "assembly.add-component", "document.save-as")


def pending(state, request):
    """Verify the part before opening it too, never trust caller-supplied hashes."""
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
    if op in ("document.list", "document.lease.acquire", "document.lease.release"):
        return state
    i = state["step"]
    doc = result.get("document", {})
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
