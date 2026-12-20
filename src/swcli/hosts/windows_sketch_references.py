"""Read-only IDs scoped to one registered 2D sketch snapshot, never write handles."""

import hashlib
import json

from .windows import _com_value as read, _dispatch


class SketchElementStale(ValueError):
    pass


def _key(app, sketch, segment):
    owner = read(segment, "GetSketch")
    pair = read(segment, "GetID")
    if (not isinstance(pair, (tuple, list)) or len(pair) != 2
            or any(type(n) is not int or not -(2**31) <= n < 2**31 for n in pair)):
        raise ValueError("invalid sketch-local segment ID")
    for a, b in ((owner, sketch), (sketch, owner)):
        same = app.IsSame(a, b)
        if type(same) is not int or same != 1:
            raise ValueError("unverified sketch ownership")
    return (read(segment, "GetType"), *pair)


def _digest(value):
    raw = json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def attach_references(app, sketch, segments, result, scope, requested, *, contour_index=None):
    """Use native local keys, not enumeration indices or coincident coordinates."""
    rows = result["segments"]
    if (result["editing"] or not 1 <= len(rows) <= 256 or not result["geometry_complete"]
            or any(row["construction"] for row in rows)):
        raise ValueError("references require 1-256 nonconstruction lines/arcs outside sketch edit")
    indexed = {}
    for segment, row in zip(segments, rows):
        key = _key(app, sketch, segment)
        if key in indexed or type(key[0]) is not int or key[0] != row["type_code"]:
            raise ValueError("ambiguous sketch segment identity")
        indexed[key] = row
    contours = read(sketch, "GetSketchContours")
    if not isinstance(contours, (list, tuple)) or not 1 <= len(contours) <= len(rows):
        raise ValueError("missing sketch contours")
    groups, contours_by_group = [], []
    remaining = set(indexed)
    for item in contours:
        contour = _dispatch(item)
        if contour_index is not None:
            parent = read(contour, "Sketch")
            for a, b in ((parent, sketch), (sketch, parent)):
                same = app.IsSame(a, b)
                if type(same) is not int or same != 1:
                    raise ValueError("unverified native contour ownership")
            contours_by_group.append(contour)
        members = read(contour, "GetSketchSegments")
        if (read(contour, "IsClosed") is not True or not isinstance(members, (tuple, list))
                or not 1 <= len(members) <= len(remaining)):
            raise ValueError("expected closed disjoint contours")
        group = []
        for member in members:
            key = _key(app, sketch, _dispatch(member))
            if key not in remaining:
                raise ValueError("duplicate or foreign contour member")
            remaining.remove(key)
            group.append(key)
        groups.append(sorted(group))
    if remaining:
        raise ValueError("incomplete contour membership")
    snapshot = _digest([scope, result["model_to_sketch_transform"], sorted(groups),
                        sorted((key, row["geometry"]) for key, row in indexed.items())])
    issued = set()
    for i, group in enumerate(groups):
        contour_id = "se-" + _digest([snapshot, "contour", group])
        if contour_index is not None:
            contour_index[contour_id] = contours_by_group[i]
        issued.add(contour_id)
        for key in group:
            row = indexed[key]
            refs = {"contour": contour_id}
            for role in ("segment", "start", "end", "center"):
                if role == "segment" or role + "_mm" in row["geometry"]:
                    refs[role] = "se-" + _digest([snapshot, role, key])
                    issued.add(refs[role])
            row["references"] = refs
    if requested is not None:
        if requested not in issued:
            raise SketchElementStale("element is absent from this sketch snapshot; inspect again")
        result["matched_element_id"] = requested
    return indexed
