"""Private probe for an already-open drawing on its owning STA."""

from swcli.hosts.windows import _com_value as read


def _check(condition, reason):
    if not condition:
        raise ValueError(reason)


def _context(app, document, path, stamp):
    _check(app.IsSame(document, read(app, "ActiveDoc")) == 1, "active document changed")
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
    _check(app.IsSame(sheet, after) == 1 and read(after, "GetName") == current,
           "current sheet changed")
    _context(app, document, expected_path, expected_stamp)
    return {"sheet_names": list(names), "current_sheet": current, "update_stamp": expected_stamp}
