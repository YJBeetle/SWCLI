"""Strict F17 analytic boundary/adjacency/tangency observer on the resident STA.

No fallback by volume, array order or name. Every native shape/type mismatch is
fatal. Tolerances are candidate limits, not a claim of Windows calibration.
"""
import math

from ..fillet_radius_contract import BOX_CORNERS, area, close, expected_edges, vector, volume
from .native_trace import native_call
from .windows import _com_value
from .windows_edge_geometry import observe_edge_geometry
from .windows_edge_observation import observe_part_edges_with_handles
from .windows_entity_geometry import _numbers
from .windows_entity_observation import _identical, _single_body, observe_part_faces_with_handles
from .windows_feature_inspection import _FeatureError, _same, _state

PLANES = {"x-": ([-1, 0, 0], 20), "x+": ([1, 0, 0], 20),
          "y-": ([0, -1, 0], 15), "y+": ([0, 1, 0], 15),
          "z-": ([0, 0, -1], 0), "z+": ([0, 0, 1], 10)}


def require(condition, message):
    if not condition:
        raise _FeatureError("FilletEditGeometryMismatch", message)


def call(name, function):
    return native_call("fillet-radius-geometry", name, function)


def adjacent_faces(app, edge, body):
    faces = call("IEdge.GetTwoAdjacentFaces2", lambda: _com_value(edge, "GetTwoAdjacentFaces2"))
    require(isinstance(faces, (tuple, list)) and len(faces) == 2 and all(f is not None for f in faces),
            "edge must have exactly two non-null adjacent faces")
    require(not _identical(app, faces[0], faces[1]) and all(
        _identical(app, body, _com_value(f, "GetBody")) for f in faces), "adjacent face identity/body differs")
    return tuple(faces)


def _plane_role(geometry):
    p = geometry["plane"]
    normal = p["outward_normal"]
    offset = sum(a*b for a, b in zip(normal, p["point_mm"]))
    roles = [key for key, (n, d) in PLANES.items() if vector(normal, n, 1e-7) and close(offset, d)]
    require(len(roles) == 1, "plane normal or position differs")
    return roles[0]


def _point_normal(face, point, normal):
    closest = _numbers(call("IFace2.GetClosestPointOn", lambda: face.GetClosestPointOn(
        *(p / 1000 for p in point))), 5, "GetClosestPointOn")
    surface = _com_value(face, "GetSurface")
    sample = _numbers(call("ISurface.Evaluate(0,0)", lambda: surface.Evaluate(
        closest[3], closest[4], 0, 0)), 6, "Evaluate")
    sense = _com_value(face, "FaceInSurfaceSense")
    require(type(sense) is bool, "face sense is not boolean")
    outward = [-v for v in sample[3:]] if sense else sample[3:]
    require(vector([v*1000 for v in closest[:3]], point)
            and vector([v*1000 for v in sample[:3]], point)
            and vector(outward, normal, 1e-7), "surface point or outward tangent normal differs")


def _endpoints(row, ends):
    p = row["parameter_data"]
    actual = [p["start_point_mm"], p["end_point_mm"]]
    return (all(vector(a, b) for a, b in zip(actual, ends))
            or all(vector(a, b) for a, b in zip(actual, reversed(ends))))


def _curve(row, ends, kind, radius, sign=1, sy=None):
    sx = sign
    if sy is None:
        sy = sign
    require(row["curve_kind"] == kind and _endpoints(row, ends), "edge endpoints/type differ")
    geometry = row["curve_geometry"]
    require(geometry["available"] is True, "analytic curve is unavailable")
    if kind == "circle":
        circle = geometry["circle"]
        center = [sx*(20-radius), sy*(15-radius), ends[0][2]]
        require(close(circle["radius_mm"], radius) and vector(circle["center_mm"], center)
                and (vector(circle["axis_direction"], [0, 0, 1], 1e-7)
                     or vector(circle["axis_direction"], [0, 0, -1], 1e-7)), "arc center/radius/axis differs")
    else:
        line = geometry["line"]
        direction = line["direction"]
        delta = [b-a for a, b in zip(*ends)]
        length = math.hypot(*delta)
        require(vector(direction, [v/length for v in delta], 1e-7)
                or vector(direction, [-v/length for v in delta], 1e-7), "line direction differs")
        relative = [p-r for p, r in zip(ends[0], line["root_point_mm"])]
        along = sum(a*b for a, b in zip(relative, direction))
        require(vector(relative, [along*v for v in direction]), "untrimmed line is displaced")


def observe_fillet_geometry(app, document, radius, *, paired=False, first_corner=(1, 1), second_corner=(-1, -1)):
    require(type(paired) is bool, "explicit fillet layout required")
    try:
        expected = expected_edges(radius, paired=paired, first_corner=first_corner, second_corner=second_corner)
    except ValueError as exc:
        raise _FeatureError("FilletEditGeometryMismatch", str(exc)) from exc
    proof, _ = _observe(app, document, radius, paired, (first_corner, second_corner, expected))
    return proof


def observe_existing_pair(app, document, radius):
    """Recover an unordered pair in the same traversal used to verify the boundary."""
    return _observe(app, document, radius, True)


def _observe(app, document, radius, paired, layout=None):
    before, edit, foreground = _state(app, document)
    faces, fb = observe_part_faces_with_handles(app, document)
    if layout is None:
        require(faces["ok"] is True and faces["face_count"] == len(faces["faces"]) == len(fb) == 8,
                "complete paired face observation required")
        axes = []
        for row in faces["faces"]:
            if row["surface_kind"] == "cylinder":
                require(row["surface_geometry"]["available"] is True, "unsupported cylinder geometry")
                axes.append(row["surface_geometry"]["cylinder"]["axis_point_mm"][:2])
        found = [(x, y) for x, y in BOX_CORNERS
                 if any(vector(point, [x*(20-radius), y*(15-radius)]) for point in axes)]
        require(len(axes) == len(found) == 2, "expected two distinct rounded corners")
        first_corner, second_corner = found
        expected = expected_edges(radius, paired=True, first_corner=first_corner, second_corner=second_corner)
    else:
        first_corner, second_corner, expected = layout
    corners = {"round": first_corner}
    if paired:
        corners["round-"] = second_corner
    face_count = len(PLANES) + len(corners)
    vertex_count = 2 * face_count - 4
    edges, eb = observe_part_edges_with_handles(app, document)
    require(faces["ok"] is True and edges["ok"] is True
            and faces["face_count"] == len(faces["faces"]) == len(fb) == face_count
            and edges["edge_count"] == len(edges["edges"]) == len(eb) == len(expected),
            "complete fillet face/edge observation required")
    body = _single_body(document)
    roles = {}
    for row, binding in zip(faces["faces"], fb):
        require(_identical(app, binding.body, body), "face belongs to another solid")
        geometry = row["surface_geometry"]
        require(geometry["available"] is True, "unsupported face geometry")
        if row["surface_kind"] == "plane":
            role = _plane_role(geometry)
        else:
            require(row["surface_kind"] == "cylinder", "non-analytic fillet face")
            cylinder = geometry["cylinder"]
            matches = [name for name, (sx, sy) in corners.items()
                       if vector(cylinder["axis_point_mm"][:2], [sx*(20-radius), sy*(15-radius)])]
            require(len(matches) == 1 and close(cylinder["radius_mm"], radius)
                    and (vector(cylinder["axis_direction"], [0, 0, 1], 1e-7)
                         or vector(cylinder["axis_direction"], [0, 0, -1], 1e-7)), "cylinder parameters differ")
            role = matches[0]
        require(role not in roles, "duplicate/split analytic face")
        roles[role] = binding.face
    require(set(roles) == set(PLANES) | set(corners), "incomplete analytic face roles")
    seen, vertices = set(), {}
    for row, binding in zip(edges["edges"], eb):
        require(_identical(app, binding.body, body), "edge belongs to another solid")
        matches = [item for item in expected if _endpoints(row, item[1])]
        require(len(matches) == 1 and matches[0][0] not in seen, "missing/ambiguous/repeated boundary edge")
        role, ends, adjacency, kind = matches[0]
        seen.add(role)
        sx, sy = corners["round-" if "round-" in adjacency else "round"]
        _curve(row, ends, kind, radius, sx, sy)
        native_adjacent = adjacent_faces(app, binding.edge, body)
        actual = []
        for face in native_adjacent:
            matches = [key for key, candidate in roles.items() if _identical(app, face, candidate)]
            require(len(matches) == 1, "adjacent face not in complete face set")
            actual.extend(matches)
        require(len(set(actual)) == 2 and set(actual) == adjacency, "edge-face adjacency differs")
        if kind == "circle":
            # Probe the trimmed edge, not its untrimmed curve. The exact minor
            # midpoint must belong; the complementary arc must not. No native
            # U interval/Sense interpretation or guessed length API is used.
            inset = radius - radius/math.sqrt(2)
            midpoint = [sx*(20-inset), sy*(15-inset), ends[0][2]]
            closest = call("IEdge.GetClosestPointOn", lambda: binding.edge.GetClosestPointOn(
                *(p/1000 for p in midpoint)))
            require(isinstance(closest, (tuple, list)) and len(closest) == 5, "edge closest-point shape differs")
            xyz = _numbers(closest[:3], 3, "edge closest point")
            require(vector([v*1000 for v in xyz], midpoint), "trimmed quarter-circle midpoint absent")
        native_ends = set()
        for member in ("GetStartVertex", "GetEndVertex"):
            vertex = call("IEdge." + member, lambda m=member: _com_value(binding.edge, m))
            require(vertex is not None, "boundary vertex absent")
            point = _numbers(_com_value(vertex, "GetPoint"), 3, "vertex point")
            positions = [tuple(end) for end in ends if vector([v*1000 for v in point], end)]
            require(len(positions) == 1 and positions[0] not in native_ends, "vertex differs or repeats")
            position = positions[0]
            native_ends.add(position)
            if position in vertices:
                require(_identical(app, vertex, vertices[position]), "split boundary vertex")
            else:
                require(not any(_identical(app, vertex, old) for old in vertices.values()),
                        "vertex shared by distinct positions")
                vertices[position] = vertex
    require(len(seen) == len(expected) and len(vertices) == vertex_count, "complete boundary vertex/edge count differs")
    samples = 0
    for corner, (sx, sy) in corners.items():
        for axis, sign, xy, normal in (("x", sx, [20*sx, (15-radius)*sy], [sx, 0, 0]),
                                       ("y", sy, [(20-radius)*sx, 15*sy], [0, sy, 0])):
            suffix = "+" if sign == 1 else "-"
            for z in (1, 5, 9):
                point = [*xy, z]
                _point_normal(roles[axis+suffix], point, normal)
                _point_normal(roles[corner], point, normal)
                samples += 1
    mass = call("IBody2.GetMassProperties", lambda: body.GetMassProperties(1.0))
    require(isinstance(mass, (tuple, list)) and len(mass) >= 5, "mass properties unavailable")
    require(close(mass[3], volume(radius, paired=paired)/1e9, 1e-14)
            and close(mass[4], area(radius, paired=paired)/1e6, 1e-11),
            "analytic volume or surface area differs")
    after, final_edit, final_foreground = _state(app, document)
    require(before == after and _same(app, edit, final_edit) and _same(app, foreground, final_foreground),
            "geometry observation changed document state")
    proof = dict(radius_mm=radius, volume_mm3=mass[3]*1e9, area_mm2=mass[4]*1e6,
                face_count=face_count, edge_count=len(seen), vertex_count=len(vertices), tangent_sample_count=samples,
                complete=True, adjacency_verified=True, tangency_verified=True)
    return proof, frozenset(corners.values())
