"""Native hole-table calibration for a front view of a drilled rectangular plate."""
from pathlib import Path
import re

from .drawing_geometry import numbers, require
from .native_trace import native_call
from .windows import _dispatch, _error
from .windows_drawing_bom import _displayed_text, _table_dispatch
from .windows_drawing_details import _close, _target
from .windows_drawings import _active, _get, _healthy

VERTEX = 2
EDGE = 1
DATUM_MARK = 1
HOLE_MARK = 2
X_DIRECTION_MARK = 4
Y_DIRECTION_MARK = 8
TOP_LEFT = 1


def _call(obj, name, *arguments):
    return native_call("drawing-hole-table", name, lambda: getattr(obj, name)(*arguments))


def _entities(view, kind):
    require(_get(view, "ReferencedDocument") is not None, "drawing view source is unresolved")
    return [_dispatch(item) for item in (_call(view, "GetVisibleEntities2", None, kind) or ())]


def _point(vertex):
    return numbers(_get(vertex, "GetPoint"), 3, "model vertex")


def _unique(handles, matches, purpose):
    candidates = [handle for handle in handles if matches(handle)]
    require(len(candidates) == 1, f"{purpose} must identify exactly one visible entity")
    return candidates[0]


def _axis_matches(edge, origin, endpoint):
    start, end = (_get(edge, key) for key in ("GetStartVertex", "GetEndVertex"))
    return start is not None and end is not None and (
        (_close(_point(start), origin) and _close(_point(end), endpoint))
        or (_close(_point(end), origin) and _close(_point(start), endpoint))
    )


def _hole_matches(edge, expected):
    curve = _get(edge, "GetCurve")
    if not _get(curve, "IsCircle"):
        return False
    x, y, z, nx, ny, nz, radius = numbers(_get(curve, "CircleParams"), 7, "hole edge circle")
    return _close((x, y, z, radius), expected) and _close((nx, ny, abs(nz)), (0, 0, 1))


def _selection_plan(view, datum, x_endpoint, y_endpoint, holes):
    vertices = _entities(view, VERTEX)
    edges = _entities(view, EDGE)
    origin = _unique(vertices, lambda vertex: _close(_point(vertex), datum), "datum")
    x_axis = _unique(edges, lambda edge: _axis_matches(edge, datum, x_endpoint), "X direction")
    y_axis = _unique(edges, lambda edge: _axis_matches(edge, datum, y_endpoint), "Y direction")
    hole_edges = [_unique(edges, lambda edge: _hole_matches(edge, hole), f"hole {index + 1}")
                  for index, hole in enumerate(holes)]
    return [(DATUM_MARK, origin), (X_DIRECTION_MARK, x_axis), (Y_DIRECTION_MARK, y_axis),
            *((HOLE_MARK, edge) for edge in hole_edges)]


def _select(document, view, plan):
    manager = _get(document, "SelectionManager")
    for index, (mark, entity) in enumerate(plan):
        data = _get(manager, "CreateSelectData")
        data.Mark = mark
        data.View = view
        require(_call(entity, "Select4", bool(index), data) is True, f"selection failed for mark {mark}")
    for mark in {mark for mark, _ in plan}:
        require(_call(manager, "GetSelectedObjectCount2", mark) == sum(m == mark for m, _ in plan),
                f"selection count differs for mark {mark}")


def _snapshot(annotation):
    feature = _get(_get(annotation, "HoleTable"), "GetFeature")
    require(feature is not None, "hole table feature unavailable")
    table = _table_dispatch(annotation)
    rows, columns = (_get(table, field) for field in ("RowCount", "ColumnCount"))
    require(type(rows) is int and 2 <= rows <= 16 and columns == 4,
            "expected an unsplit four-column hole table")
    return dict(feature=_get(feature, "Name"), rows=_displayed_text(table, rows, columns))



def _hole_rows(table, datum, holes):
    expected = [((x - datum[0]) * 1000, (y - datum[1]) * 1000, radius * 2000)
                for x, y, _, radius in holes]
    remaining = list(expected)
    matched = {}
    for tag, x, y, size in table["rows"]:
        if re.fullmatch(r"A[1-9][0-9]*", tag.strip()) is None:
            continue
        size_match = re.fullmatch(r"\s*[Øø⌀Φφ]?\s*([0-9]+(?:[.,][0-9]+)?)\s*(?:mm)?\s*", size)
        require(size_match is not None, f"unexpected diameter cell for {tag}: {size!r}")
        point = tuple(float(value.strip().replace(",", ".")) for value in (x, y, size_match[1]))
        candidates = [item for item in remaining if _close(item, point, tolerance=.02)]
        require(len(candidates) == 1 and tag not in matched,
                f"row {tag} must match one selected hole geometry")
        matched[tag] = candidates[0]
        remaining.remove(candidates[0])
    require(not remaining and len(matched) == len(expected), "missing selected hole rows")
    return matched


def observe_plate_hole_table(document, *, target, datum, holes, feature):
    """Locate the persisted hole table by its native feature name on the target view."""
    result = {}
    _, view, _ = _target(document, result, **target)
    annotation = _get(view, "GetFirstTableAnnotation")
    for _ in range(32):
        if annotation is None:
            break
        if _get(annotation, "Type") == 1:  # swTableAnnotation_HoleChart
            table = _snapshot(annotation)
            if table["feature"] == feature:
                table["holes_by_tag"] = _hole_rows(table, datum, holes)
                return table
        annotation = _get(annotation, "GetNext")
    raise RuntimeError("persisted hole table not found on the selected view")



def insert_plate_hole_table(*, app, document, target, datum, x_endpoint, y_endpoint, holes,
                            template, position):
    """Calibrate insertion on an owned drawing copy and retain partial mutation receipts."""
    result = dict(ok=False, mutation=dict(attempted=False, table_returned=False), cleanup_errors=[])
    selection_started = False
    try:
        _active(app, document)
        require(_get(document, "IsOpenedReadOnly") is False
                and _get(document, "IsOpenedViewOnly") is False
                and _get(document, "GetEditSheet") is True,
                "drawing must be writable in sheet mode")
        _, view, _ = _target(document, result, **target)
        manager = _get(document, "SelectionManager")
        require(_call(manager, "GetSelectedObjectCount2", -1) == 0, "selection must be empty")
        path = Path(template)
        require(path.is_absolute() and path.suffix.lower() == ".sldholtbt"
                and path.is_file() and path.stat().st_size > 0, "explicit hole table template required")
        x, y = position
        width, height = result["sheet"]["properties"][5:7]
        require(0 < x < width and 0 < y < height, "hole table position must be inside the sheet")
        plan = _selection_plan(view, datum, x_endpoint, y_endpoint, holes)
        selection_started = True
        _select(document, view, plan)
        result["mutation"]["attempted"] = True
        annotation = _call(view, "InsertHoleTable2", False, x, y, TOP_LEFT, "A", str(path))
        result["mutation"]["table_returned"] = annotation is not None
        require(annotation is not None, "InsertHoleTable2 returned null")
        result["table"] = _snapshot(annotation)
        result["table"]["holes_by_tag"] = _hole_rows(result["table"], datum, holes)
        _healthy(document)
        require(_get(document, "GetSaveFlag") is True, "insertion did not dirty the drawing")
        result["ok"] = True
    except Exception as error:
        result["error"] = _error(error)
    finally:
        if selection_started:
            try:
                _call(document, "ClearSelection2", True)
                require(_call(manager, "GetSelectedObjectCount2", -1) == 0, "selection cleanup failed")
            except Exception as error:
                result["cleanup_errors"].append(_error(error))
                result["ok"] = False
    return result
