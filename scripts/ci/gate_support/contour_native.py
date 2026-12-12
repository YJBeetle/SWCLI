"""Private mixed-contour probe. No public dispatcher, host acquisition or file I/O."""

import math

from swcli.contour_geometry import TOLERANCE_MM, validate_contour
from swcli.hosts.windows import _com_value, _dispatch
from swcli.hosts.windows_feature_depth_profiles import _owned_profile
from swcli.hosts.windows_feature_inspection import _same
from swcli.hosts.windows_features import extrude_sketch_windows_with_handle
from swcli.hosts.windows_measurements import measure_part_windows
from swcli.hosts.windows_parts import create_part_windows_with_handle
from swcli.hosts.windows_sketches import (
    STANDARD_PLANES, _create_profile_sketch_windows_with_handle, _create_without_inference,
)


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
    return x, y


def observe_contour(sketch, expected):
    """Match solved native segments bijectively, including oriented partial arcs."""
    _require(_com_value(sketch, "Is3D") is False, "not a 2D sketch")
    raw = _com_value(sketch, "GetSketchSegments")
    edges = expected.segments
    _require(isinstance(raw, (list, tuple)) and len(raw) == len(edges), "wrong segment count")
    found = {}
    for item in raw:
        segment = _dispatch(item)
        kind = _com_value(segment, "GetType")
        _require(type(kind) is int and kind in (0, 1)
                 and _com_value(segment, "ConstructionGeometry") is False,
                 "expected nonconstruction line or arc")
        start, end = (_point(segment, member) for member in ("GetStartPoint2", "GetEndPoint2"))
        length = _mm(_com_value(segment, "GetLength"))
        row = dict(kind=kind, start_mm=start, end_mm=end, length_mm=length)
        if kind:
            circle = _com_value(segment, "IsCircle")
            direction = _com_value(segment, "GetRotationDir")
            _require(type(circle) in (int, bool) and circle == 0
                     and type(direction) is int and direction in (-1, 1), "invalid partial arc")
            center = _point(segment, "GetCenterPoint2")
            radius = _mm(_com_value(segment, "GetRadius"))
            row.update(center_mm=center, radius_mm=radius, rotation=direction)

        matches = []
        for index, edge in enumerate(edges):
            if kind != int(edge.center is not None) or abs(length - edge.length) > TOLERANCE_MM:
                continue
            for sign, (first, last) in ((1, (start, end)), (-1, (end, start))):
                if (math.dist(first, edge.start) > TOLERANCE_MM
                        or math.dist(last, edge.end) > TOLERANCE_MM):
                    continue
                if kind and (math.dist(center, edge.center) > TOLERANCE_MM
                             or abs(radius - edge.radius) > TOLERANCE_MM
                             or sign * direction * edge.sweep <= 0):
                    continue
                matches.append((index, first, last))
        _require(len(matches) == 1 and matches[0][0] not in found, "unexpected or duplicate segment")
        index, first, last = matches[0]
        found[index] = first, last, row
    for i in range(len(edges)):
        _require(math.dist(found[i][1], found[(i + 1) % len(edges)][0]) <= TOLERANCE_MM,
                 "solved endpoints disagree")
    loops = _com_value(sketch, "GetSketchContours")
    _require(isinstance(loops, (tuple, list)) and len(loops) == 1
             and _com_value(_dispatch(loops[0]), "IsClosed") is True,
             "expected one closed native contour")
    return dict(passed=True, native_closed=True, absolute_tolerance_mm=TOLERANCE_MM,
                segments=[found[i][2] for i in range(len(edges))])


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
    return created


def _create_profile(app, document, plane, expected, call):
    warnings = []
    result, feature = _create_profile_sketch_windows_with_handle(
        app=app, document=document, plane=plane, action="private.contour-calibration",
        dimensions=dict(unit="millimeter", signed_area_mm2=expected.signed_area_mm2,
                        perimeter_mm=expected.perimeter_mm),
        create_segments=lambda manager: _create_without_inference(
            manager, lambda: _create_segments(manager, expected, call), warnings,
            native_method="CreateLine/CreateArc", shape="mixed contour"),
        verify_sketch=lambda sketch: observe_contour(sketch, expected),
    )
    if warnings:
        result.setdefault("warnings", []).extend(warnings)
        if result["ok"]:
            result.update(ok=False, error=dict(type="SketchStateRestoreFailed",
                                              message="failed to restore AddToDB"))
    return result, feature


def capsule(clockwise):
    """20 mm between centers, 5 mm radius. Opposite windings, same material."""
    y = 5 if clockwise else -5
    direction = "cw" if clockwise else "ccw"
    return dict(start_mm=dict(x=-10, y=y), segments=[
        dict(kind="line", end_mm=dict(x=10, y=y)),
        dict(kind="arc", center_mm=dict(x=10, y=0), end_mm=dict(x=10, y=-y), direction=direction),
        dict(kind="line", end_mm=dict(x=-10, y=-y)),
        dict(kind="arc", center_mm=dict(x=-10, y=0), end_mm=dict(x=-10, y=y), direction=direction),
    ])


def probe_capsule(*, app, admitted_pid, plane, clockwise, call, case, live):
    """One fixed case inside an independently supervised, exclusive, new host.

    The owning supervisor supplies a synchronous trace callback, retains the CAD
    process handle, and must always close live['document'] and check native exit.
    """
    _require(type(plane) is str and plane in STANDARD_PLANES and type(clockwise) is bool,
             "expected a standard plane and an explicit boolean winding")
    _require(not case and live["document"] is None, "case requires fresh state")
    case.update(plane=plane, input=capsule(clockwise), full_acceptance_eligible=False,
                geometry_verified=False)
    expected = validate_contour(**case["input"])
    _require(type(admitted_pid) is int and admitted_pid > 0
             and _com_value(app, "GetProcessID") == admitted_pid
             and _com_value(app, "GetDocumentCount") == 0, "owned empty host required")
    made, document = call("create-part", lambda: create_part_windows_with_handle(app=app))
    live["document"] = document
    case["part"] = made
    _require(made["ok"] and document is not None and not made.get("warnings"), "part creation failed")
    result, profile = call("create-contour", lambda: _create_profile(app, document, plane, expected, call))
    case["profile"] = result
    _require(result["ok"] and profile is not None and not result.get("warnings"), "contour creation failed")
    built, boss = call("extrude", lambda: extrude_sketch_windows_with_handle(
        app=app, document=document, sketch_feature=profile, depth_mm=10, reverse=False))
    case["boss"] = built
    _require(built["ok"] and boss is not None and not built.get("warnings"), "extrusion failed")
    parent, _, sketch = call("owned-profile", lambda: _owned_profile(app, document, boss))
    _require(_same(app, profile, parent), "extrusion absorbed a different sketch")
    case["absorbed"] = call("absorbed-contour", lambda: observe_contour(sketch, expected))
    measured = case["measurement"] = call("measure", lambda: measure_part_windows(document=document))
    _require(measured["ok"] and not measured.get("warnings"), "measurement failed")
    metrics = measured["metrics"]
    _require(type(metrics["solid_body_count"]) is int and metrics["solid_body_count"] == 1,
             "expected one solid")
    area, perimeter = 200 + 25 * math.pi, 40 + 10 * math.pi
    for key, target in (("volume_mm3", area * 10), ("surface_area_mm2", 2 * area + perimeter * 10)):
        _require(math.isclose(metrics[key], target, rel_tol=0, abs_tol=1e-5), f"{key} differs")
    case["geometry_verified"] = True
