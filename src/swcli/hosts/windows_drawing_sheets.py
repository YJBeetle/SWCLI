"""Observe and activate exact tabs on the active, saved read-only drawing."""

from .native_trace import native_call
from .windows import _com_value as read, _error
from .windows_feature_inspection import _same


def _check(condition, reason):
    if not condition:
        raise ValueError(reason)


def _context(app, document, path, stamp):
    _check(_same(app, document, read(app, "ActiveDoc")), "active document changed")
    _check(read(document, "GetType") == 3 and read(document, "GetPathName") == path,
           "unexpected drawing")
    _check(read(document, "IsOpenedReadOnly") is True
           and read(document, "IsOpenedViewOnly") is False
           and read(document, "IsDetailingMode") is False
           and read(document, "GetSaveFlag") is False, "unsafe drawing state")
    value = read(document, "GetUpdateStamp")
    _check(type(value) is int and value == stamp, "drawing update stamp changed")


def _names(document):
    count = read(document, "GetSheetCount")
    _check(type(count) is int and 1 <= count <= 256, "unsupported sheet count")
    names = read(document, "GetSheetNames")
    _check(isinstance(names, (list, tuple)) and len(names) == count, "incomplete sheet list")
    _check(all(isinstance(n, str) and n.strip() and len(n) <= 256 and "\0" not in n
               for n in names), "invalid sheet name")
    _check(len({n.casefold() for n in names}) == count, "ambiguous sheet names")
    return tuple(names)


def observe(app, document, *, expected_path, expected_stamp):
    """Return native order verbatim without activation or document writes."""
    _check(isinstance(expected_path, str) and expected_path.strip()
           and type(expected_stamp) is int and expected_stamp >= 0, "invalid expected identity")
    _context(app, document, expected_path, expected_stamp)
    sheet = read(document, "GetCurrentSheet")
    current = read(sheet, "GetName")
    names = _names(document)
    _check(current in names, "missing current sheet")
    _check(names == _names(document), "sheet list changed")
    after = read(document, "GetCurrentSheet")
    _check(_same(app, sheet, after) and read(after, "GetName") == current,
           "current sheet changed")
    _context(app, document, expected_path, expected_stamp)
    return {"sheet_names": list(names), "current_sheet": current, "update_stamp": expected_stamp}


def _check_navigation(app, document):
    _check(read(document, "GetEditSheet") is True, "sheet format editing is active")
    _check(read(document, "ActiveDrawingView") is None, "a drawing view is active")
    selection = read(document, "SelectionManager")
    count = native_call("drawing-sheet", "GetSelectedObjectCount2",
                        lambda: selection.GetSelectedObjectCount2(-1))
    _check(type(count) is int and count == 0, "sheet activation requires an empty selection")
    # A normal drawing may expose the sheet pseudo-view's own sketch.
    active = read(read(document, "SketchManager"), "ActiveSketch")
    if active is not None:
        sketch = read(read(document, "GetFirstView"), "GetSketch")
        template = read(read(document, "GetCurrentSheet"), "GetTemplateSketch")
        _check(_same(app, active, sketch) and not _same(app, active, template),
               "cannot activate a sheet during sketch editing")


def drawing_sheet(app, document, operation, *, path, stamp, check_lease, sheet=None, expected_current_sheet=None):
    """Only the activate route may call ActivateSheet. Never retry or save."""
    result = {"ok": False, "action": operation}
    activate = operation == "drawing.sheet.activate"
    if activate:
        result.update(requested_sheet=sheet, mutation={"attempted": False, "may_have_changed": False})
    try:
        before = observe(app, document, expected_path=path, expected_stamp=stamp)
        if activate:
            current = result["previous_sheet"] = before["current_sheet"]
            _check(current == expected_current_sheet, "current sheet no longer matches expected_current_sheet")
            _check(sheet in before["sheet_names"], "target sheet name not found")
            changed = sheet != current
            if changed:
                _check_navigation(app, document)
                _check(observe(app, document, expected_path=path, expected_stamp=stamp) == before,
                       "sheet state changed before activation")
                # A short lease may expire during the native preflight reads.
                check_lease()
                result["mutation"] = {"attempted": True, "may_have_changed": True}
                activated = native_call("drawing-sheet", "ActivateSheet", lambda: document.ActivateSheet(sheet))
                _check(activated is True, "ActivateSheet did not return true")
                after = observe(app, document, expected_path=path, expected_stamp=stamp)
                _check(after["sheet_names"] == before["sheet_names"] and after["current_sheet"] == sheet,
                       "unexpected sheet order or current sheet after activation")
                _check_navigation(app, document)
                before = after
            result["changed"] = changed
        result.update(ok=True, read_only=True, **before)
    except Exception as exc:
        result["error"] = _error(exc)
    return result
