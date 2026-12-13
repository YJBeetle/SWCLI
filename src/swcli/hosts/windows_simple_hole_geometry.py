"""Bounded H8 BREP evidence; no selections, rollback, rebuild or geometry edits."""

from itertools import product
import math

from ..simple_hole import close, require, verify_metrics
from .windows import _com_value as read
from .windows_edge_geometry import observe_edge_geometry
from .windows_entity_geometry import _numbers
from .windows_entity_observation import _geometry, _identical
from .windows_feature_inspection import _integer, _boolean


def array(value, label, count=None):
    require(isinstance(value, (tuple, list)) and all(item is not None for item in value), label + " unavailable")
    require(len(value) <= 64 and (count is None or len(value) == count), label + " incomplete")
    return tuple(value)


def unique(app, values, label):
    for index, item in enumerate(values):
        require(not any(_identical(app, item, previous) for previous in values[:index]), label + " repeated identity")


def single_body(document):
    bodies = array(document.GetBodies2(-1, False), "all bodies", 1)
    body = bodies[0]
    require(_integer(read(body, "GetType"), "body type") == 0
            and _boolean(read(body, "IsSheetMetal"), "sheet metal") is False,
            "expected one solid including hidden bodies, without sheets or sheet metal")
    return body


def metrics(body):
    raw = _numbers(body.GetMassProperties(1.0), 12, "body mass properties")
    return dict(solid_body_count=1, volume_mm3=raw[3] * 1e9, surface_area_mm2=raw[4] * 1e6,
                centroid_mm=[v * 1000 for v in raw[:3]])


def vector(actual, target):
    return len(actual) == len(target) and all(close(a, b) for a, b in zip(actual, target))


def line_key(row):
    data = row["parameter_data"]
    return tuple(sorted(tuple(data[key]) for key in ("start_point_mm", "end_point_mm")))


def box_lines(thickness):
    vertices = tuple(product((-20, 20), (-15, 15), (0, thickness)))
    return [(a, b) for a in vertices for b in vertices if a < b
            and sum(x != y for x, y in zip(a, b)) == 1]


def same_line(first, second):
    return vector(first[0], second[0]) and vector(first[1], second[1])


def inspect_geometry(app, document, *, feature=None, target=None):
    """Require the complete box, two full openings and one exact owned wall.

    Cylinder axis is retained as an undirected native line, not labelled a cut
    direction. Entry/exit positions and outward plane normals prove material
    spans +Z. Extra faces, split cylinders, incomplete loops and unknown seams
    fail closed. GetArea remains approximate and is only corroborating evidence.
    """
    hole = feature is not None
    body = single_body(document)
    faces = array(read(body, "GetFaces"), "body faces", 7 if hole else 6)
    require(_integer(read(body, "GetFaceCount"), "face count") == len(faces), "face count mismatch")
    unique(app, faces, "faces")
    planes, walls = {}, []
    for face in faces:
        require(_identical(app, body, read(face, "GetBody")), "foreign face")
        row = _geometry(face)
        if row["surface_kind"] == "cylinder":
            walls.append((face, row))
            continue
        require(row["surface_kind"] == "plane", "unsupported surface")
        plane = row["surface_geometry"]["plane"]
        normal, point = plane["outward_normal"], plane["point_mm"]
        matches = [(axis, sign) for axis in range(3) for sign in (-1, 1)
                   if vector(normal, [sign if i == axis else 0 for i in range(3)])]
        require(len(matches) == 1 and matches[0] not in planes, "ambiguous outer plane")
        planes[matches[0]] = (face, row, point[matches[0][0]])
    require(len(planes) == 6 and len(walls) == int(hole), "wrong plane/cylinder topology")
    thickness = planes[(2, 1)][2]
    require(any(close(thickness, value) for value in (10, 25)) and (hole or close(thickness, 10)), "unsupported plate thickness")
    # Preserve the measured thickness; snap only after the explicit tolerance test.
    thickness = 10 if close(thickness, 10) else 25
    for axis in range(3):
        for sign in (-1, 1):
            face, row, position = planes[(axis, sign)]
            expected = sign * (20 if axis == 0 else 15) if axis < 2 else (0 if sign == -1 else thickness)
            require(close(position, expected), "outer plane position differs")
            expected_area = ((30 if axis == 0 else 40) * thickness if axis < 2
                             else 1200 - (9 * math.pi if hole else 0))
            require(close(row["area_mm2"], expected_area, max(1e-5, expected_area * 1e-7)), "outer face area differs")
    entry_face = planes[(2, -1)][0]
    if target is not None:
        require(_identical(app, target.body, body) and _identical(app, target.face, entry_face), "target is not the exact entry face")
    edges = array(read(body, "GetEdges"), "body edges")
    require(_integer(read(body, "GetEdgeCount"), "edge count") == len(edges), "incomplete edges")
    unique(app, edges, "edges")
    expected_lines = box_lines(thickness)
    matched, circles, seams = set(), [], []
    for edge in edges:
        require(_identical(app, body, read(edge, "GetBody")), "foreign edge")
        row = observe_edge_geometry(edge)
        if row["curve_kind"] == "line":
            endpoints = line_key(row)
            matches = [index for index, line in enumerate(expected_lines) if same_line(endpoints, line)]
            if matches:
                require(len(matches) == 1 and matches[0] not in matched, "duplicate outer edge")
                matched.add(matches[0])
            else:
                a, b = endpoints
                require(hole and close(a[2], 0) and close(b[2], thickness)
                        and vector(a[:2], b[:2]) and close(math.hypot(a[0] - 7, a[1] + 4), 3), "unknown extra edge")
                seams.append(edge)
        else:
            require(hole and row["curve_kind"] == "circle", "unexpected edge kind")
            data = row["parameter_data"]
            circle = row["curve_geometry"]["circle"]
            require(close(data["u_max_native"] - data["u_min_native"], 2 * math.pi, 1e-9)
                    and vector(data["start_point_mm"], data["end_point_mm"]), "not a full circular opening")
            require(close(circle["radius_mm"], 3) and vector(circle["center_mm"][:2], (7, -4))
                    and vector(circle["axis_direction"][:2], (0, 0))
                    and close(abs(circle["axis_direction"][2]), 1, 1e-9), "wrong opening geometry")
            circles.append((edge, circle))
    require(len(matched) == 12 and len(circles) == (2 if hole else 0)
            and len(seams) <= int(hole), "incomplete box/opening edges")
    measured = metrics(body)
    verify_metrics(measured, thickness, hole=hole)
    if not hole:
        for face, _, _ in planes.values():
            loops = array(read(face, "GetLoops"), "stock face loops", 1)
            require(read(loops[0], "IsOuter") is True
                    and _integer(read(loops[0], "GetEdgeCount"), "loop edges") == 4, "nonrectangular stock face")
        return dict(thickness_mm=thickness, metrics=measured), entry_face
    wall, wall_row = walls[0]
    require(_identical(app, read(wall, "GetFeature"), feature), "cylindrical wall belongs to another feature")
    cylinder = wall_row["surface_geometry"]["cylinder"]
    require(close(cylinder["radius_mm"], 3) and vector(cylinder["axis_point_mm"][:2], (7, -4))
            and vector(cylinder["axis_direction"][:2], (0, 0))
            and close(abs(cylinder["axis_direction"][2]), 1, 1e-9), "wrong cylinder geometry")
    require(close(wall_row["area_mm2"], 6 * math.pi * thickness, 1e-5), "incomplete cylindrical wall area")
    opening_centers = []
    for sign, z in ((-1, 0), (1, thickness)):
        cap = planes[(2, sign)][0]
        matches = [(edge, circle) for edge, circle in circles if close(circle["center_mm"][2], z)]
        require(len(matches) == 1, "missing entry or exit")
        edge, circle = matches[0]
        adjacent = array(read(edge, "GetTwoAdjacentFaces2"), "opening adjacency", 2)
        require(sum(_identical(app, item, cap) for item in adjacent) == 1
                and sum(_identical(app, item, wall) for item in adjacent) == 1, "opening does not join wall and cap")
        loops = array(read(cap, "GetLoops"), "cap loops", 2)
        inner = [loop for loop in loops if _boolean(read(loop, "IsOuter"), "outer loop") is False]
        outer = [loop for loop in loops if read(loop, "IsOuter") is True]
        require(len(inner) == len(outer) == 1 and _integer(read(inner[0], "GetEdgeCount"), "inner edges") == 1
                and _integer(read(outer[0], "GetEdgeCount"), "outer edges") == 4, "unsupported cap loop structure")
        loop_edges = array(read(inner[0], "GetEdges"), "inner loop edges", 1)
        require(_identical(app, loop_edges[0], edge), "inner loop is not the full opening edge")
        opening_centers.append(circle["center_mm"])
    for seam in seams:
        adjacent = array(read(seam, "GetTwoAdjacentFaces2"), "seam adjacency", 2)
        require(all(_identical(app, item, wall) for item in adjacent), "unknown seam ownership")
    require(_identical(app, body, single_body(document)), "body changed during geometry observation")
    return dict(thickness_mm=thickness, entry_center_mm=opening_centers[0], exit_center_mm=opening_centers[1],
                radius_mm=cylinder["radius_mm"], native_axis_direction=cylinder["axis_direction"],
                face_count=len(faces), circular_openings=len(circles), outer_line_count=len(matched),
                seam_count=len(seams), wall_owned_by_feature=True, metrics=measured), entry_face
