"""Fail-closed V21 native adapter. Candidate; Windows acceptance is still pending."""
from pathlib import Path

from .. import projected_view as contract
from ..projected_view import need, near
from .native_trace import native_call
from .windows import _com_value
from .windows_drawings import _observe, _source, _healthy
from .windows_drawing_sheets import _check_navigation, _names
from .windows_drawing_view import obstacles, _deselect_first
from .windows_feature_selections import _null_dispatch


def call(name, function):
    return native_call("projected-view", name, function)


def read(obj, name):
    return call(name, lambda: _com_value(obj, name))


def same(app, left, right):
    need(left is not None and right is not None, "missing native object")
    values = [call("IsSame", lambda: app.IsSame(left, right)),
              call("IsSame", lambda: app.IsSame(right, left))]
    need(all(type(v) is int and v == 1 for v in values), "unknown or different native object identity")
    return values


def integer(value, expected, label):
    need(type(value) is int and value == expected, "unexpected " + label)


def flag(value, label):
    need(type(value) in (bool, int) and value in (0, 1), "unknown " + label)
    return bool(value)


def context(params, *, dirty=False, selected=False):
    app, drawing, part, sheet, source, path, read_only = params
    same(app, drawing, read(app, "ActiveDoc"))
    integer(read(app, "GetDocumentCount"), 2, "document count")
    need(read(app, "Visible") is False and read(app, "RevisionNumber") == "33.5.0",
         "candidate requires hidden SOLIDWORKS 33.5.0; other native behavior is unsupported")
    integer(read(drawing, "GetType"), 3, "drawing type")
    need(Path(path).suffix.casefold() == ".slddrw" and read(drawing, "GetPathName") == path and
         read(drawing, "IsOpenedReadOnly") is read_only and
         read(drawing, "IsOpenedViewOnly") is False and read(drawing, "IsDetailingMode") is False and
         read(drawing, "GetSaveFlag") is dirty, "drawing identity, open mode or dirty state changed")
    integer(source["type"], 1, "source type")
    need(source["modified"] is False and source["needs_rebuild"] == 0 and
         Path(source["path"]).suffix.casefold() == ".sldprt" and
         read(part, "IsOpenedReadOnly") is True and read(part, "IsOpenedViewOnly") is False and
         read(read(part, "SketchManager"), "ActiveSketch") is None and _source(part) == source,
         "source must remain clean, resolved and read-only")
    same(app, sheet, read(drawing, "GetCurrentSheet"))
    need(_names(drawing) == (read(sheet, "GetName"),), "only the active single sheet is supported")
    integer(read(read(drawing, "Extension"), "NeedsRebuild2"), 0, "drawing rebuild state")
    if selected:
        need(read(drawing, "GetEditSheet") is True and read(drawing, "ActiveDrawingView") is None,
             "active drawing edit")
    else:
        _check_navigation(app, drawing)
    active = read(read(drawing, "SketchManager"), "ActiveSketch")
    if active is not None:
        # A sheet pseudo-view can expose its own sketch outside sketch editing.
        pseudo = read(drawing, "GetFirstView")
        integer(read(pseudo, "Type"), 1, "sheet pseudo-view")
        same(app, active, read(pseudo, "GetSketch"))
        template = read(sheet, "GetTemplateSketch")
        if template is not None:
            integer(call("IsSame", lambda: app.IsSame(active, template)), 0, "template identity")
            integer(call("IsSame", lambda: app.IsSame(template, active)), 0, "reverse template identity")
    stamp = read(drawing, "GetUpdateStamp")
    need(type(stamp) is int and stamp >= 0, "invalid update stamp")
    return stamp


def observe(params):
    app, drawing, part, sheet, source, _, _ = params
    raw = {}
    handles = _observe(drawing, raw)
    need(len(handles) in (1, 2), "expected one front or one front/top pair")
    rows = []
    classified = []
    for handle, data in zip(handles, raw["views"]):
        role = "front" if near(data["transform"][:9], contract.FRONT) else "top"
        row = dict(name=data["name"], configuration=data["configuration"], role=role,
                   position_m=data["position"], outline_m=data["outline"],
                   transform=data["transform"], scale_ratio=data["scale"], type=read(handle, "Type"),
                   alignment=read(handle, "GetAlignment"),
                   dependent_count=call("GetDependentViewCount", lambda: handle.GetDependentViewCount(True, 0)),
                   use_sheet_scale=flag(read(handle, "UseSheetScale"), "UseSheetScale"),
                   use_parent_scale=flag(read(handle, "UseParentScale"), "UseParentScale"),
                   source_same=same(app, read(handle, "ReferencedDocument"), part))
        need(read(handle, "IsModelLoaded") is True and read(handle, "IsLightweight") is False and
             read(handle, "PositionLocked") is False and
             Path(data["path"]).resolve() == Path(source["path"]).resolve() and
             near([read(handle, "ScaleDecimal")], [2]), "unsupported view load, source, lock or scale")
        classified.append((role, row, handle))
    classified.sort(key=lambda item: item[0])
    need([role for role, _, _ in classified] == (["front"] if len(handles) == 1 else ["front", "top"]),
         "ambiguous standard orientation")
    parent = classified[0][2]
    for role, row, handle in classified:
        base = read(handle, "GetBaseView")
        if role == "front":
            need(base is None, "front must be an independent root")
            row["base_same"] = []
        else:
            row["base_same"] = same(app, base, parent)
        rows.append(row)
    props = raw["sheet"]["properties"]
    x, y = rows[0]["position_m"]
    frame = dict(sheet=raw["sheet"]["name"], sheet_properties=props,
        projection=raw["sheet"]["projection"], parent_view=rows[0]["name"],
        configuration=source["configuration"], views=rows,
        state="front-only" if len(rows) == 1 else "projected",
        target_position_m=[x, y + (-contract.OFFSET_M if props[4] else contract.OFFSET_M)])
    need(frame["sheet"] == read(sheet, "GetName") and raw["sheet"]["format_available"] is False,
         "sheet or format changed")
    contract.check_frame(frame)
    obstacles(drawing, sheet, handles)
    _healthy(part)
    _healthy(drawing)
    return frame, [handle for _, _, handle in classified]


def selected_parent(app, manager, parent):
    integer(call("GetSelectedObjectCount2", lambda: manager.GetSelectedObjectCount2(-1)), 1, "selection count")
    integer(call("GetSelectedObjectType3", lambda: manager.GetSelectedObjectType3(1, -1)), 12, "selection type")
    integer(call("GetSelectedObjectMark", lambda: manager.GetSelectedObjectMark(1)), 0, "selection mark")
    same(app, call("GetSelectedObject6", lambda: manager.GetSelectedObject6(1, -1)), parent)


def select(drawing, name):
    return read(drawing, "Extension").SelectByID2(name, "DRAWINGVIEW", 0., 0., 0., False, 0, _null_dispatch(), 0)


def restore_selection(params, owned, live):
    app, drawing, _, sheet, _, _, _ = params
    same(app, drawing, read(app, "ActiveDoc"))
    same(app, sheet, read(drawing, "GetCurrentSheet"))
    need(read(app, "Visible") is False and read(drawing, "ActiveDrawingView") is None, "selection context changed")
    live()
    manager = read(drawing, "SelectionManager")
    count = call("GetSelectedObjectCount2", lambda: manager.GetSelectedObjectCount2(-1))
    need(type(count) is int and count in (0, 1), "unknown selection; left untouched")
    if not count:
        return
    integer(call("GetSelectedObjectType3", lambda: manager.GetSelectedObjectType3(1, -1)), 12, "cleanup selection type")
    integer(call("GetSelectedObjectMark", lambda: manager.GetSelectedObjectMark(1)), 0, "cleanup selection mark")
    selected = call("GetSelectedObject6", lambda: manager.GetSelectedObject6(1, -1))
    known = False
    for handle in owned:
        # Unknown/unsupported equality is not coerced to truthy; never blanket clear.
        forward = call("IsSame", lambda: app.IsSame(selected, handle))
        reverse = call("IsSame", lambda: app.IsSame(handle, selected))
        need(type(forward) is int and type(reverse) is int and forward in (0, 1) and reverse in (0, 1),
             "unknown cleanup identity; left untouched")
        known = known or forward == reverse == 1
    need(known, "unowned selection; left untouched")
    returned = call("DeSelect2", lambda: _deselect_first(manager))
    need(type(returned) is int and returned in (-1, 1), "deselection failed; do not retry")
    integer(call("GetSelectedObjectCount2", lambda: manager.GetSelectedObjectCount2(-1)), 0, "selection after cleanup")


def create(params, before, parent, receipt, check, live):
    app, drawing, _, _, _, _, _ = params
    owned, first_error = [parent], None
    frame = None
    try:
        check()
        receipt["selection_attempted"] = True
        need(call("SelectByID2", lambda: select(drawing, before["parent_view"])) is True,
             "parent selection failed")
        manager = read(drawing, "SelectionManager")
        selected_parent(app, manager, parent)
        current, handles = observe(params)
        need(current == before, "front changed during selection")
        same(app, parent, handles[0])
        check(selected=True)
        selected_parent(app, manager, parent)
        check(selected=True)  # Recheck stamp/source/lease after the final selection reads.
        receipt["mutation"].update(attempted=True, may_have_changed=True)
        x, y = before["target_position_m"]
        child = call("CreateUnfoldedViewAt3", lambda: drawing.CreateUnfoldedViewAt3(x, y, 0., False))
        need(child is not None, "native projected creation returned null; do not retry")
        owned.append(child)
        receipt["mutation"]["native_succeeded"] = True
        need(read(drawing, "EditRebuild3") is True, "projected rebuild failed")
        frame, handles = observe(params)
        need(frame["state"] == "projected" and frame["sheet_properties"] == before["sheet_properties"] and
             frame["sheet"] == before["sheet"], "unexpected sheet or model view count")
        same(app, parent, handles[0])
        same(app, child, handles[1])
        expected = dict(before["views"][0], alignment=1, dependent_count=1)
        need(frame["views"][0] == expected, "creation changed or replaced the original front")
    except Exception as exc:
        first_error = exc
    finally:
        if receipt["selection_attempted"]:
            try:
                restore_selection(params, owned, live)
            except Exception as exc:
                receipt["cleanup_errors"].append(dict(type=type(exc).__name__, message=str(exc)))
                if first_error is None:
                    first_error = exc
    if first_error is not None:
        raise first_error
    return frame, child
