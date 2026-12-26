"""Private, unsaved D9 observation. Move an already dimensioned view once."""
from hashlib import sha256
import json
import math
from pathlib import Path

from swcli.host_processes import solidworks_process_ids
from swcli.hosts.drawing_geometry import require
from swcli.hosts.windows import _dispatch
from swcli.hosts.windows_drawing_dimension import (
    _numbers, _trial_horizontal_dimension, _visible_model_edge, context, projection_context,
)
from swcli.hosts.windows_drawing_view import _put
from swcli.hosts.windows_drawings import _get, _observe, _source
from swcli.hosts.windows_edge_observation import observe_part_edges_with_handles
from swcli.hosts.windows_entity_references import resolve_verified_reference
from swcli.hosts.windows_open_modes import open_explicit_document
from swcli.hosts.windows_rectangle_dimensions import _INPUT_VALUE_ON_CREATE, _prompt


def digest(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1, "isolated file required")
    return sha256(path.read_bytes()).hexdigest()


def pair(app, a, b):
    require(a is not None and b is not None, "missing native identity")
    values = [app.IsSame(a, b), app.IsSame(b, a)]
    require(all(type(v) is int and v in (0, 1) for v in values) and values[0] == values[1],
            "unsupported or asymmetric native identity")
    return values


def census(app, part, record):
    raw, bindings = observe_part_edges_with_handles(app, part)
    record(edge_observation=raw)
    require(raw["ok"] and len(bindings) == 12, "complete synthetic block required")
    return raw["edges"], bindings


def locate(rows, z):
    matches = []
    for i, row in enumerate(rows):
        data = row["parameter_data"]
        a, b = sorted([data["start_point_mm"], data["end_point_mm"]])
        if math.dist(a, [-9., -4., z]) < 1e-6 and math.dist(b, [9., -4., z]) < 1e-6:
            matches.append(i)
    require(len(matches) == 1, "unique synthetic horizontal edge required")
    return matches[0]


def mapping(app, part, view, refs, record):
    rows, bindings = census(app, part, record)
    extension = _get(part, "Extension")
    targets = []
    for ref, z in zip(refs, (4., 0.)):
        resolved = resolve_verified_reference(extension, ref)
        pairs = [pair(app, resolved, item.edge) for item in bindings]
        record(z_mm=z, source_ref=ref.hex(), current_edges=pairs)
        require(pairs.count([1, 1]) == 1 and pairs[locate(rows, z)] == [1, 1],
                "persistent edge missing or swapped")
        targets.append(resolved)
    front, rear = targets
    mapped = _visible_model_edge(app, part, view, front)
    component, = _get(view, "GetVisibleComponents")
    edges = [_dispatch(x) for x in view.GetVisibleEntities2(_dispatch(component), 1)]
    models = [_dispatch(extension.GetCorrespondingEntity2(edge)) for edge in edges]
    visible = [pair(app, mapped, edge) for edge in edges]
    top = [pair(app, front, model) for model in models]
    hidden = [pair(app, rear, model) for model in models]
    record(visible=visible, model_front=top, model_rear=hidden)
    require(len(edges) == 4 and visible == top and top.count([1, 1]) == 1
            and all(item == [0, 0] for item in hidden), "unexpected visible or occluded edge")
    return front, mapped


def create(app, drawing, part, view, edge, at, guard, record):
    receipt = {}
    guard()
    original = _prompt(app)
    record(prompt_before=original)
    primary = None
    try:
        if original:
            app.SetUserPreferenceToggle(_INPUT_VALUE_ON_CREATE, False)
        require(_prompt(app) is False, "prompt still enabled")
        return _trial_horizontal_dimension(app, drawing, part, view, edge, receipt,
                                           insertion=at, length=.018, recheck=guard)
    except BaseException as exc:
        primary = exc
        raise
    finally:
        restored = None
        try:
            if original:
                app.SetUserPreferenceToggle(_INPUT_VALUE_ON_CREATE, True)
            restored = _prompt(app)
            require(restored is original, "input prompt restoration uncertain")
        except BaseException as error:
            receipt["restore_error"] = str(error)
            if primary is None:
                raise
        finally:
            record(creation=receipt, prompt_after=restored, primary_error=str(primary) if primary else None)


def verify_shift(first, last):
    for name in ("position", "origin", "left", "right"):
        a, b = first[name], last[name]
        shift = [.007, -.004] if name == "position" else [.007, -.004, 0.]
        require(len(a) == len(b) == len(shift) and
                math.dist([y-x for x, y in zip(a, b)], shift) < 1e-7, name + " shift differs")


def run(mode, app, base, record):
    require(mode == "follow" and _get(app, "GetDocumentCount") == 0, "fresh host required")
    manifest = json.loads((base / "views130.json").read_text(encoding="utf-8"))
    info = manifest["frames"]["initial"]
    part_path, drawing_path = base / "anchor130.SLDPRT", base / "initial130.SLDDRW"

    def unchanged():
        require(digest(part_path) == manifest["part"] and digest(drawing_path) == info["sha"], "file changed")

    def opened(path, kind, readonly):
        state = {}
        handle = open_explicit_document(app, path, kind, "resolved", {}, readonly, None, state)
        record(opened=state)
        require(handle is not None and not state["api_errors"] and not state["api_warnings"]
                and state["open_mode"]["actual"] == "resolved" and state["open_mode"]["actual_read_only"] is readonly
                and Path(_get(handle, "GetPathName")).resolve() == path.resolve(), "unexpected open")
        return handle

    unchanged()
    part = opened(part_path, 1, True)
    title = _get(part, "GetTitle")
    drawing = opened(drawing_path, 3, False)
    source = _source(part)
    stamp = _get(drawing, "GetUpdateStamp")
    params = dict(sheet=info["sheet"], view=info["view"], configuration=info["configuration"],
                  source_update_stamp=source["update_stamp"])
    initial, sheet, view = context(app, drawing, part, params, stamp)
    require(initial["read_only"] is False, "writable copy required")
    rows, bindings = census(app, part, record)
    refs = [bindings[locate(rows, z)].reference for z in (4., 0.)]
    front, _ = mapping(app, part, view, refs, record)
    pid = _get(app, "GetProcessID")

    def identity():
        require(type(pid) is int and pid > 0 and solidworks_process_ids() == [pid]
                and _get(app, "GetDocumentCount") == 2 and pair(app, _get(app, "ActiveDoc"), drawing) == [1, 1]
                and pair(app, _get(drawing, "GetCurrentSheet"), sheet) == [1, 1]
                and _source(part) == source and _get(part, "IsOpenedReadOnly") is True, "host changed")
        frame = {}
        current, = _observe(drawing, frame)
        require(pair(app, view, current) == [1, 1] and pair(app, _get(current, "ReferencedDocument"), part) == [1, 1]
                and frame["sheet"] == initial["frame"]["sheet"], "sheet or view changed")
        return current, frame

    def guard():
        _, frame = identity()
        require(frame == initial["frame"] and _get(drawing, "GetUpdateStamp") == stamp
                and _get(drawing, "GetSaveFlag") is False, "drawing changed before creation")

    x, y = info["position"]
    require(math.dist(initial["frame"]["views"][0]["position"], [x, y]) < 1e-8, "unexpected initial position")
    prompt = _prompt(app)
    display = create(app, drawing, part, view, front, (x, y-.04, 0.), guard, record)
    annotation = _dispatch(_get(display, "GetAnnotation"))
    dimension = _dispatch(display.GetDimension2(0))

    def observe(label):
        current, frame = identity()
        row, = frame["views"]
        edge, mapped = mapping(app, part, current, refs, record)
        attached, = _get(annotation, "GetAttachedEntities3")
        attached = _dispatch(attached)
        reverse = _dispatch(_get(part, "Extension").GetCorrespondingEntity2(attached))
        points, enabled = projection_context(app, current, [[-.009, -.004, .004], [.009, -.004, .004]])
        state = dict(position=row["position"], origin=_numbers(_get(annotation, "GetPosition"), 3),
                     left=points[0], right=points[1], value=_get(dimension, "SystemValue"),
                     override=_get(display, "GetOverride"), attachment=pair(app, attached, mapped),
                     reverse=pair(app, reverse, edge), prompt=enabled, count=_get(current, "GetAnnotationCount"),
                     stamp=_get(drawing, "GetUpdateStamp"), dirty=_get(drawing, "GetSaveFlag"))
        record(stage=label, state=state)
        require(state["count"] == 1 and state["dirty"] is True and enabled is prompt
                and state["override"] is False and type(state["value"]) is float
                and abs(state["value"]-.018) < 1e-9 and state["attachment"] == state["reverse"] == [1, 1]
                and _get(_get(drawing, "Extension"), "NeedsRebuild2") == 0
                and _get(drawing, "SelectionManager").GetSelectedObjectCount2(-1) == 0,
                "annotation, selection, prompt or drawing state differs")
        unchanged()
        return state

    first = observe("dimensioned")
    require(math.dist(first["position"], [x, y]) < 1e-8, "view shifted before move")
    identity()
    record(move_attempted=True, position_m=[x+.007, y-.004])
    _put(view, (x+.007, y-.004))
    require(_get(drawing, "EditRebuild3") is True, "view rebuild failed")
    last = observe("moved")
    verify_shift(first, last)
    app.CloseDoc(_get(drawing, "GetTitle"))
    if _get(app, "GetDocumentCount") == 1:
        require(pair(app, _get(app, "ActiveDoc"), part) == [1, 1], "foreign remaining document")
        app.CloseDoc(title)
    require(_get(app, "GetDocumentCount") == 0 and _prompt(app) is prompt, "close or prompt failed")
    unchanged()
    record(complete=True, saved=False, public_acceptance=False)
