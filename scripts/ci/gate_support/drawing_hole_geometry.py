"""Geometry and native table helpers from the local d0f7033 CAD probe."""
from decimal import Decimal

from swcli.hosts.drawing_geometry import numbers, require
from swcli.hosts.native_trace import native_call
from swcli.hosts.windows import _dispatch
from swcli.hosts.windows_drawing_bom import _displayed_text, _table_dispatch
from swcli.hosts.windows_drawing_bom_cell_edit import _indexed
from swcli.hosts.windows_drawing_details import _close, _same
from swcli.hosts.windows_drawings import _get


VERTEX = 2
EDGE = 1
DATUM_MARK = 1
HOLE_MARK = 2
X_DIRECTION_MARK = 4
Y_DIRECTION_MARK = 8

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
