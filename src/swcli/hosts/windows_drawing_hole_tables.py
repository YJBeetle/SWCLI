"""Native hole-table calibration for a front view of a drilled rectangular plate."""
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import re

from .drawing_geometry import numbers, require
from .native_trace import native_call
from .windows import _dispatch, _error
from .windows_drawing_bom import _displayed_text, _table_dispatch
from .windows_drawing_bom_cell_edit import _indexed
from .windows_document_unit_profile import _read_snapshot
from .windows_drawing_details import _close, _same, _target
from .windows_drawings import _active, _get, _healthy

VERTEX = 2
EDGE = 1
DATUM_MARK = 1
HOLE_MARK = 2
X_DIRECTION_MARK = 4
Y_DIRECTION_MARK = 8
TOP_LEFT = 1
HOLE_FORMATS = {
    "chinese-simplified": (
        ["<FONT size=3.5>标签", "<FONT size=3.5>X 位置", "<FONT size=3.5>Y 位置", "<FONT size=3.5>大小"],
        "贯穿",
    ),
    "english": (["TAG", "X LOC", "Y LOC", "SIZE"], "THRU"),
}


def _call(obj, name, *arguments):
    return native_call("drawing-hole-table", name, lambda: getattr(obj, name)(*arguments))


def _entities(view, component, kind):
    return [_dispatch(item) for item in (_call(view, "GetVisibleEntities2", component, kind) or ())]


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


def _selection_plan(app, view, view_record, datum, x_endpoint, y_endpoint, holes):
    model = _get(view, "ReferencedDocument")
    require(model is not None, "drawing view source is unresolved")
    components = _get(view, "GetVisibleComponents") or ()
    require(len(components) == 1, "expected exactly one visible native component")
    component = _dispatch(components[0])
    require(_same(app, _get(component, "GetModelDoc2"), model),
            "visible component does not reference the drawing view model")
    transform = view_record["transform"]
    require(view_record["scale"] == [2, 1] and _close((transform[12],), (2.0,)),
            "expected the calibrated 2:1 front view")
    tx, ty = transform[9:11]
    # On the calibrated front view vertex points include the XY view origin
    # without its scale. CircleParams still reports model-space geometry.
    datum, x_endpoint, y_endpoint = [(x + tx, y + ty, z) for x, y, z in
                                    (datum, x_endpoint, y_endpoint)]
    vertices = _entities(view, component, VERTEX)
    edges = _entities(view, component, EDGE)
    origin = _unique(vertices, lambda vertex: _close(_point(vertex), datum), "datum")
    x_axis = _unique(edges, lambda edge: _axis_matches(edge, datum, x_endpoint), "X direction")
    y_axis = _unique(edges, lambda edge: _axis_matches(edge, datum, y_endpoint), "Y direction")
    hole_edges = [_unique(edges, lambda edge: _hole_matches(edge, hole), f"hole {index + 1}")
                  for index, hole in enumerate(holes)]
    return [(DATUM_MARK, origin), (X_DIRECTION_MARK, x_axis), (Y_DIRECTION_MARK, y_axis),
            *((HOLE_MARK, edge) for edge in hole_edges)]


def _select(app, document, view, plan):
    manager = _get(document, "SelectionManager")
    for index, (mark, entity) in enumerate(plan):
        data = _get(manager, "CreateSelectData")
        data.Mark = mark
        data.View = view
        require(_call(entity, "Select4", bool(index), data) is True, f"selection failed for mark {mark}")
    for mark in dict.fromkeys(mark for mark, _ in plan):
        expected = [entity for selected_mark, entity in plan if selected_mark == mark]
        require(_call(manager, "GetSelectedObjectCount2", mark) == len(expected),
                f"selection count differs for mark {mark}")
        for index, entity in enumerate(expected, 1):
            require(_same(app, _call(manager, "GetSelectedObject6", index, mark), entity),
                    f"selection entity differs for mark {mark}, index {index}")
            require(_same(app, _call(manager, "GetSelectedObjectsDrawingView2", index, mark), view),
                    f"selection view differs for mark {mark}, index {index}")
    require(_call(manager, "GetSelectedObjectCount2", -1) == len(plan),
            "selection contains an unexpected entity")


def _snapshot(annotation, result):
    hole_table = _get(annotation, "HoleTable")
    feature = _get(hole_table, "GetFeature")
    require(feature is not None, "hole table feature unavailable")
    table = _table_dispatch(annotation)
    rows, columns = (_get(table, field) for field in ("RowCount", "ColumnCount"))
    require(type(rows) is int and 2 <= rows <= 16 and columns == 4,
            "expected an unsplit four-column hole table")
    result.update(feature=_get(feature, "Name"), rows=_displayed_text(table, rows, columns))
    result["raw_rows"] = [[_indexed(table, "Text2", row, column, True) for column in range(columns)]
                          for row in range(rows)]
    result["location_use_document_precision"] = _get(hole_table, "GetHoleLocationUseDocPrecision")
    result["location_precision"] = _get(hole_table, "GetHoleLocationPrecision")


def _inch_precision(profile):
    values = profile["values"]
    units = profile["native_units"]
    require(values["linear.unit"]["value"] == "inch" and units["length_unit"] == 3
            and units["round_to_fraction"] == 0, "expected native decimal-inch drawing units")
    document_precision = values["linear.precision"]["value"]
    require(type(document_precision) is int and document_precision == 2
            and units["significant_digits"] == document_precision,
            "native drawing length precision must be two decimals")
    return Decimal(".01")


def _hole_rows(table, datum, holes, profile, *, language="chinese-simplified"):
    quantum = _inch_precision(profile)
    using_doc, precision = table["location_use_document_precision"], table["location_precision"]
    require(type(using_doc) is bool and (using_doc or type(precision) is int and precision == 2),
            "unproven two-place hole location precision")
    expected = [((x - datum[0]) * 1000, (y - datum[1]) * 1000, radius * 2000)
                for x, y, _, radius in holes]
    remaining = list(expected)
    matched = {}
    require(language in HOLE_FORMATS, "unsupported hole table language")
    header, through = HOLE_FORMATS[language]
    require(table["rows"][0] == header, "unexpected calibrated hole table header")
    for tag, x, y, size in table["rows"][1:]:
        require(re.fullmatch(r"[A-Z][1-9][0-9]*", tag) is not None, f"invalid hole tag: {tag!r}")
        size_match = re.fullmatch(rf"<MOD-DIAM>([0-9]+\.[0-9]{{2}}) {re.escape(through)}", size)
        require(size_match is not None, f"unexpected diameter cell for {tag}: {size!r}")
        require(all(re.fullmatch(r"-?[0-9]+\.[0-9]{2}", value) for value in (x, y)),
                f"unexpected location display for {tag}: {(x, y)!r}")
        displayed = (Decimal(x), Decimal(y), Decimal(size_match[1]))
        candidates = [item for item in remaining if displayed == tuple(
            (Decimal(str(value)) / Decimal("25.4")).quantize(quantum, rounding=ROUND_HALF_UP)
            for value in item)]
        require(len(candidates) == 1 and tag not in matched,
                f"row {tag} must match one selected hole geometry at the witnessed display precision")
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
            table = {}
            _snapshot(annotation, table)
            if table["feature"] == feature:
                table["holes_by_tag"] = _hole_rows(table, datum, holes, _read_snapshot(document, 3))
                return table
        annotation = _get(annotation, "GetNext")
    raise RuntimeError("persisted hole table not found on the selected view")



def insert_plate_hole_table(*, app, document, target, datum, x_endpoint, y_endpoint, holes,
                            template, position, language="chinese-simplified"):
    """Calibrate insertion on an owned drawing copy and retain partial mutation receipts."""
    result = dict(ok=False, mutation=dict(attempted=False, table_returned=False), cleanup_errors=[])
    selection_started = False
    try:
        _active(app, document)
        require(_get(document, "IsOpenedReadOnly") is False
                and _get(document, "IsOpenedViewOnly") is False
                and _get(document, "GetEditSheet") is True,
                "drawing must be writable in sheet mode")
        _, view, view_record = _target(document, result, **target)
        manager = _get(document, "SelectionManager")
        require(_call(manager, "GetSelectedObjectCount2", -1) == 0, "selection must be empty")
        path = Path(template)
        require(path.is_absolute() and path.suffix.lower() == ".sldholtbt"
                and path.is_file() and path.stat().st_size > 0, "explicit hole table template required")
        x, y = position
        width, height = result["sheet"]["properties"][5:7]
        require(0 < x < width and 0 < y < height, "hole table position must be inside the sheet")
        result["drawing_units"] = _read_snapshot(document, 3)
        _inch_precision(result["drawing_units"])
        plan = _selection_plan(app, view, view_record, datum, x_endpoint, y_endpoint, holes)
        selection_started = True
        _select(app, document, view, plan)
        result["selection_marks"] = [mark for mark, _ in plan]
        result["mutation"]["attempted"] = True
        annotation = _call(view, "InsertHoleTable2", False, x, y, TOP_LEFT, "A", str(path))
        result["mutation"]["table_returned"] = annotation is not None
        require(annotation is not None, "InsertHoleTable2 returned null")
        table = result["table"] = {}
        _snapshot(annotation, table)
        require(_read_snapshot(document, 3) == result["drawing_units"], "insertion changed drawing units")
        table["holes_by_tag"] = _hole_rows(table, datum, holes, result["drawing_units"], language=language)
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
