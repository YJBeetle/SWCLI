"""Construct and verify a fresh 2D sketch of analytic lines and arcs."""

import math

from ..contour_geometry import TOLERANCE_MM, match_contour_segments, match_holes, validate_public_contour
from .native_trace import native_call
from .windows import _com_value, _dispatch, _error
from .windows_feature_inspection import _same
from .windows_sketches import _create_profile_sketch_windows_with_handle, _create_without_inference


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _mm(value):
    _require(type(value) in (int, float) and math.isfinite(value), "invalid native measurement")
    return value * 1000.0


def _point(segment, member):
    point = _com_value(segment, member)
    x, y, z = (_mm(_com_value(point, axis)) for axis in "XYZ")
    _require(abs(z) <= TOLERANCE_MM, "native point outside sketch plane")
    return [x, y]


def _read_contour_rows(sketch, expected_count):
    """Keep handles parallel to raw rows and circles from one native enumeration."""
    _require(_com_value(sketch, "Is3D") is False, "not a 2D sketch")
    raw = _com_value(sketch, "GetSketchSegments")
    _require(isinstance(raw, (list, tuple)) and len(raw) == expected_count, "wrong segment count")
    rows, circles = [], []
    row_handles, circle_handles = [], []
    for item in raw:
        _require(item is not None, "missing native sketch segment")
        segment = _dispatch(item)
        kind = _com_value(segment, "GetType")
        _require(type(kind) is int and kind in (0, 1)
                 and _com_value(segment, "ConstructionGeometry") is False,
                 "expected nonconstruction line or arc")
        if kind:
            circle = _com_value(segment, "IsCircle")
            _require(type(circle) in (int, bool) and circle in (0, 1), "invalid circle flag")
            if circle:
                circles.append(dict(center_mm=_point(segment, "GetCenterPoint2"),
                                    radius_mm=_mm(_com_value(segment, "GetRadius"))))
                circle_handles.append(segment)
                continue
        start, end = (_point(segment, member) for member in ("GetStartPoint2", "GetEndPoint2"))
        length = _mm(_com_value(segment, "GetLength"))
        row = dict(kind=kind, start_mm=start, end_mm=end, length_mm=length)
        if kind:
            direction = _com_value(segment, "GetRotationDir")
            _require(type(direction) is int and direction in (-1, 1), "invalid partial arc")
            center = _point(segment, "GetCenterPoint2")
            radius = _mm(_com_value(segment, "GetRadius"))
            row.update(center_mm=center, radius_mm=radius, rotation=direction)

        rows.append(row)
        row_handles.append(segment)
    return rows, circles, row_handles, circle_handles


def observe_contour(sketch, expected):
    """Match solved native segments bijectively, including oriented partial arcs."""
    rows, circles, _, _ = _read_contour_rows(sketch, len(expected.segments) + len(expected.holes))
    ordered = match_contour_segments(rows, expected)
    holes = match_holes(circles, expected)
    loops = _com_value(sketch, "GetSketchContours")
    _require(isinstance(loops, (tuple, list)) and len(loops) == 1 + len(holes)
             and all(_com_value(_dispatch(loop), "IsClosed") is True for loop in loops),
             "expected closed native contours")
    return dict(passed=True, native_closed=True, absolute_tolerance_mm=TOLERANCE_MM,
                segments=ordered, **({"holes": holes} if holes else {}))


def _create_segments(manager, expected, call):
    created = []
    for i, edge in enumerate(expected.segments):
        points = (*[x / 1000 for x in edge.start], 0.0, *[x / 1000 for x in edge.end], 0.0)
        if edge.center is None:
            primitive, args = manager.CreateLine, points
            name = "CreateLine"
        else:
            name = "CreateArc"
            primitive = manager.CreateArc
            args = (edge.center[0] / 1000, edge.center[1] / 1000, 0.0,
                    *points, 1 if edge.sweep > 0 else -1)
        result = call(f"{name}[{i}]", lambda: primitive(*args))
        _require(result is not None, f"{name} returned no segment")
        created.append(result)
    for i, ((x, y), radius) in enumerate(expected.holes):
        result = call(f"CreateCircleByRadius[{i}]", lambda: manager.CreateCircleByRadius(
            x / 1000, y / 1000, 0.0, radius / 1000))
        _require(result is not None, "CreateCircleByRadius returned no circle")
        created.append(result)
    return created


def _create_profile(app, document, plane, expected, call, *, action="private.contour-calibration",
                    parameters=None, check_target=None):
    warnings = []
    result, feature = _create_profile_sketch_windows_with_handle(
        app=app, document=document, plane=plane, action=action,
        dimensions=dict(unit="millimeter", **(parameters or {}), signed_area_mm2=expected.signed_area_mm2,
                        perimeter_mm=expected.perimeter_mm),
        create_segments=lambda manager: _create_without_inference(
            manager, lambda: _create_segments(manager, expected, call), warnings,
            native_method="CreateLine/CreateArc", shape="mixed contour"),
        verify_sketch=lambda sketch: observe_contour(sketch, expected), check_target=check_target,
    )
    if warnings:
        result.setdefault("warnings", []).extend(warnings)
        if result["ok"]:
            result.update(ok=False, error=dict(type="SketchStateRestoreFailed",
                                              message="failed to restore AddToDB"))
    return result, feature


def create_contour_sketch_windows_with_handle(*, app, document, plane, start_mm, segments, expected_stamp,
                                              check_target, profile=None, holes=None):
    try:
        expected = validate_public_contour(plane, start_mm, segments, profile=profile, holes=holes)
    except (ValueError, OverflowError, TypeError) as exc:
        return dict(ok=False, action="sketch.contour",
                    error=dict(type="InvalidArgument", message=str(exc))), None

    try:
        if (_com_value(document, "GetType") != 1
                or _com_value(document, "IsOpenedReadOnly") is not False
                or _com_value(document, "IsOpenedViewOnly") is not False
                or not _same(app, document, _com_value(app, "ActiveDoc"))):
            return dict(ok=False, action="sketch.contour", error=dict(
                type="ContourDocumentUnavailable", message="expected an active writable part")), None
        stamp = _com_value(document, "GetUpdateStamp")
        if type(stamp) is not int or type(expected_stamp) is not int or stamp < 0 or stamp != expected_stamp:
            return dict(ok=False, action="sketch.contour", error=dict(
                type="DocumentUpdateConflict", message="part changed before sketch creation")), None
    except Exception as exc:
        return dict(ok=False, action="sketch.contour", error=_error(exc)), None

    def call(label, function):
        return native_call("contour", label, function)

    return _create_profile(app, document, plane, expected, call, action="sketch.contour",
                           parameters=dict(start_mm=start_mm, segments=segments,
                                           **({"profile": profile} if profile else {}),
                                           **({"holes": holes} if holes else {})), check_target=check_target)
