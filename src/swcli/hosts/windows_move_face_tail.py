"""Independently observe the one permitted downstream center rectangle."""
import math

from .windows import _com_value as read, _dispatch
from .windows_entity_observation import _sequence
from .windows_entity_references import capture_verified_reference, resolve_verified_reference
from .windows_feature_depth_profiles import _profile_transform
from .windows_feature_inspection import _integer, _types
from .windows_move_face_geometry import require, same
from .windows_rectangle_center import _line, observe_rectangle_center
from .windows_revolves import _sketch_has_plane
from .windows_sketches import _standard_plane


def box(planes, volume, source=None, delta=None):
    """Match all six supporting planes and the enclosed volume, in mm."""
    require(len(planes) == 6, "downstream sketch requires exactly six planar faces")
    spans = []
    for i in range(3):
        limits = []
        for sign in (-1, 1):
            axis = tuple(sign if j == i else 0 for j in range(3))
            matches = [d for n, d in planes if math.dist(n, axis) < 1e-8]
            require(len(matches) == 1, "expected an axis-aligned box")
            limits.append(matches[0])
        require(sum(limits) > 1e-5, "invalid box extent")
        spans.append(sum(limits))
    require(abs(limits[0]) < 1e-5 and math.isclose(math.prod(spans), volume, rel_tol=1e-9, abs_tol=1e-6),
            "expected a solid box based on Front")
    if source is not None:
        normal, distance = source
        require(math.dist(normal, (0, 0, 1)) < 1e-8 and distance > 1e-5 and delta > 0
                and abs(distance + delta - limits[1]) < 1e-5, "expected outward offset of the +Z face")


def _relations(sketch):
    manager = read(sketch, "RelationManager")
    counts = [_integer(manager.GetRelationsCount(i), "relation count") for i in range(4)]
    require(2 <= counts[0] <= 64 and counts[1:] == [0, 0, 0],
            f"unexpected relation counts (all, dangling, overdefined, external): {counts}")
    items = _sequence(manager.GetRelations(0), "rectangle relations")
    require(len(items) == counts[0], "incomplete relation array")
    kinds = []
    for obj in items:
        relation = _dispatch(obj)
        require(read(relation, "Suppressed") is False, "suppressed rectangle relation")
        kinds.append(_integer(read(relation, "GetRelationType"), "relation kind"))
    require(kinds.count(9) >= 2 and set(kinds) <= {4, 5, 9},
            f"expected only horizontal, vertical and coincident rectangle relations, got {kinds}")
    return tuple(sorted(kinds))


def observe(app, doc, move, tail, previous=None):
    """Re-resolve the original sketch, then compare geometry and native local keys."""
    ext = read(doc, "Extension")
    require(_types(tail) == ("ProfileFeature", "ProfileFeature")
            and read(tail, "GetOwnerFeature") is None
            and read(tail, "GetFirstDisplayDimension") is None
            and not _sequence(read(tail, "GetChildren"), "sketch children")
            and not _sequence(read(move, "GetChildren"), "Move Face children")
            and _integer(read(ext, "ListExternalFileReferencesCount"), "external references") == 0
            and _integer(read(doc, "ListAuxiliaryExternalFileReferencesCount"), "auxiliary references") == 0
            and read(read(doc, "GetEquationMgr"), "LinkToFile") is False,
            "expected a standalone sketch without dimensions or dependencies")
    plane = _standard_plane(doc, "front", primary_only=True)
    parents = _sequence(read(tail, "GetParents"), "sketch parents")
    require(plane is not None and len(parents) <= 1
            and all(same(app, _dispatch(parent), plane) for parent in parents), "unexpected sketch parent")
    sketch = read(tail, "GetSpecificFeature2")
    require(read(sketch, "Is3D") is False and _integer(read(sketch, "GetConstrainedStatus"), "solver") == 2
            and _sketch_has_plane(app, sketch, plane, trace_scope="move-face"),
            "expected a free center rectangle on the standard Front plane")
    transform = _profile_transform(sketch)
    require(math.dist(transform, [1,0,0, 0,1,0, 0,0,1, 0,0,0, 1,0,0,0]) < 1e-9, "unexpected Front transform")
    center = observe_rectangle_center(app, sketch)
    require(center.fixed_relation is None, "fixed rectangle center")
    lines = tuple(sorted(_line(app, sketch, line) for line in read(sketch, "GetSketchSegments")))
    require(len(lines) == len({line[0] for line in lines}) == 6, "expected six distinct rectangle lines")
    snapshot = (transform, len(parents), center.evidence(), lines, _relations(sketch))
    if previous is None:
        return tail, plane, capture_verified_reference(app, ext, tail), snapshot
    old, datum, ref, expected = previous
    require(same(app, old, tail) and same(app, datum, plane)
            and same(app, resolve_verified_reference(ext, ref), tail) and snapshot == expected,
            "downstream rectangle identity, relations or geometry changed")
    return previous
