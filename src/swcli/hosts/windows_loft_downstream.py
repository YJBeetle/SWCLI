"""Native full-turn loft pattern proof at tree end in one active configuration."""
import math
import sys

from ..loft_downstream import AFTER_WALLS, PHASES, opening_positions, rotate, witnesses
from . import windows_loft_edit as loft
from .native_trace import native_call
from .windows import _com_value as read
from .windows_circular_patterns import _settings
from .windows_entity_geometry import _numbers
from .windows_entity_references import capture_verified_reference, resolve_verified_reference
from .windows_feature_selections import _null_dispatch
from .windows_loft_scope import objects, require, same
from .windows_parametric import state


def _call(label, invoke):
    return native_call("loft-downstream-pattern", label, invoke)


def _nearest(faces, point, *, unique=False):
    candidates = []
    for index, face in enumerate(faces):
        raw = _call("IFace2.GetClosestPointOn", lambda: face.GetClosestPointOn(*point))
        closest = _numbers(raw, 5, "downstream closest XYZ/UV")[:3]
        distance = math.dist(point, closest)
        require(math.isfinite(distance), "nonfinite downstream surface distance")
        candidates.append((distance, index, closest))
    nearest = min(candidates)
    if unique:
        require(all(index == nearest[1] or (distance-nearest[0])*1000 > loft.TOL
                    for distance, index, _ in candidates), "ambiguous downstream instance wall: two closest faces")
    return nearest


def _census(app, target, cut, excluded_wall=None):
    count = read(target, "GetFaceCount")
    require(type(count) is int and 1 <= count <= 256, "unexpected downstream face count")
    faces = objects(read(target, "GetFaces"), "downstream faces", count)
    cylinders = []
    for i, face in enumerate(faces):
        require(same(app, read(face, "GetBody"), target)
                and not any(same(app, face, prior) for prior in faces[:i]),
                "foreign or duplicated downstream face")
        surface = read(face, "GetSurface")
        cylinder = read(surface, "IsCylinder")
        require(type(cylinder) is bool, "unknown downstream surface kind")
        if cylinder:
            cylinders.append((face, surface))
    if excluded_wall is not None:
        matches = [i for i, (face, _) in enumerate(cylinders) if same(app, face, excluded_wall)]
        require(len(matches) == 1, "downstream Cut wall missing from pattern target cylinders")
        cylinders.pop(matches[0])
    require(len(cylinders) == 1, "require one cylindrical axis face on the target")
    axis, surface = cylinders[0]
    x, y, z, *vector, radius = _numbers(read(surface, "CylinderParams"), 7, "pattern cylinder")
    length = math.hypot(*vector)
    require(radius > 0 and abs(length-1) <= 1e-8, "invalid downstream cylinder")
    direction = [v/length for v in vector]
    if max(direction, key=abs) < 0:
        direction = [-v for v in direction]
    point = [x*1000, y*1000, z*1000]
    along = sum(p*d for p, d in zip(point, direction))
    origin = [p-along*d for p, d in zip(point, direction)]
    count = read(cut, "GetFaceCount")
    require(type(count) is int and 1 <= count <= 8, "unexpected downstream seed wall count")
    seed = objects(read(cut, "GetFaces"), "downstream seed faces", count)
    indices = [[i for i, face in enumerate(faces) if same(app, item, face)] for item in seed]
    require(all(len(hits) == 1 for hits in indices) and len({hits[0] for hits in indices}) == count,
            "downstream seed faces do not bind uniquely to target")
    return axis, origin, direction, radius*1000, faces, {hits[0] for hits in indices}


def _definition(app, doc, pattern, cut, axis_ref, count, guard, result):
    initial = state(doc)
    data = read(pattern, "GetDefinition")
    require(data is not None, "missing downstream pattern definition")
    null = _null_dispatch()
    guard(initial[1])
    result.update(attempted=True, may_have_changed=True)
    try:
        require(_call("AccessSelections", lambda: data.AccessSelections(doc, null)) is True,
                "downstream pattern access failed")
    except Exception:
        result["cleanup_errors"].append("downstream pattern access: ownership unconfirmed")
        raise
    during = None
    try:
        during = state(doc)[1]
        require(type(during) is int and initial[1] <= during, "invalid pattern access stamp")
        guard(during, idle=False)
        settings = dict(_settings(False, 360, count), EqualSpacing=True, GeometryPattern=True)
        for key, expected in settings.items():
            actual = read(data, key)
            require(type(actual) is type(expected) and (
                abs(actual-expected) <= 1e-12 if key == "Spacing" else actual == expected),
                "downstream pattern setting differs: " + key)
        for key, expected in (("GetPatternFeatureCount", 1), ("GetPatternFaceCount", 0),
                              ("GetPatternBodyCount", 0), ("GetSkippedItemCount", 0)):
            actual = read(data, key)
            require(type(actual) is int and actual == expected, "unexpected downstream pattern scope: " + key)
        seed, = objects(read(data, "PatternFeatureArray"), "downstream pattern seed", 1)
        require(same(app, seed, cut), "wrong downstream pattern seed")
        axis = resolve_verified_reference(read(doc, "Extension"), axis_ref)
        require(same(app, read(data, "Axis"), axis), "wrong downstream pattern axis")
        guard(during, idle=False)
    finally:
        failed = sys.exc_info()[0] is not None
        try:
            _call("ReleaseSelectionAccess", lambda: read(data, "ReleaseSelectionAccess"))
            restored = state(doc)
            require(restored[::2] == initial[::2] and type(restored[1]) is int
                    and type(during) is int and during <= restored[1] <= during + 1,
                    "unexpected downstream selection restoration")
            guard(restored[1])
        except Exception as error:
            result["cleanup_errors"].append("downstream pattern release: " + str(error))
            if not failed:
                raise


def observe(app, doc, frame, cut, target, plan, phase, refresh, guard, result, previous, *, excluded_wall=None):
    initial = state(doc)
    guard(initial[1])
    pattern, row = loft._resolve(app, doc, frame, plan["feature_name"], "CirPattern")
    require(row["index"] == plan["feature_index"] and read(pattern, "IsFrozen") is False,
            "stale or frozen downstream pattern")
    axis, *_ = _census(app, target, cut, excluded_wall)
    extension = read(doc, "Extension")
    refs = previous if previous is not None else tuple(
        capture_verified_reference(app, extension, item) for item in (pattern, axis))
    require(all(same(app, resolve_verified_reference(extension, ref), item)
                for ref, item in zip(refs, (pattern, axis))), "downstream pattern or axis reference changed")
    require(state(doc) == initial, "state changed before downstream pattern access")
    _definition(app, doc, pattern, cut, refs[1], plan["total_instances"], guard, result)
    # Reacquire live target and feature bindings after the native rollback.
    observed, body, cut, excluded_wall = refresh()
    final = (initial[0], observed["update_stamp"], initial[2])
    guard(final[1])
    require(state(doc) == final, "state changed after downstream definition release")
    pattern, row = loft._resolve(app, doc, observed, plan["feature_name"], "CirPattern")
    axis, origin, direction, radius, faces, seed = _census(app, body, cut, excluded_wall)
    require(row["index"] == plan["feature_index"] and read(pattern, "IsFrozen") is False
            and all(same(app, resolve_verified_reference(extension, ref), item)
                    for ref, item in zip(refs, (pattern, axis))), "pattern or axis changed after selection release")
    instances = _instances(faces, seed, origin, direction, plan, phase)
    guard(final[1])
    require(state(doc) == final, "state changed during downstream geometry")
    result["loft_edit"]["downstream_pattern_checks"].append(dict(
        phase=phase, configuration=final[0], feature_name=plan["feature_name"], feature_index=row["index"],
        total_instances=plan["total_instances"], axis_origin_mm=origin, axis_direction=direction,
        axis_radius_mm=radius, stamp_before=initial[1], stamp_after=final[1], instances=instances,
    ))
    return refs


def _instances(faces, seed, origin, direction, plan, phase):
    count = plan["total_instances"]
    points, opening_point = witnesses(plan, phase)
    require(len(seed) == len(points), "require one witness per native seed wall")
    openings = opening_positions(opening_point, origin, direction, count, plan["wall_tolerance_mm"])
    used, instances = set(), []
    for i, opening in enumerate(openings):
        clearance = 1000*_nearest(faces, [v/1000 for v in opening])[0]
        require(clearance >= plan["minimum_opening_clearance_mm"], "downstream opening witness is obstructed")
        walls = []
        for point in points:
            expected = rotate(point, origin, direction, i, count)
            distance, index, closest = _nearest(faces, [v/1000 for v in expected], unique=True)
            error = distance*1000
            require(index not in used and (index in seed) == (i == 0) and error <= plan["wall_tolerance_mm"],
                    "missing, shifted or duplicated downstream instance wall")
            used.add(index)
            walls.append(dict(face_index=index, expected_mm=expected,
                              nearest_mm=[v*1000 for v in closest], error_mm=error))
        instance = dict(instance=i, walls=walls, opening_distance_mm=clearance)
        if AFTER_WALLS in plan:
            instance["opening_expected_mm"] = opening
            if phase in PHASES[:2]:
                # Measure prospective walls against the entire old target. A
                # different point on a wall that already exists proves no edit.
                known = {tuple(point): wall["error_mm"] for point, wall in zip(points, walls)}
                distances = []
                for point in plan[AFTER_WALLS]:
                    if tuple(point) in known:
                        distances.append(known[tuple(point)])
                    else:
                        expected = rotate(point, origin, direction, i, count)
                        distances.append(1000*_nearest(faces, [v/1000 for v in expected])[0])
                require(max(distances) > plan["wall_tolerance_mm"],
                        "downstream replacement wall was already present before editing")
                instance["after_wall_distances_mm"] = distances
        instances.append(instance)
    return instances
