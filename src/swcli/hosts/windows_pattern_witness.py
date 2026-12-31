"""Local trimmed-face witnesses for a full-turn pattern of native cuts."""
import math

from ..loft_downstream import rotate
from ..multibody_reference_contracts import MAX_MEMBERS
from ..radial_pattern import require
from .windows import _com_value as read
from .windows_closest_points import sample_faces
from .windows_entity_observation import _integer, _sequence
from .windows_feature_inspection import _state, _types
from .windows_multibody_references import confirm_census, observe_census
from .windows_radial_pattern import _pair, _unique


def _xyz(point):
    return (isinstance(point, (tuple, list)) and len(point) == 3
            and all(type(x) in (int, float) and -1e6 <= x <= 1e6 for x in point))


def _check_plan(seeds, origin, direction, count, groups, tolerance):
    require(_xyz(origin) and _xyz(direction) and abs(math.hypot(*direction)-1) <= 1e-8,
            "expected a finite origin and unit pattern axis in model coordinates")
    require(type(count) is int and 2 <= count <= 60 and 1 <= len(seeds) == len(groups) <= 8
            and type(tolerance) in (float, int) and 0 < tolerance <= .1,
            "invalid pattern witness count or tolerance")
    for group in groups:
        require(1 <= len(group) <= MAX_MEMBERS, "each seed requires a bounded set of walls")
        for points in group:
            require(1 <= len(points) <= 4 and all(_xyz(point) for point in points)
                    and all(math.dist(p, q) > 2*tolerance for i, p in enumerate(points) for q in points[:i]),
                    "each wall requires 1–4 distinct finite witness points")
    require(count*sum(map(len, groups)) <= MAX_MEMBERS,
            "pattern witness walls exceed the native face census bound")


def _feature_faces(app, feature, target):
    count = read(feature, "GetFaceCount")
    require(type(count) is int and 1 <= count <= len(target.faces), "invalid native feature face count")
    members = _sequence(read(feature, "GetFaces"), "feature faces")
    require(len(members) == count, "incomplete native feature face array")
    indices = set()
    for member in members:
        require(_pair(app, read(member, "GetBody"), target.body), "feature face belongs to another body")
        indices.add(_unique(app, member, target.faces))
    require(len(indices) == count, "duplicate native feature faces")
    return indices


def _wall_hits(target, walls, tolerance):
    samples = iter(sample_faces([target], [p for wall in walls for p in wall], normals=True))
    observed = []
    for wall in walls:
        hits = [next(samples) for _ in wall]
        index = hits[0]["face_index"]
        require(all(row["tied_faces"] == 1 and row["distance_mm"] <= tolerance
                    and row["face_index"] == index for row in hits),
                "wall witness is off the face, split or ambiguous")
        area = read(target.faces[index], "GetArea")
        require(type(area) in (float, int) and 0 < area*1e6 < math.inf, "invalid native wall area")
        observed.append(dict(face_index=index, area_mm2=area*1e6, samples=hits))
    return observed


def _observations(target, seed_faces, pattern_faces, origin, direction, count, groups, tolerance):
    walls = [wall for group in groups for wall in group]
    seeds = _wall_hits(target, walls, tolerance)
    original, cursor = set(), 0
    for indices, group in zip(seed_faces, groups):
        matched = {row["face_index"] for row in seeds[cursor:cursor+len(group)]}
        require(len(matched) == len(group) and matched == indices and not matched & original,
                "witnesses do not bind every wall of its own native seed exactly once")
        original.update(matched)
        cursor += len(group)

    instances = [dict(instance=0, walls=seeds)]
    used = set(original)
    for i in range(1, count if pattern_faces is not None else 1):
        rotated = [[rotate(hit["point_mm"], origin, direction, i, count) for hit in wall["samples"]]
                   for wall in seeds]
        copies = _wall_hits(target, rotated, tolerance)
        for seed, copy in zip(seeds, copies):
            index = copy["face_index"]
            require(index not in used and index in pattern_faces,
                    "copied wall is reused or does not bind the native circular pattern")
            require(math.isclose(copy["area_mm2"], seed["area_mm2"], rel_tol=1e-7, abs_tol=1e-5),
                    "copied wall area differs from its seed")
            for source, hit in zip(seed["samples"], copy["samples"]):
                normal = rotate(source["outward_normal"], (0, 0, 0), direction, i, count)
                require(math.dist(normal, hit["outward_normal"]) <= 1e-5,
                        "copied wall normal differs from its rotated seed")
            used.add(index)
        instances.append(dict(instance=i, walls=copies))
    return instances, used-original


def observe(app, document, seeds, pattern, *, axis_origin_mm, axis_direction, total_instances,
            seed_wall_points_mm, wall_tolerance_mm, target_body=None):
    """Read one frozen target; `pattern=None` verifies only the original seeds.

    Witnesses are grouped as seed, wall and model-space XYZ points, in mm.
    The caller binds the axis, supplies checked feature handles, and owns the
    document lease and any rollback. Face ordinals are local to this observation.
    """
    _check_plan(seeds, axis_origin_mm, axis_direction, total_instances, seed_wall_points_mm, wall_tolerance_mm)
    before, _, active = _state(app, document)
    require(_integer(read(document, "GetType"), "GetType") == 1 and not before["editing"]
            and _pair(app, active, document),
            "expected an active part outside sketch edit")
    kinds = [_types(seed)[1] for seed in seeds]
    require(all(kind in ("Cut", "BlendCut") for kind in kinds)
            and all(not _pair(app, seed, old) for i, seed in enumerate(seeds) for old in seeds[:i]),
            "expected distinct native extrusion or loft cuts")
    census = observe_census(app, document, faces_only=True)
    if target_body is None:
        require(len(census) == 1, "specify a target body when multiple solids exist")
        target = census[0]
    else:
        target = census[_unique(app, target_body, [item.body for item in census])]
    seed_faces = [_feature_faces(app, seed, target) for seed in seeds]
    if pattern is not None:
        require(_types(pattern)[1] == "CirPattern", "expected a native circular pattern")
    pattern_faces = _feature_faces(app, pattern, target) if pattern is not None else None
    instances, copies = _observations(target, seed_faces, pattern_faces, axis_origin_mm, axis_direction,
                                     total_instances, seed_wall_points_mm, wall_tolerance_mm)
    confirm_census(app, census, observe_census(app, document, faces_only=True))
    require([_feature_faces(app, seed, target) for seed in seeds] == seed_faces
            and (pattern is None or _feature_faces(app, pattern, target) == pattern_faces),
            "native wall ownership changed during observation")
    after, _, active = _state(app, document)
    require(before == after and _pair(app, active, document), "document changed during pattern witnesses")
    return dict(instances=instances, seed_kinds=kinds, seed_face_indices=[sorted(indices) for indices in seed_faces],
                pattern_face_indices=sorted(pattern_faces or ()), copied_face_indices=sorted(copies),
                unwitnessed_pattern_face_indices=sorted((pattern_faces or set())-copies),
                target_face_count=len(target.faces), update_stamp=before["update_stamp"])
