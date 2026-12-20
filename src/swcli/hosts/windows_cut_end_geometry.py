"""Read-only evidence for a single forward circular cut in a rectangular solid."""

import math
from itertools import product

from .native_trace import native_call
from .windows import _com_value as read
from .windows_edge_observation import observe_part_edges_with_handles
from .windows_entity_geometry import _numbers
from .windows_entity_observation import _identical, _single_body, observe_part_faces_with_handles
from .windows_feature_inspection import _FeatureError, _same, _state


_LENGTH_MM = 1e-5
_DIRECTION = 1e-8


def _require(condition, message):
    if not condition:
        raise _FeatureError("CutEndGeometryMismatch", message)


def _near(value, expected, tolerance=_LENGTH_MM):
    return math.isclose(value, expected, rel_tol=1e-8, abs_tol=tolerance)


def _identity(app, first, second):
    forward = _identical(app, first, second)
    reverse = _identical(app, second, first)
    _require(forward == reverse, "asymmetric native identity")
    return forward


def _plane(row):
    plane = row["surface_geometry"]["plane"]
    normal = plane["outward_normal"]
    roles = [(axis, sign) for axis, sign in product(range(3), (-1, 1))
             if math.dist(normal, [sign if i == axis else 0 for i in range(3)]) < _DIRECTION]
    _require(len(roles) == 1, "expected a Cartesian plane")
    axis, sign = roles[0]
    return (axis, sign), plane["point_mm"][axis]


def _faces(app, document, body, target, offset):
    observed, handles = observe_part_faces_with_handles(app, document, max_faces=8)
    count = 8 if offset else 7
    _require(observed["ok"] is True and observed["body_count"] == 1
             and observed["face_count"] == len(observed["faces"]) == len(handles) == count,
             "incomplete single-solid face census")
    _require(all(_identity(app, body, binding.body) for binding in handles),
             "face belongs to another solid")
    rows = observed["faces"]
    _require(all(row["surface_geometry"]["available"] is True for row in rows),
             "unsupported face geometry")
    selected = [i for i, binding in enumerate(handles) if _identity(app, target, binding.face)]
    _require(len(selected) == 1 and rows[selected[0]]["surface_kind"] == "plane",
             "target is not a unique plane of this solid")
    top_role, thickness = _plane(rows[selected[0]])
    _require(top_role == (2, 1) and thickness > _LENGTH_MM, "target must be the outer +Z back face")
    depth = thickness - offset
    _require(depth > _LENGTH_MM and (offset == 0 or offset > _LENGTH_MM), "unresolved or invalid cut depth")

    planes, walls = {}, []
    for index, row in enumerate(rows):
        if row["surface_kind"] == "cylinder":
            walls.append(index)
            continue
        _require(row["surface_kind"] == "plane", "unexpected solid face kind")
        role, position = _plane(row)
        if role == (2, -1) and not _near(position, 0):
            _require(offset > 0 and _near(position, depth), "wrong blind-hole floor position")
            role = "floor"
        _require(role not in planes, "duplicate or split plane")
        planes[role] = (index, position)

    stock_roles = set(product(range(3), (-1, 1)))
    _require(set(planes) == stock_roles | ({"floor"} if offset else set())
             and len(walls) == 1 and planes[(2, 1)][0] == selected[0], "unexpected face roles")
    width = 2 * planes[(0, 1)][1]
    height = 2 * planes[(1, 1)][1]
    _require(min(width, height) > 2 * _LENGTH_MM and _near(planes[(0, -1)][1], -width / 2)
             and _near(planes[(1, -1)][1], -height / 2), "stock is not centered in XY")
    wall = walls[0]
    cylinder = rows[wall]["surface_geometry"]["cylinder"]
    x, y, _ = cylinder["axis_point_mm"]
    radius = cylinder["radius_mm"]
    axis = cylinder["axis_direction"]
    _require(math.hypot(*axis[:2]) < _DIRECTION and abs(abs(axis[2]) - 1) < _DIRECTION
             and radius > _LENGTH_MM and abs(x) + radius < width / 2 - _LENGTH_MM
             and abs(y) + radius < height / 2 - _LENGTH_MM, "hole is not an interior +Z cylinder")

    disk = math.pi * radius**2
    cylinder_area = math.tau * radius * depth
    stock_area = width * height
    face_areas = {(0, -1): height * thickness, (0, 1): height * thickness,
                  (1, -1): width * thickness, (1, 1): width * thickness,
                  (2, -1): stock_area - disk, (2, 1): stock_area - (0 if offset else disk),
                  "floor": disk}
    _require(all(_near(rows[index]["area_mm2"], face_areas[role]) for role, (index, _) in planes.items())
             and _near(rows[wall]["area_mm2"], cylinder_area), "trimmed face area differs")
    rims = [(0.0, handles[planes[(2, -1)][0]].face),
            (depth, handles[planes["floor" if offset else (2, 1)][0]].face)]
    return (width, height, thickness, depth, [x, y], radius, handles[wall].face, rims, count)


def _box_lines(width, height, thickness):
    corners = tuple(product((-width / 2, width / 2), (-height / 2, height / 2), (0, thickness)))
    return [(a, b) for i, a in enumerate(corners) for b in corners[i + 1:]
            if sum(x != y for x, y in zip(a, b)) == 1]


def _segment_matches(start, end, a, b):
    return ((math.dist(start, a) < _LENGTH_MM and math.dist(end, b) < _LENGTH_MM)
            or (math.dist(start, b) < _LENGTH_MM and math.dist(end, a) < _LENGTH_MM))


def _edges(app, document, body, width, height, thickness, depth, center, radius, wall, rims):
    observed, handles = observe_part_edges_with_handles(app, document, max_edges=15)
    _require(observed["ok"] is True and observed["body_count"] == 1
             and observed["edge_count"] == len(observed["edges"]) == len(handles)
             and len(handles) in (14, 15), "incomplete solid edge census")

    lines = _box_lines(width, height, thickness)
    seam_seen = False
    unmatched_rims = list(rims)
    for row, binding in zip(observed["edges"], handles):
        _require(_identity(app, body, binding.body), "edge belongs to another solid")
        data = row["parameter_data"]
        start, end = data["start_point_mm"], data["end_point_mm"]
        if row["curve_kind"] == "line":
            matches = [line for line in lines if _segment_matches(start, end, *line)]
            if matches:
                _require(len(matches) == 1, "ambiguous rectangular edge")
                lines.remove(matches[0])
            else:
                x, y = start[:2]
                _require(not seam_seen and _near(math.dist((x, y), center), radius)
                         and _segment_matches(start, end, (x, y, 0), (x, y, depth)),
                         "unexpected linear edge outside the twelve stock edges and hole seam")
                seam_seen = True
            continue

        geometry = row["curve_geometry"]
        _require(row["curve_kind"] == "circle" and geometry["available"] is True, "unexpected edge kind")
        circle = geometry["circle"]
        x, y, z = circle["center_mm"]
        axis = circle["axis_direction"]
        _require(math.dist((x, y), center) < _LENGTH_MM and _near(circle["radius_mm"], radius)
                 and math.hypot(*axis[:2]) < _DIRECTION and abs(abs(axis[2]) - 1) < _DIRECTION
                 and abs(data["u_max_native"] - data["u_min_native"] - math.tau) < 1e-9
                 and math.dist(start, end) < _LENGTH_MM and _near(start[2], z)
                 and _near(math.dist(start[:2], center), radius), "not a full coaxial circular boundary")
        matches = [rim for rim in unmatched_rims if _near(z, rim[0])]
        _require(len(matches) == 1, "unexpected or duplicate circular boundary elevation")
        cap = matches[0][1]
        adjacent = native_call("cut-end-geometry", "IEdge.GetTwoAdjacentFaces2",
                               lambda: read(binding.edge, "GetTwoAdjacentFaces2"))
        _require(isinstance(adjacent, (tuple, list)) and len(adjacent) == 2
                 and all(face is not None for face in adjacent), "unreadable circular boundary adjacency")
        _require(sum(_identity(app, face, cap) for face in adjacent) == 1
                 and sum(_identity(app, face, wall) for face in adjacent) == 1,
                 "circular boundary does not join the hole wall to the required face")
        unmatched_rims.remove(matches[0])
    _require(not lines and not unmatched_rims, "missing rectangular edge or hole boundary")


def observe_cut_geometry(app, document, target_face, *, offset_mm):
    """Observe topology and metrics after a +Z cut from Z=0.

    Zero offset expects an exit on target_face. Positive offset expects a
    blind floor the specified distance inward from that same outer back face.
    The live face argument must be in the complete native face census.
    """
    offset, = _numbers([offset_mm], 1, "cut end offset")
    _require(offset >= 0 and target_face is not None, "expected a back face and nonnegative offset")
    before, edit, foreground = _state(app, document)
    body = _single_body(document)
    width, height, thickness, depth, center, radius, wall, rims, count = _faces(
        app, document, body, target_face, offset)
    _edges(app, document, body, width, height, thickness, depth, center, radius, wall, rims)

    mass = native_call("cut-end-geometry", "IBody2.GetMassProperties",
                       lambda: body.GetMassProperties(1.0))
    _require(isinstance(mass, (tuple, list)) and len(mass) >= 5, "unreadable solid mass properties")
    volume, area = _numbers(mass[3:5], 2, "solid volume and surface area")
    volume *= 1e9
    area *= 1e6
    disk = math.pi * radius**2
    stock_area = 2 * (width * height + (width + height) * thickness)
    expected_area = stock_area + math.tau * radius * depth - (0 if offset else 2 * disk)
    _require(_near(volume, width * height * thickness - disk * depth)
             and _near(area, expected_area), "solid volume or surface area differs")

    after, final_edit, final_foreground = _state(app, document)
    _require(before == after and _same(app, edit, final_edit) and _same(app, foreground, final_foreground),
             "geometry observation changed document state")
    return dict(width_mm=width, height_mm=height, thickness_mm=thickness, center_mm=center,
                radius_mm=radius, depth_mm=depth, volume_mm3=volume, surface_area_mm2=area, face_count=count)
