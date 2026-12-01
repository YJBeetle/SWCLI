"""Native calibration for one sheet revision block and its description cells."""
from copy import deepcopy
from pathlib import Path

from .drawing_geometry import require
from .native_trace import native_call
from .windows import _error
from .windows_drawing_bom import _displayed_text, _table_dispatch
from .windows_drawing_bom_cell_edit import _indexed, _witness
from .windows_drawings import _active, _get, _sheet

DESCRIPTION = 303
TOP_RIGHT = 2
CIRCLE_SYMBOL = 1


def _call(owner, member, *args):
    return native_call("drawing-revision-table", member, lambda: getattr(owner, member)(*args))


def _target(document, sheet_name):
    require(_get(document, "GetType") == 3, "target must be a drawing")
    sheet, paper = _sheet(document)
    require(paper["name"] == sheet_name, "current drawing sheet differs from requested sheet")
    return sheet, paper


def _snapshot(annotation):
    table = _table_dispatch(annotation)
    rows, columns = (_get(table, field) for field in ("RowCount", "ColumnCount"))
    require(type(rows) is int and type(columns) is int and 1 <= rows <= 16 and 1 <= columns <= 12,
            "revision table exceeds calibration bounds")
    revisions = []
    for row in range(rows):
        key = _call(annotation, "GetIdForRowNumber", row)
        if type(key) is int and key > 0:
            require(_call(annotation, "GetRowNumberForId", key) == row, "revision ID/row binding is inconsistent")
            revisions.append(dict(id=key, row=row, revision=_call(annotation, "GetRevisionForId", key)))
    return table, dict(
        columns=[_call(table, "GetColumnType", index) for index in range(columns)],
        rows=_displayed_text(table, rows, columns), revisions=revisions,
    )


def read_revision_table(document, sheet_name):
    sheet, _ = _target(document, sheet_name)
    annotation = _get(sheet, "RevisionTable")
    require(annotation is not None, "sheet has no revision table")
    return _snapshot(annotation)[1]


def _description(snapshot, revision):
    rows = [row for row in snapshot["revisions"] if row["revision"] == revision]
    columns = [index for index, kind in enumerate(snapshot["columns"]) if kind == DESCRIPTION]
    require(len(rows) == len(columns) == 1, "revision and description must each resolve exactly once")
    return rows[0]["row"], columns[0]


def _writable(app, document):
    _active(app, document)
    require(_get(document, "IsOpenedReadOnly") is False
            and _get(document, "IsOpenedViewOnly") is False
            and _get(document, "GetEditSheet") is True, "drawing must be writable in sheet mode")


def insert_revision_table(*, app, document, sheet_name, template, position, initial_revision):
    result = dict(ok=False, mutation=dict(table_attempted=False, row_attempted=False))
    try:
        _writable(app, document)
        sheet, paper = _target(document, sheet_name)
        require(_get(sheet, "RevisionTable") is None, "sheet already has a revision table")
        path = Path(template)
        require(path.is_absolute() and path.suffix.casefold() == ".sldrevtbt"
                and path.is_file() and path.stat().st_size > 0, "explicit revision block template required")
        x, y = position
        width, height = paper["properties"][5:7]
        require(0 < x < width and 0 < y < height, "revision table position must be on the sheet")
        result["mutation"]["table_attempted"] = True
        annotation = _call(sheet, "InsertRevisionTable2", False, x, y, TOP_RIGHT,
                           str(path), CIRCLE_SYMBOL, False)
        require(annotation is not None, "InsertRevisionTable2 returned no annotation")
        result["mutation"]["row_attempted"] = True
        key = _call(annotation, "AddRevision", initial_revision)
        require(type(key) is int and key > 0, "AddRevision returned an invalid ID")
        observed = result["table"] = read_revision_table(document, sheet_name)
        require(len(observed["revisions"]) == 1
                and observed["revisions"][0]["id"] == key
                and observed["revisions"][0]["revision"] == initial_revision, "inserted revision differs")
        _description(observed, initial_revision)
        require(_get(document, "GetSaveFlag") is True, "revision table did not dirty drawing")
        result["ok"] = True
    except Exception as error:
        result["error"] = _error(error)
    return result


def edit_revision_description(*, app, document, sheet_name, revision, expected, replacement):
    result = dict(ok=False, mutation=dict(attempted=False, may_have_changed=False))
    try:
        _writable(app, document)
        require(type(expected) is str and len(expected) <= 128
                and 0 < len(replacement) <= 128 and replacement.isprintable()
                and not any(char in replacement for char in '$<>"'), "replacement must be short literal text")
        sheet, _ = _target(document, sheet_name)
        annotation = _get(sheet, "RevisionTable")
        require(annotation is not None, "sheet has no revision table")
        table, before = _snapshot(annotation)
        row, column = _description(before, revision)
        witness = _witness(table, row, column)
        require(witness.editable is True and witness.merged is False
                and witness.row_hidden is False and witness.column_hidden is False,
                "description cell must be visible, editable and unmerged")
        require(witness.raw_text == expected and before["rows"][row][column] == expected,
                "stale description value")
        result.update(table=before, changed=expected != replacement)
        if result["changed"]:
            result["mutation"] = dict(attempted=True, may_have_changed=True)
            _indexed(table, "Text2", row, column, True, replacement=replacement)
            after_table, after = _snapshot(_get(sheet, "RevisionTable"))
            result["table"] = after
            desired = deepcopy(before)
            desired["rows"][row][column] = replacement
            require(after == desired and _indexed(after_table, "Text2", row, column, True) == replacement,
                    "description did not round trip or another table value changed")
            if _get(document, "GetSaveFlag") is False:
                result["save_flag_attempted"] = True
                _call(document, "SetSaveFlag")
                marked_table, marked = _snapshot(_get(sheet, "RevisionTable"))
                require(marked == desired and _indexed(marked_table, "Text2", row, column, True) == replacement,
                        "description did not survive setting the drawing save flag")
            require(_get(document, "GetSaveFlag") is True, "revision description did not dirty drawing")
        result["ok"] = True
    except Exception as error:
        result["error"] = _error(error)
    return result
