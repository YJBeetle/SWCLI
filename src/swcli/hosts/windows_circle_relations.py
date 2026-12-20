"""Observe the complete relation set of closed profiles with circle constraints."""

from ..circle_relations import validate_relations
from .windows import _com_value as read, _dispatch
from .windows_dimensions import _descriptor, _integer, _same
from .windows_sketch_references import _key
from .windows_sketch_inspection import _segment


def _members(app, sketch, indexed, relation, count):
    types = read(relation, "GetEntitiesType")
    raw = read(relation, "GetDefinitionEntities2")
    if (not isinstance(types, (tuple, list)) or len(types) != count
            or any(type(t) is not int or t != 4 for t in types)
            or _integer(relation, "GetEntitiesCount") != count
            or not isinstance(raw, (tuple, list)) or len(raw) != count):
        raise ValueError("unexpected circle relation membership")
    ids = []
    for obj in raw:
        segment = _dispatch(obj)
        key = _key(app, sketch, segment)
        row = indexed.get(key)
        if (row is None or not row["geometry"].get("complete_circle")
                or _segment(segment, row["index"])["geometry"] != row["geometry"]
                or read(segment, "ConstructionGeometry") is not False):
            raise ValueError("relation does not resolve to a complete profile circle")
        ids.append(row["references"]["segment"])
    return ids


def observe_relations(app, document, feature, sketch, indexed):
    manager = read(sketch, "RelationManager")
    counts = [manager.GetRelationsCount(i) for i in range(4)]
    if (any(type(n) is not int for n in counts) or not 0 <= counts[0] <= 256
            or counts[1:] != [0, 0, 0]):
        raise ValueError("invalid, dangling, over-defining or external relations")
    raw = manager.GetRelations(0)
    if raw is None and counts[0] == 0:
        raw = ()
    if not isinstance(raw, (list, tuple)) or len(raw) != counts[0]:
        raise ValueError("incomplete sketch relation array")
    result = []
    for obj in raw:
        relation = _dispatch(obj)
        kind = _integer(relation, "GetRelationType")
        if read(relation, "Suppressed") is not False or kind not in (14, 15):
            raise ValueError("expected only active equal-radius and diameter relations")
        if kind == 14:
            a, b = _members(app, sketch, indexed, relation, 2)
            result.append(dict(kind="equal_radius", first=a, second=b))
        else:
            segment, = _members(app, sketch, indexed, relation, 1)
            display = _dispatch(read(relation, "GetDisplayDimension"))
            dimension = display.GetDimension2(0)
            if (_integer(display, "Type2") != 6 or _integer(dimension, "GetType") != 0
                    or not _same(app, read(dimension, "GetFeatureOwner"), feature)):
                raise ValueError("unexpected diameter type or owner")
            facts = _descriptor(document, dimension)
            result.append(dict(kind="diameter", segment=segment, diameter_mm=facts["value"],
                               driven_state=facts["driven_state"], read_only=facts["read_only"],
                               configuration=facts["configuration"], native_name=facts["native_name"]))
    validate_relations(indexed.values(), result)
    return result
