"""Fail-closed K20 topology reader; no selection, repair, rounding or setters.

New region/loop/edge paths are candidate checks, not a calibrated native claim.
Any unreadable interface, split circle/cylinder or ambiguous native identity fails.
"""
import math

from ..three_hole_plate import near, verify_metrics
from .native_trace import native_call
from .windows import _com_value, _dispatch
from .windows_contours import _mm, _point
from .windows_edge_geometry import observe_edge_with_curve
from .windows_entity_observation import observe_part_faces_with_handles
from .windows_feature_depth_profiles import _profile_transform
from .windows_feature_inspection import _FeatureError, _integer, _same
from .windows_shell_geometry import matches_faces
from .windows_two_hole_plate import edges


def read(obj, member):
    return native_call("three-hole-observation", member, lambda: _com_value(obj, member))


def checked(condition, message):
    if not condition:
        raise RuntimeError("K20: " + message)


def array(value, label, limit=32):
    checked(isinstance(value, (list, tuple)) and 0 < len(value) <= limit
            and all(v is not None for v in value), label + " unavailable or out of bounds")
    return tuple(_dispatch(v) for v in value)


def _region_identity(region):
    import pythoncom
    identity = region._oleobj_.QueryInterface(pythoncom.IID_IUnknown)
    checked(identity is not None, "missing region IUnknown")
    return identity


def distinct(app, objects, label):
    for i, item in enumerate(objects):
        for j, old in enumerate(objects[:i]):
            pair = f"{label}[{i},{j}]"
            status = _integer(app.IsSame(item, old), f"IsSame {pair}")
            if status == 2 and label == "regions":
                # Only compare live region proxies from this one GetSketchRegions
                # call. Keep both canonical references alive through comparison.
                left, right = _region_identity(item), _region_identity(old)
                equal = left == right
                checked(type(equal) is bool and (right == left) is equal,
                        pair + " ambiguous region IUnknown")
                checked(not equal, pair + " repeats an object")
                continue
            if status not in (0, 1):
                raise _FeatureError(
                    "FeatureObservationUnavailable",
                    f"native identity is unreadable: {pair} IsSame={status}",
                )
            checked(status == 0, pair + " repeats an object")


def matching_index(app, item, objects, label):
    matches = [i for i, other in enumerate(objects) if _same(app, item, other)]
    checked(len(matches) == 1, label + " does not have one exact owner")
    return matches[0]


def segment_key(segment, expected):
    checked(read(segment, "ConstructionGeometry") is False, "construction geometry")
    kind = read(segment, "GetType")
    checked(type(kind) is int and kind in (0, 1), "unsupported segment type")
    if kind == 0:
        a, b = (_point(segment, key) for key in ("GetStartPoint2", "GetEndPoint2"))
        matches = [i for i, (p, q) in enumerate(edges(expected)) if any(
            max(math.dist(a, x), math.dist(b, y)) <= 1e-6 for x, y in ((p, q), (q, p)))]
        checked(len(matches) == 1, "wrong frame edge")
        return ("line", matches[0])
    circle = read(segment, "IsCircle")
    checked(type(circle) in (bool, int) and circle == 1, "partial circle")
    center, radius = _point(segment, "GetCenterPoint2"), _mm(read(segment, "GetRadius"))
    matches = [i for i, h in enumerate(expected.holes)
               if math.dist(center, h.center_mm) <= 1e-6 and near(radius, h.radius_mm, 1e-6)]
    checked(len(matches) == 1, "unexpected circle")
    return ("circle", matches[0])


def observe_sketch(app, sketch, expected):
    checked(read(sketch, "Is3D") is False, "expected a 2D sketch")
    identity = (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0)
    checked(all(near(a, b, 1e-9) for a, b in zip(_profile_transform(sketch), identity)),
            "unsupported sketch frame")
    segments = array(read(sketch, "GetSketchSegments"), "segments", 7)
    contours = array(read(sketch, "GetSketchContours"), "contours", 4)
    checked(len(segments) == 7 and len(contours) == 4, "expected seven segments and four contours")
    distinct(app, segments, "segments")
    distinct(app, contours, "contours")
    keys = []
    for s in segments:
        checked(_same(app, read(s, "GetSketch"), sketch), "cross-sketch segment")
        keys.append(segment_key(s, expected))
    checked(len(set(keys)) == 7, "duplicate geometric boundary")
    used = set()
    for contour in contours:
        checked(read(contour, "IsClosed") is True, "open contour")
        members = array(read(contour, "GetSketchSegments"), "contour segments", 4)
        indices = [matching_index(app, s, segments, "contour segment") for s in members]
        checked(len(set(indices)) == len(indices) and not used.intersection(indices), "reused contour segment")
        group = {keys[i] for i in indices}
        checked(group == {("line", i) for i in range(4)}
                or (len(group) == 1 and next(iter(group))[0] == "circle"), "mixed or incomplete contour")
        used.update(indices)
    checked(len(used) == 7, "unowned segment")
    regions = observe_regions(app, sketch, expected)
    return dict(passed=True, segment_count=7, closed_contours=4, material_region_count=1,
                observed_region_count=regions)


def edge_shape(edge):
    row, curve = observe_edge_with_curve(edge)
    p = row["parameter_data"]
    low, high = p["u_min_native"], p["u_max_native"]
    # ICurveParamData.Sense=False supplies negative edge parameter space.
    # Evaluate2 and GetLength3 take increasing underlying curve parameters.
    sense = p["curve_and_edge_same_direction"]
    checked(type(sense) is bool, "invalid edge sense")
    from .windows_entity_geometry import _numbers
    import struct

    def evaluate(u):
        raw = native_call("three-hole-observation", "ICurve.Evaluate2", lambda: curve.Evaluate2(u, 0))
        checked(isinstance(raw, (list, tuple)) and len(raw) == 4 and type(raw[3]) is float,
                "invalid curve evaluation payload")
        checked(struct.unpack("<ii", struct.pack("<d", raw[3]))[0] == 1, "curve evaluation failed")
        return tuple(v * 1000 for v in _numbers(raw[:3], 3, "Evaluate2"))

    if row["curve_kind"] == "line":
        # Region edge U may be centered while the line origin is an endpoint.
        # Project in the line frame, but still require the native trim span.
        line = row["curve_geometry"]["line"]
        root, direction = line["root_point_mm"], line["direction"]
        # LineParams supplies a point on the line, not necessarily Evaluate2(0).
        mid = (low + high) / 2
        anchor = evaluate(mid)
        offset = math.fsum((x - r) * v for x, r, v in zip(anchor, root, direction))
        checked(math.dist(anchor, [r + offset * v for r, v in zip(root, direction)]) <= 1e-6,
                "evaluation origin off native line")
        bounds = sorted(math.fsum((x - r) * v for x, r, v in zip(point, anchor, direction))
                        for point in (p["start_point_mm"], p["end_point_mm"]))
        checked(near(bounds[1] - bounds[0], (high - low) * 1000, 1e-6),
                "trim endpoints differ from native line span")
        low, high = mid + bounds[0] / 1000, mid + bounds[1] / 1000
    elif not sense:
        low, high = -high, -low
    points = [evaluate(low), evaluate(high)]
    checked(any(max(math.dist(points[0], a), math.dist(points[1], b)) <= 1e-6
                for a, b in ((p["start_point_mm"], p["end_point_mm"]),
                             (p["end_point_mm"], p["start_point_mm"]))), f"trim endpoints differ: {row['curve_kind']} sense={sense} u=({low},{high}) "
                f"evaluated_mm={points} native_mm={(p['start_point_mm'], p['end_point_mm'])}")
    length = native_call("three-hole-observation", "ICurve.GetLength3", lambda: curve.GetLength3(low, high))
    checked(type(length) in (int, float) and math.isfinite(length) and length > 0, "invalid trimmed edge length")
    row["length_mm"] = length * 1000
    return row


def edge_key(edge, expected, z):
    row = edge_shape(edge)
    if row["curve_kind"] == "line":
        p = row["parameter_data"]
        a, b = p["start_point_mm"], p["end_point_mm"]
        candidates = [i for i, (x, y) in enumerate(edges(expected)) if any(
            max(math.dist(a, (*v, z)), math.dist(b, (*w, z))) <= 1e-6
            and near(row["length_mm"], math.dist(v, w), 1e-6)
            for v, w in ((x, y), (y, x)))]
        checked(len(candidates) == 1, "wrong trimmed frame edge")
        return ("line", candidates[0])
    checked(row["curve_kind"] == "circle", "unknown loop curve")
    g = row["curve_geometry"]["circle"]
    axis = g["axis_direction"]
    checked(near(axis[0], 0, 1e-8) and near(axis[1], 0, 1e-8) and near(abs(axis[2]), 1, 1e-8),
            "wrong circle axis")
    candidates = [i for i, h in enumerate(expected.holes)
                  if math.dist(g["center_mm"], (*h.center_mm, z)) <= 1e-6
                  and near(g["radius_mm"], h.radius_mm, 1e-6)
                  and near(row["length_mm"], math.tau * h.radius_mm, 1e-5)]
    checked(len(candidates) == 1, "wrong or partial trimmed hole edge")
    return ("circle", candidates[0])


def boundary(app, loops, expected, z):
    distinct(app, loops, "loops")
    result, all_edges = {}, []
    for loop in loops:
        outer = read(loop, "IsOuter")
        checked(type(outer) is bool, "nonboolean loop role")
        members = array(read(loop, "GetEdges"), "loop edges", 4)
        distinct(app, members, "loop edges")
        keys = [edge_key(e, expected, z) for e in members]
        checked(len(keys) == len(set(keys)), "duplicate boundary geometry")
        if set(keys) == {("line", i) for i in range(4)}:
            name = "frame"
        else:
            checked(len(keys) == 1 and keys[0][0] == "circle", "unknown boundary")
            name = keys[0][1]
        checked(name not in result, "repeated boundary")
        result[name] = (outer, members)
        all_edges.extend(members)
    distinct(app, all_edges, "boundary edges")
    return result


def is_material(rows):
    return set(rows) == {"frame", 0, 1, 2} and rows["frame"][0] is True and all(
        rows[i][0] is False for i in range(3))


def observe_regions(app, sketch, expected):
    regions = array(read(sketch, "GetSketchRegions"), "regions", 4)
    distinct(app, regions, "regions")
    material, disks = 0, set()
    for region in regions:
        checked(_same(app, read(region, "Sketch"), sketch), "region belongs to another sketch")
        loops, current = [], read(region, "GetFirstLoop")
        while current is not None:
            checked(len(loops) < 4, "loop traversal limit")
            current = _dispatch(current)
            checked(not any(_same(app, current, old) for old in loops), "loop traversal cycle")
            loops.append(current)
            current = read(current, "GetNext")
        checked(bool(loops), "empty region")
        rows = boundary(app, loops, expected, 0)
        if is_material(rows):
            material += 1
        else:
            checked(len(rows) == 1 and next(iter(rows)) in (0, 1, 2), "unexplained region")
            index = next(iter(rows))
            checked(rows[index][0] is True and index not in disks, "duplicate or inverted disk region")
            disks.add(index)
    checked(material == 1, "no unique rectangle-minus-three-circles material region")
    return len(regions)


def observe_solid(app, document, metrics, expected):
    verify_metrics(metrics, expected)
    bodies = array(document.GetBodies2(-1, False), "all bodies", 1)
    body_type = read(bodies[0], "GetType")
    checked(type(body_type) is int and body_type == 0, "not exactly one solid")
    observation, bindings = observe_part_faces_with_handles(app, document)
    checked(observation["ok"] and not observation.get("warnings") and len(bindings) == 9,
            "incomplete nine-face observation")
    rows = observation["faces"]
    checked(len(rows) == 9 and all(_same(app, b.body, bodies[0]) for b in bindings), "foreign face body")
    planes = [r for r in rows if r["surface_kind"] == "plane"]
    walls = [i for i, r in enumerate(rows) if r["surface_kind"] == "cylinder"]
    area = expected.area_mm2
    checked(len(walls) == 3 and matches_faces(planes, (
        (0, -1, -20, 300), (0, 1, 20, 300), (1, -1, -15, 400), (1, 1, 15, 400),
        (2, -1, 0, area), (2, 1, 10, area))), "wrong planar boundaries")
    ends = {}
    for index, row in enumerate(rows):
        if row["surface_kind"] != "plane":
            continue
        face = bindings[index].face
        normal = row["surface_geometry"]["plane"]["outward_normal"]
        loops = array(read(face, "GetLoops"), "face loops", 4)
        count = read(face, "GetLoopCount")
        checked(type(count) is int and count == len(loops), "incomplete face loops")
        if abs(normal[2]) > .5:
            z = 0 if normal[2] < 0 else 10
            checked(z not in ends and len(loops) == 4, "duplicate or incomplete end face")
            classified = boundary(app, loops, expected, z)
            checked(is_material(classified), "end face is not one outer plus three inner loops")
            ends[z] = (face, classified)
        else:
            checked(len(loops) == 1 and read(loops[0], "IsOuter") is True, "unexpected side loops")
    checked(set(ends) == {0, 10}, "missing end faces")
    used = set()
    for hindex, hole in enumerate(expected.holes):
        candidates = []
        for index in walls:
            row = rows[index]
            g = row["surface_geometry"]["cylinder"]
            a = g["axis_direction"]
            if (near(a[0], 0, 1e-8) and near(a[1], 0, 1e-8) and near(abs(a[2]), 1, 1e-8)
                    and math.dist(g["axis_point_mm"][:2], hole.center_mm) <= 1e-6
                    and near(g["radius_mm"], hole.radius_mm, 1e-6)
                    and near(row["area_mm2"], math.tau * hole.radius_mm * 10, 1e-4)):
                candidates.append(index)
        checked(len(candidates) == 1 and candidates[0] not in used, "missing or split hole wall")
        index = candidates[0]
        used.add(index)
        wall = bindings[index].face
        checked(rows[index]["surface_geometry"]["face_normal_opposes_surface"] is True,
                "cylinder is not inward-facing cavity")
        wall_edges = array(read(wall, "GetEdges"), "wall edges", 3)
        distinct(app, wall_edges, "wall edges")
        rims = []
        for z, (end, classified) in ends.items():
            rim = classified[hindex][1][0]
            matching_index(app, rim, wall_edges, "hole rim")
            adjacent = array(read(rim, "GetTwoAdjacentFaces2"), "rim adjacency", 2)
            checked(len(adjacent) == 2, "incomplete rim adjacency")
            distinct(app, adjacent, "rim adjacent faces")
            matching_index(app, wall, adjacent, "hole wall")
            matching_index(app, end, adjacent, "end face")
            rims.append(rim)
        # A single optional seam may connect the two complete rims. Unknown splits fail.
        extra = [e for e in wall_edges if not any(_same(app, e, rim) for rim in rims)]
        checked(len(extra) <= 1, "unexplained wall boundary")
        for seam in extra:
            shape = edge_shape(seam)
            p = shape["parameter_data"]
            a, b = p["start_point_mm"], p["end_point_mm"]
            checked(shape["curve_kind"] == "line" and near(shape["length_mm"], 10, 1e-6)
                    and near(a[0], b[0], 1e-6) and near(a[1], b[1], 1e-6)
                    and near(math.dist(a[:2], hole.center_mm), hole.radius_mm, 1e-6)
                    and all(near(v, z, 1e-6) for v, z in zip(sorted((a[2], b[2])), (0, 10))),
                    "wall seam does not span full depth")
            adjacent = array(read(seam, "GetTwoAdjacentFaces2"), "seam adjacency", 2)
            checked(len(adjacent) == 2 and all(_same(app, f, wall) for f in adjacent), "foreign seam adjacency")
    return dict(face_count=9, through_hole_count=3, end_face_inner_loops=3, topology_verified=True)
