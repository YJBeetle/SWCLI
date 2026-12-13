"""One unaligned right view, no implicit selection, activation, save or retry."""
from math import isfinite
from pathlib import Path

from ..drawing_view import check_geometry, near
from .drawing_geometry import require
from .native_trace import native_call
from .windows import _com_value
from .windows_drawing_sheets import _check_navigation, _names
from .windows_drawings import _empty_target, _get, _healthy, _observe, _source
from .windows_feature_inspection import _same


def _zero(count, label):
    require(type(count) is int and count == 0, f"occupied or unknown {label}")


def obstacles(drawing, sheet, handles):
    # No assumptions about embedded formats or annotation bounding boxes.
    require(_get(sheet, "GetProperties2")[1] == 13, "native template type changed")
    allowed = ("", "*.drt")
    require(_get(sheet, "TitleBlock") is None and _get(sheet, "GetTemplateName") in allowed,
            "title block or sheet format present")
    extension = _get(drawing, "Extension")
    _zero(native_call("view-move", "GetOLEObjectCount", lambda: extension.GetOLEObjectCount(0)), "OLE count")
    pseudo = _get(drawing, "GetFirstView")
    require(_get(pseudo, "Type") == 1, "expected sheet pseudo-view")
    for view in (pseudo, *handles):
        for key in ("GetAnnotationCount", "GetTableAnnotationCount", "GetSketchPictureCount"):
            _zero(_get(view, key), key)
    for sketch in (_get(pseudo, "GetSketch"), _get(sheet, "GetTemplateSketch")):
        if sketch is not None:
            _zero(_get(sketch, "GetSketchBlockInstanceCount"), "sketch blocks")
            _zero(_get(sketch, "GetSketchPictureCount"), "sketch pictures")
            segments = _get(sketch, "GetSketchSegments")
            require(segments is None or (isinstance(segments, (list, tuple)) and not segments),
                    "unknown sheet or format geometry")


def _put(view, position):
    import pythoncom
    from win32com.client import VARIANT

    coordinates = VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, tuple(position))
    dispatch = view._oleobj_
    member = dispatch.GetIDsOfNames("Position")
    dispatch.Invoke(member, 0, pythoncom.DISPATCH_PROPERTYPUT, False, coordinates)


def context(app, drawing, part, sheet, source, path, read_only, dirty):
    require(_same(app, drawing, _get(app, "ActiveDoc")) and _get(app, "GetDocumentCount") == 2
            and _get(app, "Visible") is False and _get(app, "RevisionNumber") == "33.5.0",
            "expected an active drawing and its source on owned hidden 33.5.0")
    require(_get(drawing, "GetType") == 3 and _get(drawing, "GetPathName") == path
            and _get(drawing, "IsOpenedReadOnly") is read_only and _get(drawing, "GetSaveFlag") is dirty
            and _get(drawing, "IsOpenedViewOnly") is False and _get(drawing, "IsDetailingMode") is False,
            "drawing identity or state changed")
    require(source["type"] == 1 and not source["modified"] and source["needs_rebuild"] == 0
            and _get(part, "IsOpenedReadOnly") is True and _get(part, "IsOpenedViewOnly") is False
            and _get(_get(part, "SketchManager"), "ActiveSketch") is None and _source(part) == source,
            "referenced part changed")
    require(_same(app, sheet, _get(drawing, "GetCurrentSheet"))
            and _names(drawing) == (_get(sheet, "GetName"),), "sheet changed")
    _zero(_get(_get(drawing, "Extension"), "NeedsRebuild2"), "drawing rebuild status")
    _check_navigation(app, drawing)
    stamp = _get(drawing, "GetUpdateStamp")
    require(type(stamp) is int and stamp >= 0, "invalid drawing stamp")
    return stamp


def _blank_sheet(frame):
    sheet = frame["sheet"]
    props = sheet["properties"]
    require(props[:2] == [6, 13] and props[4] == 0 and near(props[5:7], [.297, .210])
            and sheet["format_path"] in ("", "*.drt") and sheet["format_available"] is False,
            "expected blank landscape third-angle A4")


def observe(params, *, moved=False, scaled=False, before_scale=False):
    app, drawing, part, sheet, source, path, read_only = params
    frame = {}
    views = _observe(drawing, frame)
    require(len(views) == 1, "expected exactly one independent right view")
    _blank_sheet(frame)
    view, = views
    row, = frame["views"]
    require(_get(sheet, "GetName") == frame["sheet"]["name"]
            and _get(view, "IsLightweight") is False and _get(view, "IsModelLoaded") is True
            and _same(app, _get(view, "ReferencedDocument"), part)
            and Path(row["path"]).resolve() == Path(source["path"]).resolve()
            and row["configuration"] == source["configuration"], "view reference differs")
    kind = _get(view, "Type")
    require(type(kind) is int and kind == 7 and _get(view, "GetBaseView") is None
            and _get(view, "PositionLocked") is False, "unexpected view type, parent or lock")
    _zero(_get(view, "GetAlignment"), "alignment")
    _zero(native_call("view-move", "GetDependentViewCount", lambda: view.GetDependentViewCount(True, 0)),
          "view dependencies")
    # Only a read-only reopen can discover an independent 1:1 view without a write.
    scaled = scaled or (read_only and row["scale"] == [1, 1])
    require(_get(view, "UseSheetScale") is (not scaled) and _get(view, "UseParentScale") is False,
            "unexpected scale inheritance")
    decimal = _get(view, "ScaleDecimal")
    sheet_ratio = frame["sheet"]["properties"][2:4]
    if scaled or before_scale:
        require(type(decimal) in (int, float) and decimal == (1 if scaled else 2)
                and row["scale"] == [decimal, 1] and sheet_ratio == [2, 1],
                "unexpected native view or sheet scale")
    else:
        require(near([decimal], [2]) and near(sheet_ratio, [2, 1]), "unexpected scale")
    geometry = row["position"], row["outline"], row["transform"], row["scale"]
    shifted = moved or read_only and near(row["position"], [.1495, .125])
    if scaled:
        check_geometry(*geometry, shifted, scaled=True)
    else:
        check_geometry(*geometry, shifted)
    left, bottom, right, top = row["outline"]
    require(.010 < left < right < .287 and .055 < bottom < top < .200 and
            (moved or read_only or right + .001 < .287), "swept outline enters margin or title strip")
    obstacles(drawing, sheet, views)
    return frame, view


def _selection_count(manager):
    return native_call("view-insert-selection", "GetSelectedObjectCount2",
                       lambda: manager.GetSelectedObjectCount2(-1))


def _deselect_first(manager):
    import pythoncom
    from win32com.client import VARIANT

    # ISelectionMgr.DeSelect2 expects a one-based index array and a selection mark.
    indices = VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_I4, (1,))
    return manager.DeSelect2(indices, -1)


def finish_insert(params, created, live):
    """Restore an initially empty selection only for the new view on this blank fixture."""
    app, drawing, part, sheet, source, path, read_only = params
    require(not path and read_only is False and _get(drawing, "GetPathName") == ""
            and _get(drawing, "IsOpenedReadOnly") is False and _get(app, "Visible") is False
            and _same(app, _get(app, "ActiveDoc"), drawing)
            and _same(app, _get(drawing, "GetCurrentSheet"), sheet)
            and _get(drawing, "ActiveDrawingView") is None, "generated drawing no longer active")
    live()
    manager = _get(drawing, "SelectionManager")
    count = _selection_count(manager)
    require(type(count) is int and count in (0, 1), "unexpected selection after insert")
    if count == 0:
        return
    kind = native_call("view-insert-selection", "GetSelectedObjectType3",
                       lambda: manager.GetSelectedObjectType3(1, -1))
    require(type(kind) is int and kind == 12, "new selection is not a drawing view")
    selected = native_call("view-insert-selection", "GetSelectedObject6",
                           lambda: manager.GetSelectedObject6(1, -1))
    require(selected is not None, "missing selected view")
    same = native_call("view-insert-selection", "IsSame", lambda: app.IsSame(created, selected))
    require(type(same) is int and same == 1, "new selection differs from inserted view")
    returned = native_call("view-insert-selection", "DeSelect2", lambda: _deselect_first(manager))
    _zero(_selection_count(manager), "selection after generated view deselection")
    require(type(returned) is int and returned in (-1, 1), "generated view deselection failed")


def _right_name(part):
    """Use only observed, exact native spellings. Never derive a name from list order."""
    names = native_call("view-standard", "IModelDoc2.GetModelViewNames",
                        lambda: _com_value(part, "GetModelViewNames"))
    require(isinstance(names, (tuple, list)) and all(type(name) is str and name and "\0" not in name
                                                     for name in names), "invalid native view names")
    matches = [name for name in names if name in ("*Right", "*右视")]
    require(len(matches) == 1, "expected one supported standard right view name")
    # swStandardViews_e identifiers. The VM returned zero matrices for named views.
    for identifier, expected in ((4, [0, 0, 1, 0, 1, 0, -1, 0, 0]), (1, [1, 0, 0, 0, 1, 0, 0, 0, 1])):
        rotation = native_call("view-standard", f"GetStandardViewRotation({identifier})",
                               lambda: part.GetStandardViewRotation(identifier))
        require(isinstance(rotation, (tuple, list)) and all(type(x) is float and isfinite(x) for x in rotation)
                and near(rotation, expected), f"unexpected standard rotation {identifier}")
    return matches[0]


def insert(params, mutation, live):
    app, drawing, part, sheet, source, path, read_only = params
    require(not path and read_only is False, "expected an unsaved writable drawing")
    frame = {}
    _empty_target(drawing, frame)
    _blank_sheet(frame)
    obstacles(drawing, sheet, [])
    _healthy(part)
    name = _right_name(part)
    _zero(_selection_count(_get(drawing, "SelectionManager")), "selection before insert")
    live()
    mutation.update(attempted=True, may_have_changed=True)
    view = native_call("view-insert", "CreateDrawViewFromModelView3",
                       lambda: drawing.CreateDrawViewFromModelView3(source["path"], name, .1485, .125, 0.))
    require(view is not None, "native view creation failed")
    mutation["native_succeeded"] = True
    require(_get(drawing, "EditRebuild3") is True, "drawing rebuild failed")
    _healthy(drawing)
    return view


def move(params, before, view, mutation):
    row, = before["views"]
    x, y = row["position"]
    mutation.update(attempted=True, may_have_changed=True)
    native_call("view-move", "Position.put", lambda: _put(view, [x+.001, y]))
    mutation["native_succeeded"] = True
    require(_get(params[1], "EditRebuild3") is True, "drawing rebuild failed")
    frame, after = observe(params, moved=True)
    require(_same(params[0], view, after) and frame["sheet"] == before["sheet"], "view or sheet changed")
    actual, = frame["views"]
    for field, indices in (("position", (0,)), ("transform", (9,)), ("outline", (0,2))):
        require(near(actual[field], [value + (.001 if i in indices else 0.) for i,value in enumerate(row[field])]),
                "wrong " + field + " increment")
    for key in ("name", "path", "configuration", "scale"):
        require(row[key] == actual[key], "view identity or scale changed")
    return frame


def _put_scale(view):
    import pythoncom

    # ScaleDecimal also detaches this view. Never write UseSheetScale separately.
    dispatch = view._oleobj_
    dispatch.Invoke(dispatch.GetIDsOfNames("ScaleDecimal"), 0, pythoncom.DISPATCH_PROPERTYPUT, False, 1.0)


def scale(params, before, view, mutation, recheck):
    """Change only the untouched standalone right view from inherited 2:1 to independent 1:1."""
    app, drawing, _, _, _, path, read_only = params
    require(path and read_only is False, "expected a saved writable drawing")
    current, handle = observe(params, before_scale=True)
    require(current == before and _same(app, view, handle), "target changed before scaling")
    recheck()  # Revalidate the document, lease, file identities and ticket after native reads.
    mutation.update(attempted=True, may_have_changed=True)
    native_call("view-scale", "ScaleDecimal.put", lambda: _put_scale(view))
    mutation["native_succeeded"] = True
    require(_get(drawing, "EditRebuild3") is True, "drawing rebuild failed")
    frame, after = observe(params, scaled=True)
    require(_same(app, view, after) and frame["sheet"] == before["sheet"], "view or sheet changed")
    row, = before["views"]
    actual, = frame["views"]
    for key in ("name", "path", "configuration"):
        require(row[key] == actual[key], "view identity changed")
    require(near(actual["position"], row["position"])
            and near(actual["transform"][:9], row["transform"][:9]), "view center or orientation changed")
    return frame
