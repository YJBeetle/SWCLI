"""Bounded R13 geometric observations used before and after a single cut."""
import math

from .. import revcut
from .native_trace import native_call
from .windows import _com_value as get, _dispatch
from .windows_edge_geometry import observe_edge_geometry
from .windows_entity_geometry import observe_surface_geometry


def require(ok, message):
    if not ok:
        raise ValueError(message)


CORNERS = ((2., -5., 0.), (12., -5., 0.), (12., 15., 0.), (2., 15., 0.))


def objects(raw):
    require(isinstance(raw, (list, tuple)) and 0 < len(raw) <= 16 and all(v is not None for v in raw),
            "invalid native array")
    return [_dispatch(v) for v in raw]


def pair(app, a, b):
    require(a is not None and b is not None, "missing native object")
    return [app.IsSame(a, b), app.IsSame(b, a)]


def same(values):
    require(all(type(v) is int and v in (0, 1) for v in values) and values[0] == values[1],
            "unsupported or asymmetric IsSame")
    return values[0] == 1


def edge_index(row):
    require(row["curve_kind"] == "line", "nonlinear region boundary")
    start, end = (row["parameter_data"][k] for k in ("start_point_mm", "end_point_mm"))
    matches = [i for i, p in enumerate(CORNERS) if any(
        math.dist(a, p) <= 1e-6 and math.dist(b, CORNERS[(i + 1) % 4]) <= 1e-6
        for a, b in ((start, end), (end, start)))]
    require(len(matches) == 1, "unexpected region edge endpoints")
    return matches[0]


def topology(app, sketch, evidence):
    segments = objects(get(sketch, "GetSketchSegments"))
    require(len(segments) == 7, "unexpected segment count")
    rows = evidence["segments"] = []
    for segment in segments:
        rows.append(dict(construction=get(segment, "ConstructionGeometry"), kind=get(segment, "GetType"),
                         owner=pair(app, get(segment, "GetSketch"), sketch)))
    raw_contours = get(sketch, "GetSketchContours")
    raw_regions = get(sketch, "GetSketchRegions")
    for key, raw in (("contours", raw_contours), ("regions", raw_regions)):
        evidence[key] = dict(native_type=type(raw).__name__,
                             count=len(raw) if isinstance(raw, (list, tuple)) else None)
    contours = objects(raw_contours)
    regions = objects(raw_regions)
    require(len(contours) == len(regions) == 1, "one native contour and one native region required")
    contour, region = contours[0], regions[0]
    evidence["closed"] = get(contour, "IsClosed")
    members = objects(get(contour, "GetSketchSegments"))
    evidence["member_count"] = len(members)
    evidence["membership"] = [[pair(app, member, original) for original in segments] for member in members]
    evidence["region_owner"] = pair(app, get(region, "Sketch"), sketch)
    loop = get(region, "GetFirstLoop")
    require(loop is not None, "no region loop")
    loop = _dispatch(loop)
    evidence["outer"] = get(loop, "IsOuter")
    evidence["has_next"] = get(loop, "GetNext") is not None
    edges = objects(get(loop, "GetEdges"))
    evidence["edge_count"] = len(edges)
    boundary = evidence["edges"] = []
    for edge in edges:
        boundary.append(observe_edge_geometry(edge))

    require(all(type(row["construction"]) is bool and type(row["kind"]) is int and
                row["kind"] == 0 and same(row["owner"]) for row in rows), "invalid source line ownership")
    wanted = [i for i, row in enumerate(rows) if not row["construction"]]
    require(evidence["closed"] is True and len(members) == len(wanted) == 4, "not one closed four-line contour")
    resolved = []
    for identities in evidence["membership"]:
        hits = [i for i, values in enumerate(identities) if same(values)]
        require(len(hits) == 1, "contour member lacks unique native source")
        resolved.extend(hits)
    require(sorted(resolved) == wanted, "contour differs from the four original profile segments")
    require(same(evidence["region_owner"]) and evidence["outer"] is True and not evidence["has_next"],
            "expected one outer loop in original sketch")
    require(sorted(edge_index(row) for row in boundary) == [0, 1, 2, 3], "region differs from fixed rectangle")
    evidence["topology_verified"] = True


def near(actual, expected):
    return type(actual) in (float, int) and math.isclose(actual, expected, rel_tol=0, abs_tol=1e-7)


def verify_stock(rows, metrics):
    revcut.verify_metrics(metrics)
    require(len(rows) == 3, "expected two caps and one cylindrical wall")
    planes = sorted((r["plane"] for r in rows if "plane" in r), key=lambda p: p["point_mm"][1])
    walls = [r["cylinder"] for r in rows if "cylinder" in r]
    require(len(planes) == 2 and len(walls) == 1, "unexpected stock topology")
    for plane, y, sign in zip(planes, (-10, 20), (-1, 1)):
        require(near(plane["point_mm"][1], y) and
                all(near(v, t) for v, t in zip(plane["outward_normal"], (0, sign, 0))), "cap mismatch")
    wall = walls[0]
    require(near(wall["radius_mm"], 15) and
            all(near(wall["axis_point_mm"][i], 0) and near(wall["axis_direction"][i], 0)
                for i in (0, 2)) and any(near(wall["axis_direction"][1], sign) for sign in (1, -1)),
            "cylinder offset, axis or radius mismatch")


def check_stock(body, metrics):
    faces = get(body, "GetFaces")
    require(isinstance(faces, (tuple, list)) and len(faces) == get(body, "GetFaceCount") == 3,
            "stock face count")
    rows = []
    for face in faces:
        surface = get(face, "GetSurface")
        plane, cylinder = get(surface, "IsPlane"), get(surface, "IsCylinder")
        require(type(plane) is bool and type(cylinder) is bool and plane != cylinder, "unknown surface")
        rows.append(observe_surface_geometry(face, surface, "plane" if plane else "cylinder"))
    verify_stock(rows, metrics)


LEVELS = (-7., -2., 5., 12., 17.)
RAYS = tuple((radius, angle) for radius in (1., 7., 13.5)
             for angle in (10, 45, 80, 100, 135, 170, 210, 260, 280, 350))


def origin(radius, angle):
    theta = math.radians(angle)
    return radius * math.cos(theta) / 1000, -.020, -radius * math.sin(theta) / 1000


def classify(count, raw, *, cut):
    require(type(count) is int and count > 0 and isinstance(raw, (list, tuple)) and
            len(raw) == 9 * count, "unexpected intersection array")
    hits = [[] for _ in RAYS]
    for start in range(0, len(raw), 9):
        row = raw[start:start + 9]
        require(all(type(v) in (float, int) and math.isfinite(v) for v in row), "non-finite hit")
        body, index, kind, x, y, z, nx, ny, nz = row
        require(body == 0 and int(index) == index and 0 <= index < len(RAYS) and
                kind in (17, 33), "unexpected body, ray or hit flags")
        px, _, pz = origin(*RAYS[int(index)])
        sign = -1 if kind == 17 else 1
        require(max(abs(x-px), abs(z-pz)) <= 1e-9 and
                max(abs(nx), abs(ny-sign), abs(nz)) <= 1e-8, "wrong hit coordinates or normal")
        hits[int(index)].append((y * 1000, sign))
    masks = []
    for (radius, angle), group in zip(RAYS, hits):
        group.sort()
        cavity = cut and 2 < radius < 12 and 0 < angle < 90
        expected = [-10., -5., 15., 20.] if cavity else [-10., 20.]
        require(len(group) == len(expected) and all(
            abs(y - expected[i]) <= 1e-6 and sign == (-1 if i % 2 == 0 else 1)
            for i, (y, sign) in enumerate(group)), "axial material intervals differ")
        masks.append([sum(y < level for y, _ in group) % 2 == 1 for level in LEVELS])
    return masks


def axial_observation(doc, body, result, *, cut):
    from .windows_dimensions import _variant
    bases = tuple(c for ray in RAYS for c in origin(*ray))
    directions = (0., 1., 0.) * len(RAYS)
    ext = get(doc, "Extension")
    result.update(levels_mm=LEVELS, rays_mm_deg=RAYS, origins_m=bases)
    count = result["count"] = native_call("revcut-read", "RayIntersections", lambda:
        ext.RayIntersections(_variant("dispatch-array", (body,)),
                             _variant("double-array", bases), _variant("double-array", directions),
                             5, 1e-8, 1e-7, True))
    raw = get(doc, "GetRayIntersectionsPoints")
    result["raw"] = raw if isinstance(raw, (tuple, list)) else str(type(raw))
    result["material"] = classify(count, raw, cut=cut)
