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
from .windows_radial_chamfer import _torus


def _feature_face(app, doc, frame, target, plan, label):
    name = plan["feature_name"]
    matches = [row for row in frame["features"] if row["name"] == name]
    require(len(matches) == 1, "expected one named downstream " + label)
    row = matches[0]
    require(row["index"] == plan["feature_index"] and not row["suppressed"] and not row["rolled_back"],
            "stale or inactive downstream " + label)
    feature = doc.FeatureByName(name)
    require(feature is not None and read(feature, "Name") == name, "wrong downstream " + label + " lookup")
    raw, native = _types(feature)
    require(raw == row["kind"] and raw in ("ICE", label) and native == label,
            f"wrong downstream {label} type: frame={row['kind']!r}, raw={raw!r}, native={native!r}")
    count = read(feature, "GetFaceCount")
    require(read(feature, "IsFrozen") is False and type(count) is int and count == 1,
            "require one unfrozen downstream " + label + " face")
    face, = objects(read(feature, "GetFaces"), "downstream " + label + " faces", count)
    require(same(app, read(face, "GetFeature"), feature) and same(app, read(face, "GetBody"), target),
            "downstream " + label + " face ownership differs")
    return feature, face, (raw, native)


def bind(app, doc, frame, target, plan, previous):
    cut, wall, types = _feature_face(app, doc, frame, target, plan, "Cut")
    mouth = None
    owned = [cut, wall]
    if "mouth" in plan:
        mouth = _feature_face(app, doc, frame, target, plan["mouth"], plan["mouth"]["kind"].capitalize())
        owned.extend(mouth[:2])
    extension = read(doc, "Extension")
    refs = previous if previous is not None else tuple(
        capture_verified_reference(app, extension, item) for item in owned)
    require(all(same(app, resolve_verified_reference(extension, ref), item)
                for ref, item in zip(refs[:2], owned[:2])), "downstream Cut or wall reference changed")
    require(all(same(app, resolve_verified_reference(extension, ref), item)
                for ref, item in zip(refs[2:], owned[2:])), "downstream mouth finish reference changed")
    return cut, wall, refs, types, mouth


def _inner_rim(app, cap, edge):
    matches = 0
    for loop in _members(cap, "GetLoops", "GetLoopCount", 256):
        outer = read(loop, "IsOuter")
        require(type(outer) is bool, "unknown downstream Cut cap loop role")
        if not outer and read(loop, "GetEdgeCount") == 1:
            rim, = _members(loop, "GetEdges", "GetEdgeCount", 1)
            matches += same(app, rim, edge)
    require(matches == 1, "downstream Cut rim is not a unique inner cap loop")


def _rings(app, face, target, faces, *, cylinder):
    edges = _members(face, "GetEdges", "GetEdgeCount", 3)
    rings, seams = [], 0
    for i, edge in enumerate(edges):
        require(same(app, read(edge, "GetBody"), target) and not _matches(app, edge, edges[:i]),
                "foreign or duplicate downstream Cut wall edge")
        adjacent = objects(read(edge, "GetTwoAdjacentFaces2"), "downstream Cut rim adjacency", 2)
        hits = _matches(app, face, adjacent)
        geometry = observe_edge_geometry(edge)
        if hits == [0, 1]:
            seams += 1
            require(seams == 1 and (not cylinder or geometry["curve_kind"] == "line"), "unknown downstream Cut wall seam")
            continue
        require(len(hits) == 1, "downstream Cut wall missing from rim adjacency")
        other = adjacent[1-hits[0]]
        require(len(_matches(app, other, faces)) == 1 and same(app, read(other, "GetBody"), target),
                "downstream Cut rim does not join a face on the same target")
        rings.append((edge, _circle(geometry), other))
    require(len(rings) == 2, "downstream Cut must have two complete end openings")
    return rings


def _cap(app, cap, edge, center, normal):
    plane = _geometry(cap)["surface_geometry"].get("plane")
    require(plane is not None and math.dist(plane["outward_normal"], normal) <= 1e-8
            and abs(sum((a-b)*n for a, b, n in zip(center, plane["point_mm"], normal))) <= contract.TOL,
            "downstream Cut rim does not reach the requested end plane")
    _inner_rim(app, cap, edge)


def _axis_matches(surface, point, direction):
    offset = [a-b for a, b in zip(surface["axis_point_mm"], point)]
    level = sum(a*b for a, b in zip(offset, direction))
    return (_parallel(surface["axis_direction"], direction)
            and math.dist(offset, [level*v for v in direction]) <= contract.TOL)


def _finished_opening(app, target, faces, wall, bound, inner_edge, inner, plan, outer, normal, radius):
    _, face, (raw, native) = bound
    require(len(_matches(app, face, faces)) == 1, "downstream mouth finish lacks unique target membership")
    rings = _rings(app, face, target, faces, cylinder=False)
    links = [i for i, (edge, _, other) in enumerate(rings)
             if same(app, edge, inner_edge) and same(app, other, wall)]
    require(len(links) == 1, "downstream mouth finish does not join the original Cut wall")
    edge, circle, cap = rings[1-links[0]]
    center = circle["center_mm"]
    distance = math.dist(inner, center)
    require(_parallel(circle["axis_direction"], normal) and math.dist(center, outer) <= contract.TOL,
            "downstream mouth finish outer rim differs")
    geometry = _geometry(face)
    if plan["kind"] == "chamfer":
        cone = geometry["surface_geometry"].get("cone")
        require(cone is not None and _axis_matches(cone, inner, normal)
                and abs(abs(cone["half_angle_rad"])-math.pi/4) <= 1e-8, "wrong downstream mouth cone")
    else:
        torus = _torus(face)
        require(_parallel(torus["axis_direction"], normal)
                and math.dist(torus["axis_point_mm"], inner) <= contract.TOL
                and abs(torus["major"]-radius-distance) <= contract.TOL
                and abs(torus["minor"]-distance) <= contract.TOL, "wrong downstream mouth torus")
    _cap(app, cap, edge, center, normal)
    proof = dict(plan, raw_type=raw, native_type=native, size_mm=distance,
                 inner_center_mm=inner, outer_center_mm=center, outer_radius_mm=circle["radius_mm"],
                 area_mm2=geometry["area_mm2"])
    return cap, proof


def _rims(app, wall, target, faces, requested, direction, radius, finish, mouth):
    inner = list(requested)
    finished_end = None
    if finish is not None:
        finished_end = finish["opening_index"]
        inner[finished_end] = contract.inner_center(requested, finished_end, finish["size_mm"])
    centers, caps, finish_proof = {}, [], None
    for edge, circle, other in _rings(app, wall, target, faces, cylinder=True):
        center = circle["center_mm"]
        locations = [j for j, point in enumerate(inner) if math.dist(center, point) <= contract.TOL]
        require(len(locations) == 1 and locations[0] not in centers
                and abs(circle["radius_mm"]-radius) <= contract.TOL
                and _parallel(circle["axis_direction"], direction), "downstream Cut rim geometry differs")
        index = locations[0]
        normal = [v*(2*index-1) for v in direction]
        if index == finished_end:
            require(same(app, other, mouth[1]), "downstream Cut does not reach the specified mouth finish")
            cap, finish_proof = _finished_opening(app, target, faces, wall, mouth, edge, center, finish,
                                                  requested[index], normal, radius)
            center = finish_proof["outer_center_mm"]
        else:
            cap = other
            _cap(app, cap, edge, center, normal)
        require(not _matches(app, cap, caps), "repeated downstream Cut end face")
        centers[index] = center
        caps.append(cap)
    return [centers[0], centers[1]], finish_proof


def observe(app, frame, feature, wall, target, plan, phase, *, feature_types, mouth):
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
    require(_axis_matches(cylinder, start, direction), "downstream Cut cylinder axis differs")
    radius = cylinder["radius_mm"]
    openings, finish = _rims(app, wall, target, faces, (start, end), direction, radius, plan.get("mouth"), mouth)
    raw, native = feature_types
    proof = dict(phase=phase, configuration=frame["configuration"], feature_name=plan["feature_name"],
                 feature_index=plan["feature_index"], diameter_mm=2*radius, opening_centers_mm=openings,
                 raw_type=raw, native_type=native, wall_area_mm2=row["area_mm2"], stamp=frame["update_stamp"])
    if finish is not None:
        proof["mouth"] = finish
    contract.check_geometry(proof)
    contract.check_reply(plan, [proof], frame)
    return proof
