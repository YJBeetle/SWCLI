"""Track only the public commands that generate one right-view drawing on this STA."""
from pathlib import Path
from .pose_generation import fingerprint
from .documents import DEFAULT_SESSION_ID
from ..drawing_view import INSERT

_STEPS = ("document.create", "sketch.rectangle", "feature.extrude", "sketch.circle",
          "feature.cut-extrude", "sketch.circle", "feature.cut-extrude", "document.save-as",
          "document.close", "document.open", "document.create", INSERT, "document.save-as")
READY = len(_STEPS)
BLANK = _STEPS.index(INSERT)


def pending(state, request):
    if state and state["step"] == 9 and request["operation"] == "document.open":
        try:
            if fingerprint(Path(request["parameters"]["path"])) != state["source_file"]:
                return None
        except (KeyError, TypeError, OSError, RuntimeError, ValueError):
            return None
    return state


def _advance(state, request, result):
    op, p = request["operation"], request["parameters"]
    session = request.get("session_id") or DEFAULT_SESSION_ID
    if not session or result.get("ok") is not True:
        return None
    doc = result.get("document", {})
    if op == "document.create" and p == {"type": "part"} and not doc["path"]:
        return dict(session=session, part=doc["document_id"], step=1)
    if not state or session != state["session"]:
        return None
    if op in ("document.list", "document.lease.acquire", "document.lease.release"):
        state.pop("ticket", None)
        return state
    i = state["step"]
    if i >= READY or op != _STEPS[i]:
        return None
    if i not in (9, 10):
        owner = state["part" if i < 9 else "drawing"]
        if request.get("document_id") != owner or doc["document_id"] != owner:
            return None
    if i in (1, 3, 5):
        geometry = {1: (0, 0, 40, 30), 3: (-8, -3, 2), 5: (10, 5, 3)}[i]
        if (p["plane"] != "front" or (p.get("center_x_mm", 0), p.get("center_y_mm", 0)) != geometry[:2]
                or (i == 1 and (p["width_mm"], p["height_mm"]) != geometry[2:])
                or (i != 1 and p["radius_mm"] != geometry[2])):
            return None
        state["sketch"] = result["sketch"]["sketch_id"]
    elif i in (2, 4, 6):
        if (state["sketch"] != p["sketch_id"] or p.get("reverse", False)
                or i == 2 and (p["depth_mm"] != 8 or not p.get("merge", True))
                or i != 2 and p.get("end_condition") != "through-all"):
            return None
    elif i in (7, 12):
        path = Path(doc["path"])
        if (result["api_saved"] is not True or result["save_errors"] or result["save_warnings"]
                or doc["modified"] or path != Path(p["output"]).resolve()):
            return None
        state["source_file" if i == 7 else "drawing_file"] = fingerprint(path)
        state["stamp"] = doc["update_stamp"]
    elif i == 9:
        mode = result["open_mode"]
        if (mode["actual_read_only"] is not True or mode["actual"] != "resolved" or mode["view_only"]
                or result["api_errors"] or doc["modified"] or doc["document_id"] == state["part"]
                or fingerprint(Path(doc["path"])) != state["source_file"]):
            return None
        state.update(source=doc["document_id"], source_stamp=doc["update_stamp"])
    elif i == 10:
        if p["type"] != "drawing" or p["projection"] != "third-angle" or doc["path"]:
            return None
        state.update(drawing=doc["document_id"], stamp=doc["update_stamp"])
    elif i == BLANK:
        if p["source_document_id"] != state["source"]:
            return None
        state.update(sheet=result["sheet"], view=result["view"], configuration=result["configuration"])
    state["step"] += 1
    return state


def advance(state, request, result):
    try:
        return _advance(state, request, result)
    except (KeyError, TypeError, AttributeError, OSError, ValueError, RuntimeError):
        return None
