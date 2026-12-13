"""Create a single native sketch and its two-hole blind boss in a blank part."""
import math

from ..polygon_geometry import TOLERANCE_MM
from ..two_hole_plate import OPERATION, validate, verify_metrics
from .native_trace import native_call
from .windows import _com_value as read, _dispatch, _error
from .windows_contours import _mm, _point
from .windows_dimension_discovery import _state
from .windows_document_detailing import _native_windows
from .windows_entity_observation import observe_part_faces_with_handles
from .windows_feature_depth import _running_command
from .windows_feature_depth_profiles import _owned_profile
from .windows_feature_inspection import _same
from .windows_features import extrude_sketch_windows_with_handle
from .windows_measurements import measure_part_windows
from .windows_shell_geometry import matches_faces
from .windows_sketches import _create_profile_sketch_windows_with_handle, _create_without_inference
from .windows_weldments import _EmptyPartConflict, _require_empty_part


def checked(condition, message):
    if not condition:
        raise RuntimeError(message)


def edges(expected):
    vertices = expected.outer.vertices_mm
    return list(zip(vertices, vertices[1:] + vertices[:1]))


def create_segments(manager, expected, call):
    created = []
    for index, (a, b) in enumerate(edges(expected)):
        segment = call(f"CreateLine[{index}]", lambda: manager.CreateLine(
            a[0] / 1000, a[1] / 1000, 0., b[0] / 1000, b[1] / 1000, 0.))
        checked(segment is not None, "failed to create outer line")
        created.append(segment)
    for index, hole in enumerate(expected.holes):
        x, y = hole.center_mm
        segment = call(f"CreateCircleByRadius[{index}]", lambda: manager.CreateCircleByRadius(
            x / 1000, y / 1000, 0., hole.radius_mm / 1000))
        checked(segment is not None, "failed to create inner circle")
        created.append(segment)
    return created


def observe_sketch(sketch, expected):
    checked(read(sketch, "Is3D") is False, "expected a 2D sketch")
    segments = tuple(read(sketch, "GetSketchSegments") or ())
    loops = tuple(read(sketch, "GetSketchContours") or ())
    checked(len(segments) == 6 and len(loops) == 3
            and all(read(_dispatch(loop), "IsClosed") is True for loop in loops),
            "expected six segments and three closed contours")
    lines, holes = edges(expected), list(expected.holes)
    rows = []
    for raw in segments:
        segment = _dispatch(raw)
        kind = read(segment, "GetType")
        checked(type(kind) is int and kind in (0, 1) and read(segment, "ConstructionGeometry") is False,
                "unexpected sketch segment")
        if kind == 0:
            a, b = (_point(segment, key) for key in ("GetStartPoint2", "GetEndPoint2"))
            matches = [(p, q) for p, q in lines if any(
                max(math.dist(a, x), math.dist(b, y)) <= TOLERANCE_MM
                for x, y in ((p, q), (q, p)))]
            checked(len(matches) == 1, "wrong or repeated frame edge")
            lines.remove(matches[0])
            rows.append(dict(start_mm=a, end_mm=b))
        else:
            circle = read(segment, "IsCircle")
            center = _point(segment, "GetCenterPoint2")
            radius = _mm(read(segment, "GetRadius"))
            matches = [h for h in holes if math.dist(center, h.center_mm) <= TOLERANCE_MM
                       and abs(radius - h.radius_mm) <= TOLERANCE_MM]
            checked(type(circle) in (bool, int) and circle == 1 and len(matches) == 1,
                    "wrong, partial or repeated circle")
            holes.remove(matches[0])
            rows.append(dict(center_mm=center, radius_mm=radius))
    checked(not lines and not holes, "incomplete three-loop profile")
    return dict(passed=True, closed_contours=len(loops), segments=rows)


def verify_solid(metrics, faces, expected, *, depth_mm):
    verify_metrics(metrics, expected, depth_mm=depth_mm)
    area = expected.area_mm2
    left, bottom = expected.outer.vertices_mm[0]
    right, top = expected.outer.vertices_mm[2]
    width, height = right - left, top - bottom
    planes = [f for f in faces if f["surface_kind"] == "plane"]
    cylinders = [f for f in faces if f["surface_kind"] == "cylinder"]
    checked(len(faces) == 8 and len(cylinders) == 2 and matches_faces(planes, (
        (0, -1, left, height * depth_mm), (0, 1, right, height * depth_mm),
        (1, -1, bottom, width * depth_mm), (1, 1, top, width * depth_mm),
        (2, -1, 0, area), (2, 1, depth_mm, area))), "unexpected planar boundaries")
    for face in planes:
        normal = face["surface_geometry"]["plane"]["outward_normal"]
        loops = face["loop_count"]
        checked(type(loops) is int and loops == (3 if abs(normal[2]) > .5 else 1),
                "expected two holes on each end face and none on the sides")
    for hole in expected.holes:
        def matches(face):
            cylinder = face["surface_geometry"]["cylinder"]
            axis = cylinder["axis_direction"]
            return (abs(axis[0]) <= 1e-8 and abs(axis[1]) <= 1e-8
                    and abs(abs(axis[2]) - 1) <= 1e-8
                    and math.dist(cylinder["axis_point_mm"][:2], hole.center_mm) <= TOLERANCE_MM
                    and abs(cylinder["radius_mm"] - hole.radius_mm) <= TOLERANCE_MM
                    and abs(face["area_mm2"] - math.tau * hole.radius_mm * depth_mm) <= 1e-4)
        checked(sum(matches(f) for f in cylinders) == 1, "through-hole wall differs")


def observe_solid(app, document, metrics, expected, depth):
    observation, bindings = observe_part_faces_with_handles(app, document)
    checked(observation["ok"] and len(bindings) == 8, "failed to verify eight face identities")
    for row, binding in zip(observation["faces"], bindings):
        if row["surface_kind"] == "plane":
            row["loop_count"] = read(binding.face, "GetLoopCount")
    verify_solid(metrics, observation["faces"], expected, depth_mm=depth)


def create_plate(*, app, document, expected_stamp, check_target, values):
    """Preserve exact handles even if only part of the operation completed."""
    result = dict(action=OPERATION, ok=False, modification_may_have_happened=False)
    profile = boss = None

    def call(label, fn):
        return native_call("two-hole-plate", label, fn)

    def writable(stamp):
        checked(read(document, "IsOpenedReadOnly") is False and read(document, "IsOpenedViewOnly") is False
                and _same(app, document, read(app, "ActiveDoc")), "active writable part required")
        check_target(stamp)

    try:
        expected = validate(**values)
        depth = values["depth_mm"]
        checked(_native_windows() and read(app, "RevisionNumber") == "33.5.0",
                "requires native SOLIDWORKS 2025 SP5")
        checked(read(document, "GetType") == 1 and not _running_command(app)["ui_active"],
                "expected idle part")
        writable(expected_stamp)
        try:
            _require_empty_part(document)
        except _EmptyPartConflict as exc:
            raise ValueError(f"expected a blank unsaved part ({exc.stage})") from exc
        checked(read(document, "SelectionManager").GetSelectedObjectCount2(-1) == 0,
                "existing selection is not owned")
        before = _state(document)[0]
        checked(not before["editing"] and before["update_stamp"] == expected_stamp,
                "unexpected edit or update stamp")
        warnings = []
        result["modification_may_have_happened"] = True
        made, profile = _create_profile_sketch_windows_with_handle(
            app=app, document=document, plane="front", action=OPERATION, dimensions=values,
            check_target=lambda: writable(expected_stamp),
            create_segments=lambda manager: _create_without_inference(
                manager, lambda: create_segments(manager, expected, call), warnings,
                native_method="CreateLine/CreateCircleByRadius", shape="three-loop profile"),
            verify_sketch=lambda sketch: observe_sketch(sketch, expected))
        warnings.extend(made.get("warnings", []))
        if warnings:
            result["warnings"] = warnings
        if not made["ok"] or profile is None or warnings:
            result["error"] = made.get("error", dict(type="PlateSketchFailed", message="sketch creation or restore failed"))
            return result, profile, None
        current = _state(document)[0]
        checked(current["configuration"] == before["configuration"] and not current["editing"],
                "configuration changed or sketch still open")
        checked(not document.GetBodies2(-1, False), "body appeared during sketch creation")
        writable(current["update_stamp"])
        built, boss = call("blind-boss", lambda: extrude_sketch_windows_with_handle(
            app=app, document=document, sketch_feature=profile, depth_mm=depth, reverse=False))
        if built.get("warnings"):
            result["warnings"] = built["warnings"]
        if not built["ok"] or boss is None or built.get("warnings"):
            result["error"] = built.get("error", dict(type="PlateBossFailed", message="boss creation or cleanup failed"))
            return result, profile, boss
        checked(not built["diagnostics"]["truncated"] and read(document.Extension, "NeedsRebuild2") == 0,
                "incomplete diagnostics or pending rebuild")
        parent, _, sketch = _owned_profile(app, document, boss)
        checked(_same(app, profile, parent), "wrong absorbed sketch")
        observed = observe_sketch(sketch, expected)
        measured = measure_part_windows(document=document)
        checked(measured["ok"] and not measured.get("warnings"), "failed to measure plate")
        observe_solid(app, document, measured["metrics"], expected, depth)
        final = _state(document)[0]
        checked(final["configuration"] == before["configuration"] and not final["editing"],
                "configuration or sketch state changed")
        writable(final["update_stamp"])
        result.update(ok=True, dimensions=values, closed_contours=observed["closed_contours"],
                      metrics=measured["metrics"], topology_verified=True, rebuilt=built["rebuilt"],
                      update_stamp=final["update_stamp"])
    except Exception as exc:
        result["error"] = _error(exc)
    return result, profile, boss
