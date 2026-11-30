"""A guarded Text2 edit for one verified local BOM data cell."""

from copy import deepcopy
import sys

from ..drawing_bom_cell_edit import CellWitness, qualify_bom_cell
from ..windows_tray import is_wine
from .drawing_geometry import require
from .native_trace import native_call
from .windows import _error
from .windows_custom_properties import _require_writable
from .windows_drawing_bom import _call, _find_bom, _get, _observe, _page
from .windows_drawings import _active


def _indexed(table, member, *args, replacement=None):
    from pythoncom import DISPATCH_PROPERTYGET, DISPATCH_PROPERTYPUT

    raw = table._oleobj_
    dispid = raw.GetIDsOfNames(member)
    if replacement is None:
        return native_call("drawing-bom-cell", member, lambda: raw.Invoke(
            dispid, 0, DISPATCH_PROPERTYGET, True, *args))
    return native_call("drawing-bom-cell", member + ".put", lambda: raw.Invoke(
        dispid, 0, DISPATCH_PROPERTYPUT, False, *args, replacement))


def _witness(table, row, column):
    import pythoncom
    from win32com.client import VARIANT

    byref_long = pythoncom.VT_BYREF | pythoncom.VT_I4
    with_row, with_column = (VARIANT(byref_long, -1) for _ in range(2))
    table._FlagAsMethod("IsCellMerged")
    return CellWitness(
        editable=_call(table, "IsCellTextEditable", row, column),
        row_hidden=_indexed(table, "RowHidden", row),
        column_hidden=_indexed(table, "ColumnHidden", column),
        merged=_call(table, "IsCellMerged", row, column, with_row, with_column),
        raw_text=_indexed(table, "Text2", row, column, True),
    )


def _raw_cells(table, snapshot):
    rows = [[_indexed(table, "Text2", row["index"], column["index"], True)
             for column in snapshot[0]["columns"]] for row in snapshot[0]["rows"]]
    require(all(type(cell) is str and len(cell) <= 4096 for row in rows for cell in row),
            "BOM raw text is unreadable or exceeds the cell limit")
    return rows


def _read(document):
    sheet, views = _page(document)
    selected = _find_bom(document)
    require(selected is not None, "expected one BOM feature")
    snapshot = _observe(document, views, selected=selected)
    return sheet["name"], snapshot, selected[-1]


def edit_drawing_bom_cell_windows(*, app, document, table_name, row, column,
                                  expected_text, replacement, check_target):
    result = dict(ok=False, action="drawing.bom.edit", cleanup_errors=[],
                  mutation=dict(attempted=False, may_have_changed=False))
    try:
        require(sys.platform == "win32" and not is_wine() and _get(app, "RevisionNumber") == "33.5.0",
                "BOM cell editing requires native Windows SOLIDWORKS 33.5.0")
        _active(app, document)
        _require_writable(document)
        require(_get(document, "GetEditSheet") is True, "drawing must be in sheet editing mode")
        sheet, before, table = _read(document)
        result.update(sheet_name=sheet, table_name=table_name, row=row, column=column)
        if (row >= len(before[0]["rows"]) or column >= len(before[0]["columns"])):
            raise ValueError("BOM coordinates are outside the observed table")
        witness = _witness(table, row, column)
        changed = qualify_bom_cell(before, table_name=table_name, row=row, column=column,
                                   expected_text=expected_text, replacement=replacement, witness=witness)
        if changed:
            expected_raw = _raw_cells(table, before)
            require(expected_raw[row][column] == expected_text, "BOM raw text changed before write")
            expected_raw[row][column] = replacement
        # A fresh dual CAS follows the other native reads, immediately before the lease/stamp check.
        require(_indexed(table, "Text2", row, column, True) == expected_text
                and _indexed(table, "DisplayedText2", row, column, True) == expected_text,
                "BOM cell text changed before write")
        _active(app, document)
        check_target()
        if changed:
            result["mutation"].update(attempted=True, may_have_changed=True)
            _indexed(table, "Text2", row, column, True, replacement=replacement)
            after_sheet, after, after_table = _read(document)
            result["tables"] = after
            expected = deepcopy(before)
            expected[0]["rows"][row]["cells"][column] = replacement
            require(after_sheet == sheet and after == expected and _raw_cells(after_table, after) == expected_raw,
                    "BOM edit did not round trip or another BOM field changed")
            require(_get(document, "GetSaveFlag") is True, "edited drawing is not marked for saving")
        else:
            result["tables"] = before
        result.update(ok=True, changed=changed)
    except Exception as exc:
        result["error"] = _error(exc)
        if result["mutation"]["attempted"] and "tables" not in result:
            try:
                _, result["tables"], _ = _read(document)
            except Exception as observation_error:
                result["cleanup_errors"].append(dict(stage="observe-partial-bom", error=_error(observation_error)))
    return result
