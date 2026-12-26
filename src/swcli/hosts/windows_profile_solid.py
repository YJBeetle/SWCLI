"""Read-only B-rep verification of one blind extrusion from a standard origin plane."""

import math
import struct

from ..contour_geometry import ContourGeometry, TOLERANCE_MM
from ..revolve_geometry import STANDARD_REVOLVE_FRAMES
from .native_trace import native_call
from .windows_edge_geometry import observe_edge_with_curve
from .windows_entity_geometry import _numbers
from .windows_entity_observation import _geometry, _identical
from .windows_feature_inspection import _same, _state
from .windows_simple_hole_geometry import metrics, single_body, unique
from .windows_three_hole_topology import array, read


_MAX_BOUNDARIES = 80
_MAX_HOLES = 16
_Z = (0, 0, 1)


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _near(actual, expected):
    return math.dist(actual, expected) <= TOLERANCE_MM


def _measure(actual, expected):
    return math.isclose(actual, expected, abs_tol=1e-5, rel_tol=1e-8)


def _call(method, invoke):
    return native_call("profile-solid-observation", method, invoke)


def _in_sketch(value, axes):
    # Calibrated MathTransform rotations have unit scale and zero translation.
    # Their columns map a model-space row vector into sketch U, V and W.
    return tuple(math.fsum(v*a for v, a in zip(value, axis)) for axis in axes)


def _point_in_sketch(value, axes):
    local = _in_sketch(value, axes)
    return tuple(x + (axis[3] if len(axis) == 4 else 0.) for x, axis in zip(local, axes))


def _edge(edge, axes):
    row, curve = observe_edge_with_curve(edge)
    data = row["parameter_data"]
    start, end = data["start_point_mm"], data["end_point_mm"]
    geom = row["curve_geometry"]
    low, high = data["u_min_native"], data["u_max_native"]
    if row["curve_kind"] == "line":
        line = geom["line"]
        root, direction = line["root_point_mm"], line["direction"]
        for point in (start, end):
            offset = math.fsum((v-r)*d for v, r, d in zip(point, root, direction))
            _require(_near(point, [r+offset*d for r, d in zip(root, direction)]),
                     "trimmed line endpoints lie off their support")
        length = math.dist(start, end)
        _require(abs(length-(high-low)*1000) <= TOLERANCE_MM, "trimmed line span differs")
        return _point_in_sketch(start, axes), _point_in_sketch(end, axes), length, None, None

    _require(row["curve_kind"] == "circle", "unsupported cap edge curve")
    circle = geom["circle"]
    axis = _in_sketch(circle["axis_direction"], axes)
    _require(_near(axis, _Z) or _near(axis, (0, 0, -1)), "cap circle axis differs")
    def evaluate(u):
        # UMinValue/UMaxValue belong to the trimmed edge. An underlying
        # periodic curve can have a different parameter origin even at Sense=True.
        raw = _call("IEdge.Evaluate2", lambda: edge.Evaluate2(u, 0))
        _require(isinstance(raw, (list, tuple)) and len(raw) == 4 and type(raw[3]) is float
                 and struct.unpack("<ii", struct.pack("<d", raw[3]))[0] == 1,
                 "native arc evaluation failed")
        return tuple(v*1000 for v in _numbers(raw[:3], 3, "Evaluate2"))

    first, last = evaluate(low), evaluate(high)
    _require((_near(first, start) and _near(last, end)) or (_near(first, end) and _near(last, start)),
             f"native arc endpoints and trim evaluation differ at {(low, high)}: "
             f"{(first, last)} versus {(start, end)} mm")
    # The analytic circle has constant speed. Sense affects curve interval
    # direction but must not be applied to edge evaluation.
    a, b = (low, high) if data["curve_and_edge_same_direction"] else (-high, -low)
    length = _numbers([_call("ICurve.GetLength3", lambda: curve.GetLength3(a, b))], 1,
                      "trimmed arc length")[0]*1000
    center, radius = circle["center_mm"], circle["radius_mm"]
    _require(length > 0 and abs(length-radius*(high-low)) <= TOLERANCE_MM,
             "arc parameter span and length differ")
    return (_point_in_sketch(start, axes), _point_in_sketch(end, axes), length,
            (_point_in_sketch(center, axes), radius), _point_in_sketch(evaluate((low+high)/2), axes))


def _match_outer(observed, segment, z):
    start, end, length, circle, midpoint = observed
    a, b = (*segment.start, z), (*segment.end, z)
    if not (((_near(start, a) and _near(end, b)) or (_near(start, b) and _near(end, a)))
            and abs(length-segment.length) <= TOLERANCE_MM):
        return False
    if segment.center is None:
        return circle is None
    if circle is None:
        return False
    center, radius = circle
    angle = math.atan2(segment.start[1]-segment.center[1], segment.start[0]-segment.center[0]) + segment.sweep/2
    middle = (segment.center[0]+segment.radius*math.cos(angle),
              segment.center[1]+segment.radius*math.sin(angle), z)
    return (_near(center, (*segment.center, z)) and abs(radius-segment.radius) <= TOLERANCE_MM
            and _near(midpoint, middle))


def _match_hole(observed, hole, z):
    start, end, length, circle, midpoint = observed
    if circle is None:
        return False
    xy, r = hole
    center, radius = circle
    return (_near(center, (*xy, z)) and abs(radius-r) <= TOLERANCE_MM
            and abs(length-math.tau*r) <= TOLERANCE_MM and _near(start, end)
            and abs(start[2]-z) <= TOLERANCE_MM and abs(midpoint[2]-z) <= TOLERANCE_MM
            and abs(math.dist(start[:2], xy)-r) <= TOLERANCE_MM
            and abs(math.dist(midpoint[:2], xy)-r) <= TOLERANCE_MM)


def _cap(app, face, geometry, z, axes):
    loops = array(read(face, "GetLoops"), "cap loops", 1+_MAX_HOLES)
    count = read(face, "GetLoopCount")
    _require(type(count) is int and count == len(loops) == 1+len(geometry.holes),
             "unexpected number of cap loops")
    unique(app, loops, "cap loops")
    all_edges, by_key = [], {}
    outer_count = 0
    for loop in loops:
        outer = read(loop, "IsOuter")
        _require(type(outer) is bool, "unknown cap loop role")
        outer_count += int(outer)
        members = array(read(loop, "GetEdges"), "cap loop edges", _MAX_BOUNDARIES)
        expected = geometry.segments if outer else geometry.holes
        _require(len(members) == (len(expected) if outer else 1), "incomplete cap boundary")
        match = _match_outer if outer else _match_hole
        for edge in members:
            measured = _edge(edge, axes)
            candidates = [i for i, boundary in enumerate(expected) if match(measured, boundary, z)]
            _require(len(candidates) == 1, "cap edge does not identify one requested boundary")
            key = outer, candidates[0]
            _require(key not in by_key, "duplicate cap boundary geometry")
            by_key[key] = edge
        all_edges.extend(members)
    unique(app, all_edges, "cap edges")
    _require(outer_count == 1 and len(by_key) == len(geometry.segments)+len(geometry.holes),
             "incomplete outer or inner cap boundaries")
    return by_key


def _side_index(app, edge, cap, sides):
    adjacent = array(read(edge, "GetTwoAdjacentFaces2"), "cap edge adjacent faces", 2)
    _require(len(adjacent) == 2 and sum(_identical(app, face, cap) for face in adjacent) == 1,
             "cap edge adjacency does not identify the owning cap")
    neighbor, = (face for face in adjacent if not _identical(app, face, cap))
    matches = [i for i, (face, _) in enumerate(sides) if _identical(app, neighbor, face)]
    _require(len(matches) == 1, "cap edge does not identify one side face")
    return matches[0]


def _check_side(row, geometry, key, depth, axes, *, cut=False):
    outer, index = key
    part = geometry.segments[index] if outer else None
    length = part.length if outer else math.tau*geometry.holes[index][1]
    _require(_measure(row["area_mm2"], length*depth), "side face area differs")
    surface = row["surface_geometry"]
    if outer and part.center is None:
        _require(row["surface_kind"] == "plane", "line side is not planar")
        plane = surface["plane"]
        orientation = (-1 if cut else 1) * math.copysign(1, geometry.signed_area_mm2)
        dx, dy = (b-a for a, b in zip(part.start, part.end))
        normal = (orientation*dy/length, -orientation*dx/length, 0)
        point = _point_in_sketch(plane["point_mm"], axes)
        _require(_near(_in_sketch(plane["outward_normal"], axes), normal)
                 and abs(math.fsum((v-p)*n for v, p, n in
                                   zip(point, (*part.start, 0), normal))) <= TOLERANCE_MM,
                 "line side support or normal differs")
        return

    _require(row["surface_kind"] == "cylinder", "arc or hole side is not cylindrical")
    center, radius = (part.center, part.radius) if outer else geometry.holes[index]
    cylinder = surface["cylinder"]
    axis = _in_sketch(cylinder["axis_direction"], axes)
    _require((_near(axis, _Z) or _near(axis, (0, 0, -1)))
             and _near(_point_in_sketch(cylinder["axis_point_mm"], axes)[:2], center)
             and abs(cylinder["radius_mm"]-radius) <= TOLERANCE_MM
             and (outer or surface["face_normal_opposes_surface"] is (not cut)),
             "cylindrical side support or hole polarity differs")


def _verify(app, document, geometry, depth, reverse, axes):
    before = _state(app, document)
    kind = read(document, "GetType")
    _require(type(kind) is int and kind == 1 and before[1] is None,
             "expected an idle part")
    body = single_body(document)
    count = len(geometry.segments)+len(geometry.holes)+2
    faces = array(read(body, "GetFaces"), "body faces", _MAX_BOUNDARIES+2)
    native_count = read(body, "GetFaceCount")
    _require(type(native_count) is int and native_count == len(faces) == count,
             "extrusion has missing or extra faces")
    unique(app, faces, "body faces")
    net_area = abs(geometry.signed_area_mm2)
    low, high = (-depth, 0) if reverse else (0, depth)
    caps, sides = {}, []
    for face in faces:
        _require(_identical(app, body, read(face, "GetBody")), "face belongs to another body")
        row = _geometry(face)
        if row["surface_kind"] == "plane":
            plane = row["surface_geometry"]["plane"]
            normal = _in_sketch(plane["outward_normal"], axes)
            w = _point_in_sketch(plane["point_mm"], axes)[2]
            end = next((z for z, sign in ((low, -1), (high, 1))
                        if _near(normal, (0, 0, sign)) and abs(w-z) <= TOLERANCE_MM), None)
            if end is not None:
                _require(end not in caps and _measure(row["area_mm2"], net_area),
                         "duplicate end face or wrong end area")
                caps[end] = face, _cap(app, face, geometry, end, axes)
                continue
        sides.append((face, row))
    _require(set(caps) == {low, high}, "extrusion ends do not match requested depth or direction")

    first, first_edges = caps[low]
    last, last_edges = caps[high]
    used = set()
    for key, edge in first_edges.items():
        i = _side_index(app, edge, first, sides)
        _require(i not in used and i == _side_index(app, last_edges[key], last, sides),
                 "side face does not span both matching profile boundaries")
        _check_side(sides[i][1], geometry, key, depth, axes)
        used.add(i)
    _require(len(used) == len(sides), "unexplained extrusion face")

    measured = metrics(body)
    area = measured["surface_area_mm2"]
    _require(_measure(measured["volume_mm3"], net_area*depth)
             and _measure(area, 2*net_area+geometry.perimeter_mm*depth), "solid mass properties differ")
    after = _state(app, document)
    _require(before[0] == after[0] and after[1] is None and _same(app, before[2], after[2])
             and _identical(app, body, single_body(document)), "document or body changed during verification")
    return dict(solid_body_count=1, face_count=count, hole_count=len(geometry.holes),
                volume_mm3=measured["volume_mm3"], area_mm2=area)


def verify_profile_solid(app, document, geometry, depth_mm, *, reverse=False, plane="front"):
    """Verify a standard-plane extrusion without activation or selections.

    Positive depth follows the sketch frame normal: Front +Z, Top +Y,
    Right +X in model space. Reverse flips only the depth direction.

    Each requested primitive must retain its own side face between two trimmed
    caps. Native merging, splitting, unsupported evaluation or identity fails.
    """
    _require(isinstance(plane, str) and plane in STANDARD_REVOLVE_FRAMES,
             "unsupported extrusion plane")
    frame = STANDARD_REVOLVE_FRAMES[plane]
    axes = tuple(zip(frame[:3], frame[3:6], frame[6:9]))
    _require(isinstance(geometry, ContourGeometry) and 2 <= len(geometry.segments)
             and len(geometry.holes) <= _MAX_HOLES
             and len(geometry.segments)+len(geometry.holes) <= _MAX_BOUNDARIES
             and math.isfinite(geometry.signed_area_mm2) and geometry.signed_area_mm2 != 0
             and math.isfinite(geometry.perimeter_mm) and geometry.perimeter_mm > 0,
             "invalid or unsupported extrusion profile")
    try:
        _require(type(depth_mm) in (int, float) and math.isfinite(depth_mm) and depth_mm > 2*TOLERANCE_MM
                 and type(reverse) is bool, "invalid extrusion depth or direction")
        return _verify(app, document, geometry, depth_mm, reverse, axes)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"profile solid verification failed: {exc}") from exc
