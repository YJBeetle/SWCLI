"""Verify a downstream through cut using native ownership and complete rims."""
import math

from .. import loft_through_cut as contract
from ..cut_end import THROUGH_ALL
from .native_trace import native_call
from .windows import _com_value as read
from .windows_cylinder_chamfer import _circle, _parallel
from .windows_edge_geometry import observe_edge_geometry
from .windows_entity_observation import _geometry
from .windows_entity_references import capture_verified_reference, resolve_verified_reference
from .windows_face_circle import _members
from .windows_feature_inspection import _types
from .windows_loft_scope import _matches, objects, require, same


def bind(app, doc, frame, target, plan, previous):
    name = plan["feature_name"]
    matches = [row for row in frame["features"] if row["name"] == name]
    require(len(matches) == 1, "expected one named downstream Cut")
    row = matches[0]
    require(row["index"] == plan["feature_index"] and not row["suppressed"] and not row["rolled_back"],
            "stale or inactive downstream Cut")
    cut = doc.FeatureByName(name)
    require(cut is not None and read(cut, "Name") == name, "wrong downstream Cut lookup")
    raw, native = _types(cut)
    require(raw == row["kind"] and raw in contract.RAW_TYPES and native == "Cut",
            f"wrong downstream Cut type: frame={row['kind']!r}, raw={raw!r}, native={native!r}")
    count = read(cut, "GetFaceCount")
    require(read(cut, "IsFrozen") is False and type(count) is int and count == 1,
            "frozen or noncylindrical downstream Cut")
    wall, = objects(read(cut, "GetFaces"), "downstream Cut faces", count)
    require(same(app, read(wall, "GetFeature"), cut) and same(app, read(wall, "GetBody"), target),
            "downstream Cut wall ownership differs")
    extension = read(doc, "Extension")
    refs = previous if previous is not None else tuple(
        capture_verified_reference(app, extension, item) for item in (cut, wall))
    require(all(same(app, resolve_verified_reference(extension, ref), item)
                for ref, item in zip(refs, (cut, wall))), "downstream Cut or wall reference changed")
    return cut, wall, refs, (raw, native)


def _inner_rim(app, cap, edge):
    matches = 0
    for loop in _members(cap, "GetLoops", "GetLoopCount", 256):
        outer = read(loop, "IsOuter")
        require(type(outer) is bool, "unknown downstream Cut cap loop role")
        if not outer and read(loop, "GetEdgeCount") == 1:
            rim, = _members(loop, "GetEdges", "GetEdgeCount", 1)
            matches += same(app, rim, edge)
    require(matches == 1, "downstream Cut rim is not a unique inner cap loop")


def _rims(app, wall, target, faces, requested, direction, radius):
    edges = _members(wall, "GetEdges", "GetEdgeCount", 3)
    centers, caps, seams = {}, [], 0
    for i, edge in enumerate(edges):
        require(same(app, read(edge, "GetBody"), target) and not _matches(app, edge, edges[:i]),
                "foreign or duplicate downstream Cut wall edge")
        adjacent = objects(read(edge, "GetTwoAdjacentFaces2"), "downstream Cut rim adjacency", 2)
        hits = _matches(app, wall, adjacent)
        geometry = observe_edge_geometry(edge)
        if hits == [0, 1]:
            seams += 1
            require(geometry["curve_kind"] == "line" and seams == 1, "unknown downstream Cut wall seam")
            continue
        require(len(hits) == 1, "downstream Cut wall missing from rim adjacency")
        cap = adjacent[1-hits[0]]
        require(len(_matches(app, cap, faces)) == 1 and same(app, read(cap, "GetBody"), target)
                and not _matches(app, cap, caps), "missing or repeated downstream Cut end face")
        circle = _circle(geometry)
        center = circle["center_mm"]
        locations = [j for j, point in enumerate(requested) if math.dist(center, point) <= contract.TOL]
        require(len(locations) == 1 and locations[0] not in centers
                and abs(circle["radius_mm"]-radius) <= contract.TOL
                and _parallel(circle["axis_direction"], direction), "downstream Cut rim geometry differs")
        index = locations[0]
        normal = [v*(2*index-1) for v in direction]
        plane = _geometry(cap)["surface_geometry"].get("plane")
        require(plane is not None and math.dist(plane["outward_normal"], normal) <= 1e-8
                and abs(sum((a-b)*n for a, b, n in zip(center, plane["point_mm"], normal))) <= contract.TOL,
                "downstream Cut rim does not reach the requested end plane")
        _inner_rim(app, cap, edge)
        centers[index] = center
        caps.append(cap)
    require(len(centers) == 2, "downstream Cut must have two complete end openings")
    return [centers[0], centers[1]]


def observe(app, frame, feature, wall, target, plan, phase, *, feature_types):
    definition = read(feature, "GetDefinition")
    require(definition is not None, "missing downstream Cut definition")
    end = native_call("loft-downstream-through-cut", "ExtrudeFeatureData.GetEndCondition",
                      lambda: definition.GetEndCondition(True))
    require(type(end) is int and end == THROUGH_ALL and read(definition, "BothDirections") is False
            and read(definition, "IsThinFeature") is False and definition.GetDraftWhileExtruding(True) is False,
            "expected a single-direction through-all downstream Cut")
    count = read(target, "GetFaceCount")
    require(type(count) is int and 1 <= count <= 256, "unexpected downstream Cut body face count")
    faces = objects(read(target, "GetFaces"), "downstream Cut target faces", count)
    require(len(_matches(app, wall, faces)) == 1, "downstream Cut wall does not have unique target membership")
    row = _geometry(wall)
    support = row["surface_geometry"]
    cylinder = support.get("cylinder")
    require(cylinder is not None and support["face_normal_opposes_surface"] is True,
            "downstream Cut requires an inward cylindrical wall")
    start, end = plan["opening_centers_mm"]
    length = math.dist(start, end)
    direction = [(b-a)/length for a, b in zip(start, end)]
    offset = [a-b for a, b in zip(cylinder["axis_point_mm"], start)]
    level = sum(a*b for a, b in zip(offset, direction))
    require(_parallel(cylinder["axis_direction"], direction)
            and math.dist(offset, [level*v for v in direction]) <= contract.TOL,
            "downstream Cut cylinder axis differs")
    radius = cylinder["radius_mm"]
    openings = _rims(app, wall, target, faces, (start, end), direction, radius)
    raw, native = feature_types
    proof = dict(phase=phase, configuration=frame["configuration"], feature_name=plan["feature_name"],
                 feature_index=plan["feature_index"], diameter_mm=2*radius, opening_centers_mm=openings,
                 raw_type=raw, native_type=native, wall_area_mm2=row["area_mm2"], stamp=frame["update_stamp"])
    contract.check_geometry(proof)
    contract.check_reply(plan, [proof], frame)
    return proof
