"""One derived view of an explicitly identified standard front view."""
import math
import ntpath

from .drawing_geometry import numbers, require, standard_layout
from .native_trace import native_call
from .windows import _dispatch, _error
from .windows_drawings import _active, _get, _healthy, _observe, _source

STANDARD_DETAIL_STYLE = 0
CIRCULAR_DETAIL = 1
SECTION_VIEW_TYPE = 2
SECTION_NOT_ALIGNED = 1
DETAIL_VIEW_TYPE = 3
STANDARD_VIEW_TYPE = 6
NAMED_VIEW_TYPE = 7
TOLERANCE_M = 1e-6
PLACEMENT_TOLERANCE_M = 0.0002
FRONT_ROTATION = (1, 0, 0, 0, 1, 0, 0, 0, 1)


def _call(obj, name, *args):
    return native_call("drawing-detail", name, lambda: getattr(obj, name)(*args))


def _same(app, left, right):
    return left is not None and right is not None and _call(app, "IsSame", left, right) == 1


def _require_sheet_sketch(app, document, manager):
    active = _get(manager, "ActiveSketch")
    if active is None:
        return
    # While the sheet is active, SOLIDWORKS can expose its own drawing sketch.
    sheet_view = _get(document, "GetFirstView")
    require(_get(sheet_view, "Type") == 1
            and _same(app, active, _get(sheet_view, "GetSketch")),
            "active sketch does not match the current drawing sheet sketch")


def _path(path):
    return ntpath.normcase(ntpath.normpath(path))


def _close(actual, expected, tolerance=TOLERANCE_M):
    return all(math.isclose(a, b, rel_tol=0, abs_tol=tolerance)
               for a, b in zip(actual, expected))


def _circle(segment):
    point = _get(segment, "GetCenterPoint2")
    return list(numbers([_get(point, axis) for axis in ("X", "Y", "Z")]
                        + [_get(segment, "GetRadius")], 4, "detail circle"))


def _target(document, result, *, sheet, parent_view, source_path, configuration):
    require(_get(document, "GetType") == 3, "target must be a drawing")
    handles = _observe(document, result)
    require(result["sheet"]["name"] == sheet, "sheet name mismatch")
    parents = [(handle, view) for handle, view in zip(handles, result["views"])
               if view["name"] == parent_view]
    require(len(parents) == 1, "parent view name must resolve exactly once")
    parent, record = parents[0]
    require(_path(record["path"]) == _path(source_path) and record["configuration"] == configuration,
            "parent model path/configuration mismatch")
    native_type = _get(parent, "Type")
    require(type(native_type) is int, f"parent IView.Type must be an integer, got {native_type!r}")
    result["parent_native_type"] = native_type
    require(native_type in (STANDARD_VIEW_TYPE, NAMED_VIEW_TYPE),
            f"parent must be a standard or named model view (IView.Type={native_type})")
    require(_get(parent, "GetBaseView") is None, "parent front view must not be derived")
    require(_close(record["transform"][:9], FRONT_ROTATION),
            "parent must have standard front orientation")
    return handles, parent, record


def _detail(app, handles, parent, result, label, source_path, configuration):
    matches = []
    for handle, record in zip(handles, result["views"]):
        if _get(handle, "Type") != DETAIL_VIEW_TYPE:
            continue
        circle = _get(handle, "GetDetail")
        if (circle is not None and _same(app, _get(circle, "GetView"), parent)
                and _get(circle, "GetLabel") == label):
            matches.append((handle, record, circle))
    require(len(matches) == 1, "detail label must resolve exactly once on the parent")
    handle, record, circle = matches[0]
    require(_same(app, _get(circle, "GetDetailView"), handle), "detail circle reverse binding mismatch")
    require(_path(record["path"]) == _path(source_path) and record["configuration"] == configuration,
            "detail model path/configuration mismatch")
    require(_get(circle, "GetDisplay") == CIRCULAR_DETAIL, "detail must use a circular display")
    profile = list(_get(circle, "GetProfileItems"))
    require(len(profile) == 1, "expected one detail profile segment")
    x, y, z, radius = _circle(_dispatch(profile[0]))
    require(abs(z) <= TOLERANCE_M and radius > 0, "invalid detail profile")
    result["detail"] = dict(view=record, label=label, parent_view=_get(parent, "GetName2"),
                            parent_sketch_circle_m=[x, y, radius])



def drawing_detail_label_set_windows(*, app, document, sheet, parent_view, source_path,
                                     configuration, label, replacement):
    result = dict(ok=False, action="drawing.detail-label-set", cleanup_errors=[], verified=False,
                  mutation=dict(attempted=False, may_have_changed=False))
    target = dict(sheet=sheet, parent_view=parent_view, source_path=source_path,
                  configuration=configuration)
    try:
        _active(app, document)
        require(_get(document, "IsOpenedReadOnly") is False
                and _get(document, "IsOpenedViewOnly") is False
                and _get(document, "GetEditSheet") is True, "drawing must be writable in sheet mode")
        require(_get(document, "ActiveDrawingView") is None, "finish active drawing view editing")
        handles, parent, _ = _target(document, result, **target)
        _detail(app, handles, parent, result, label, source_path, configuration)
        before = result["detail"]
        result["previous_label"] = label
        if label != replacement:
            labels = [_get(_get(view, "GetDetail"), "GetLabel") for view in handles
                      if _get(view, "Type") == DETAIL_VIEW_TYPE]
            require(replacement not in labels, "replacement detail label already exists on the sheet")
            handle = handles[result["views"].index(before["view"])]
            circle = _get(handle, "GetDetail")
            result["mutation"] = dict(attempted=True, may_have_changed=True)
            status = _call(circle, "SetLabel", replacement)
            require(status is not False, "native detail label setter returned false")
            require(_get(document, "EditRebuild3") is True, "detail label rebuild failed")
            handles, parent, _ = _target(document, result, **target)
            _detail(app, handles, parent, result, replacement, source_path, configuration)
            after = result["detail"]
            current = handles[result["views"].index(after["view"])]
            require(_same(app, current, handle), "replacement label resolved to a different view")
            require(_close(after["parent_sketch_circle_m"], before["parent_sketch_circle_m"]),
                    "detail profile changed during label edit")
            for key in ("position", "scale", "transform"):
                require(_close(after["view"][key], before["view"][key]),
                        f"detail {key} changed during label edit")
            _healthy(document)
            require(_get(document, "GetSaveFlag") is True, "label change did not dirty drawing")
        result.update(ok=True, verified=True)
    except Exception as error:
        result["error"] = _error(error)
        if result["mutation"]["attempted"]:
            result.pop("detail", None)
            try:
                handles, parent, _ = _target(document, result, **target)
                _detail(app, handles, parent, result, replacement, source_path, configuration)
            except Exception as observed_error:
                result["cleanup_errors"].append(dict(stage="observe-detail-label",
                                                     error=str(observed_error)))
    return result


def _section(app, handles, parent, result, label, source_path, configuration):
    matches = []
    for handle, record in zip(handles, result["views"]):
        if _get(handle, "Type") != SECTION_VIEW_TYPE:
            continue
        section = _get(handle, "GetSection")
        if (section is not None and _same(app, _get(section, "GetView"), parent)
                and _get(section, "GetLabel") == label):
            matches.append((handle, record, section))
    require(len(matches) == 1, "section label must resolve exactly once on the parent")
    handle, record, section = matches[0]
    require(_same(app, _get(section, "GetSectionView"), handle), "section reverse binding mismatch")
    require(_path(record["path"]) == _path(source_path) and record["configuration"] == configuration,
            "section model path/configuration mismatch")
    require(_get(section, "GetPartialSection") is False, "expected a full section cut")
    # IView.GetSectionLineInfo2 starts with the section count, layer, segment
    # count and line type, followed by the two XYZ vertices of each segment.
    raw = _get(section, "GetLineInfo")
    info = _get(parent, "GetSectionLineInfo2")
    for values, field in ((raw, "section_line_data"), (info, "parent_view_line_data")):
        require(isinstance(values, (list, tuple)) and 0 < len(values) <= 64,
                f"unexpected {field} length or type: {values!r}")
        result.setdefault("native_section_line_observation", {})[field] = list(
            numbers(values, len(values), field))
    require(isinstance(info, (list, tuple)) and len(info) >= 10,
            "native section line info is missing or incomplete")
    require(info[0] == 1 and info[2] == 1,
            f"expected one native section line and segment, got header {info[:4]!r}")
    vertices = list(numbers(info[4:10], 6, "section line vertices"))
    require(_close((vertices[0], vertices[2]), (vertices[3], vertices[5]))
            and abs(vertices[1] - vertices[4]) > TOLERANCE_M,
            f"native section line must be vertical and nondegenerate: {vertices!r}")
    result["section"] = dict(view=record, label=label, parent_view=_get(parent, "GetName2"),
                             native_line_vertices=vertices)


def _create_section(app, document, manager, line, position, label):
    start_y, end_y = line
    segment = _call(manager, "CreateLine", 0.0, start_y, 0.0, 0.0, end_y, 0.0)
    require(segment is not None, "CreateLine returned null")
    for member, y in (("GetStartPoint2", start_y), ("GetEndPoint2", end_y)):
        point = _get(segment, member)
        actual = numbers([_get(point, axis) for axis in ("X", "Y", "Z")], 3, "section input point")
        require(_close(actual, (0, y, 0)), "native input line differs from requested section line")
    selection = _get(document, "SelectionManager")
    data = _get(selection, "CreateSelectData")
    require(data is not None and _call(segment, "Select4", False, data) is True,
            "failed to select the native section line")
    require(_call(selection, "GetSelectedObjectCount2", -1) == 1
            and _same(app, _call(selection, "GetSelectedObject6", 1, -1), segment),
            "selection must contain only the new section line")
    px, py = position
    section = _call(document, "CreateSectionViewAt5", px, py, 0.0, label, SECTION_NOT_ALIGNED, None, 0.0)
    require(section is not None, "CreateSectionViewAt5 returned null")
    return section


def drawing_detail_windows(*, app, document, sheet, parent_view, source_path, configuration,
                           label, parent_sketch_circle_mm=None, position_mm=None,
                           section=False, parent_sketch_line_y_mm=None):
    create = position_mm is not None
    kind = "section" if section else "detail"
    action = f"drawing.{kind}" + ("-create" if create else "")
    result = dict(ok=False, action=action, cleanup_errors=[],
                  mutation=dict(attempted=False, may_have_changed=False), verified=False)
    activated = False
    source = before_source = None
    try:
        target = dict(sheet=sheet, parent_view=parent_view, source_path=source_path,
                      configuration=configuration)
        handles, parent, record = _target(document, result, **target)
        if create:
            _active(app, document)
            require(_get(document, "IsOpenedReadOnly") is False
                    and _get(document, "IsOpenedViewOnly") is False
                    and _get(document, "GetEditSheet") is True, "drawing must be writable in sheet mode")
            require(_get(document, "ActiveDrawingView") is None, "finish active drawing view editing")
            require(_call(_get(document, "SelectionManager"), "GetSelectedObjectCount2", -1) == 0,
                    "drawing selection must be empty")
            manager = _get(document, "SketchManager")
            _require_sheet_sketch(app, document, manager)
            standard_layout(result, result["sheet"]["projection"])
            source = _get(parent, "ReferencedDocument")
            require(source is not None, "parent model must be resolved")
            before_source = _source(source)
            require(_path(before_source["path"]) == _path(source_path)
                    and before_source["configuration"] == configuration
                    and not before_source["modified"] and before_source["needs_rebuild"] == 0,
                    "parent source must be saved, clean and in the requested configuration")
            px, py = (value / 1000 for value in position_mm)
            width, height = result["sheet"]["properties"][5:7]
            if section:
                require(before_source["type"] == 1, "section candidate requires a part source")
                line = [value / 1000 for value in parent_sketch_line_y_mm]
                left, bottom, right, top = record["outline"]
                tx, ty = record["transform"][9:11]
                scale = record["transform"][12]
                require(left < tx < right and 0 < ty + scale * line[0] < bottom
                        and top < ty + scale * line[1] < height,
                        "vertical cut must cross the front outline with both ends on the sheet")
                require(0 < px < width and 0 < py < height, "section placement must be on the sheet")
            else:
                x, y, radius = (value / 1000 for value in parent_sketch_circle_mm)
                require(radius < px < width - radius and radius < py < height - radius,
                        "detail placement must fit within the sheet")
            previous_names = {view["name"] for view in result["views"]}
            activated = True
            require(_call(document, "ActivateView", record["name"]) is True
                    and _same(app, _get(document, "ActiveDrawingView"), parent),
                    "failed to activate the requested parent")
            result["mutation"] = dict(attempted=True, may_have_changed=True)
            if section:
                inserted = _create_section(app, document, manager, line, (px, py), label)
            else:
                segment = _call(manager, "CreateCircle", x, y, 0.0, x + radius, y, 0.0)
                require(segment is not None and _close(_circle(segment), (x, y, 0, radius)),
                        "native input circle differs from requested profile")
                inserted = _call(document, "CreateDetailViewAt4", px, py, 0.0, STANDARD_DETAIL_STYLE,
                                 1.0, 1.0, label, CIRCULAR_DETAIL, True, True, False, 5)
                require(inserted is not None, "CreateDetailViewAt4 returned null")
            require(_get(document, "EditRebuild3") is True, f"{kind} rebuild failed")
            handles, parent, _ = _target(document, result, **target)
            require(len(handles) == 4 and previous_names < {view["name"] for view in result["views"]},
                    f"expected exactly one new {kind} view")
        observe = _section if section else _detail
        observe(app, handles, parent, result, label, source_path, configuration)
        if create:
            evidence = result[kind]
            view = evidence["view"]
            require(view["name"] not in previous_names and view["name"] == _get(inserted, "GetName2"),
                    f"observed {kind} differs from the inserted view")
            if section:
                start_x, start_y, _, end_x, end_y, _ = evidence["native_line_vertices"]
                observed = (start_x, end_x, *sorted((start_y, end_y)))
                require(_close(observed, (0, 0, *line))
                        or _close(observed, (tx, tx, *(ty + scale * y for y in line)),
                                  PLACEMENT_TOLERANCE_M),
                        f"native section line does not match the input cut: {observed!r}")
                rotation = view["transform"][:9]
                require(abs(rotation[0]) <= TOLERANCE_M
                        and _close((abs(rotation[2]), abs(rotation[4]), abs(rotation[6])), (1, 1, 1)),
                        "vertical cut must produce a side-facing section")
                left, bottom, right, top = view["outline"]
                center = ((left + right) / 2, (bottom + top) / 2)
                require(_close(center, (px, py), PLACEMENT_TOLERANCE_M),
                        f"section outline center {center!r} differs from sheet placement {(px, py)!r}")
            else:
                require(_close(evidence["parent_sketch_circle_m"], (x, y, radius)),
                        "detail profile mismatch")
                transform = view["transform"]
                require(view["scale"] == [1, 1] and _close(transform[:9], FRONT_ROTATION)
                        and _close((transform[12],), (1,)), "detail must be a 1:1 front view")
                # In this 1:1 front frame the circle center is offset from the
                # SOLIDWORKS view origin by its model-space X/Y coordinates.
                center = (transform[9] + x, transform[10] + y)
                require(_close(center, (px, py), PLACEMENT_TOLERANCE_M),
                        f"detail center {center!r} differs from sheet placement {(px, py)!r}")
            left, bottom, right, top = view["outline"]
            require(0 <= left < right <= width and 0 <= bottom < top <= height,
                    f"{kind} outline outside sheet")
            for other in result["views"]:
                if other is view:
                    continue
                a, b, c, d = other["outline"]
                require(right <= a or left >= c or top <= b or bottom >= d,
                        f"{kind} outline overlaps an existing view")
            _healthy(document)
            require(_get(document, "GetSaveFlag") is True, f"{kind} insertion did not dirty drawing")
        result["ok"] = True
    except Exception as error:
        result["error"] = _error(error)
    finally:
        if activated:
            for method, args in (("ClearSelection2", (True,)), ("ActivateSheet", (sheet,))):
                try:
                    status = _call(document, method, *args)
                    if method == "ActivateSheet":
                        require(status is True and _get(document, "ActiveDrawingView") is None,
                                "failed to restore sheet")
                    else:
                        require(_call(_get(document, "SelectionManager"), "GetSelectedObjectCount2", -1) == 0,
                                "failed to clear drawing selection")
                except Exception as error:
                    result["cleanup_errors"].append(dict(stage=method, error=str(error)))
            if result["cleanup_errors"]:
                result["ok"] = False
                result.setdefault("error", _error(RuntimeError("failed to restore drawing context")))
        if before_source is not None:
            try:
                require(_source(source) == before_source, f"{kind} creation changed the parent source")
            except Exception as error:
                result["ok"] = False
                result.setdefault("error", _error(error))
        if result["mutation"]["attempted"] and not result["ok"]:
            try:
                _observe(document, result)
            except Exception as error:
                result["cleanup_errors"].append(dict(stage="observe-partial-drawing", error=str(error)))
        result["verified"] = result["ok"]
    return result
