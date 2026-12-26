"""Bounded deselection proof for local point and segment wrappers returned by AddRelation."""

from typing import NamedTuple

from ..sketch_constraints import OP, require
from .native_trace import native_call
from .windows import _com_value as read
from .windows_entity_references import _reference_bytes, resolve_verified_reference
from .windows_segment_edit import _canonical, _live


def _identity(app, first, second):
    require(first is not None and second is not None, "missing native selection object")
    a, b = app.IsSame(first, second), app.IsSame(second, first)
    require(type(a) is type(b) is int and a == b and a in (0, 1),
            f"unsupported or asymmetric IsSame=({a!r},{b!r})")
    return a


class PointBinding(NamedTuple):
    segment: tuple
    role: str
    reference: bytes
    anchor: object
    proxy: bool


class InputBindings(NamedTuple):
    segments: dict
    points: dict


_GETTERS = {"start": "GetStartPoint2", "end": "GetEndPoint2", "center": "GetCenterPoint2"}


def _point_ref(ext, point):
    return _reference_bytes(native_call(OP, "SketchPoint.GetPersistReference3",
                                       lambda: ext.GetPersistReference3(point)))


def _point_census(profile, segments):
    # Bind to every endpoint/center of every current segment, never to a
    # coincident coordinate. A shared point is not a unique owner role.
    points = {}
    for key, segment in segments.items():
        geometry = profile.rows[key]["geometry"]
        for role, getter in _GETTERS.items():
            if role + "_mm" in geometry:
                point = read(segment, getter)
                require(profile.check_point(point) == profile.membership[key, role],
                        f"changed point membership at {key}/{role}")
                points[key, role] = point
    require(points.keys() == profile.membership.keys(), "incomplete sketch point membership")
    return points


def _unique_point(app, profile, census, key, obj, stage):
    require(profile.check_point(obj) == key, f"{stage} point key changed")
    matches = [role for role, member in profile.membership.items() if member == key]
    require(len(matches) == 1, f"{stage} point has no unique segment role")
    target = matches[0]
    for role, point in census.items():
        require(_identity(app, obj, point) == int(role == target),
                f"{stage} point identity mismatch at {role}, expected only {target}")
    return target


def bind_inputs(app, doc, profile, selected):
    """Capture input references while the sketch is idle inside the owned edit."""
    ext = read(doc, "Extension")
    refs = InputBindings({}, {})
    for (owner, code, key), obj in selected.items():
        require(owner == 0, "unexpected external constraint input")
        if code != 2:
            refs.segments[key], _ = _canonical(app, ext, profile.sketch, obj, key, profile.rows[key])
            continue
        census = _point_census(profile, profile.live)
        segment, role = _unique_point(app, profile, census, key, obj, "input")
        refs.segments[segment], _ = _canonical(app, ext, profile.sketch, profile.live[segment],
                                               segment, profile.rows[segment])
        ref = _point_ref(ext, obj)
        resolved = resolve_verified_reference(ext, ref)
        require(profile.check_point(resolved) == key, "original point reference changed local key")
        proxy = _identity(app, resolved, obj) == 0
        refs.points[key] = PointBinding(segment, role, ref, resolved, proxy)
        if proxy:
            # Re-entering a sketch after deleting a relation may expose point
            # proxies. The raw input already matched exactly one raw role above.
            # Prove the resolved anchor using the independently resolved owning
            # segment, all current point roles and its own second round trip.
            try:
                _verify_point(app, ext, profile, key, obj, resolved, refs)
            except Exception as exc:
                raise ValueError(f"original point {key} canonical preflight failed: {exc}") from exc
        else:
            _unique_point(app, profile, census, key, resolved, "bound")
    return refs


def _verify_point(app, ext, profile, key, original, selected, refs):
    require(key in refs.points, "missing pre-edit point binding")
    segment, role, saved, anchor, proxy = refs.points[key]
    require(segment in refs.segments and profile.membership[segment, role] == key, "point role changed")
    live = _live(app, ext, profile.sketch, profile.rows, dict(refs.segments))
    owner = resolve_verified_reference(ext, refs.segments[segment])
    for other, current in live.items():
        require(_identity(app, owner, current) == int(other == segment),
                "bound point parent did not resolve uniquely")
    census = _point_census(profile, live)
    target = (segment, role)
    require(profile.check_point(original) == profile.check_point(selected) == profile.check_point(anchor) == key,
            "original, bound or selected point key changed")
    require(_identity(app, original, anchor) == int(not proxy), "original point anchor comparison changed")
    # AddRelation can yield a new point wrapper even through the current
    # segment getter. Do not treat the wrapper or the local ID as identity.
    # A 0/0 proxy is eligible only for the target. Any foreign raw match,
    # unsupported or asymmetric comparison is already a contradiction.
    for current_role, obj in census.items():
        for label, candidate in (("original", original), ("selection", selected), ("anchor", anchor)):
            same = _identity(app, candidate, obj)
            require(current_role == target or same == 0,
                    f"{label} point identity mismatch: aliases {current_role}")

    def resolve(label, obj, expected):
        try:
            ref = saved if obj is None else _point_ref(ext, obj)
            resolved = resolve_verified_reference(ext, ref)
            require(profile.check_point(resolved) == expected, "resolved point key changed")
            return resolved
        except Exception as exc:
            raise ValueError(f"{label} point at {segment}/{role}: {exc}") from exc

    # Every source is resolved separately. In particular the post-edit input
    # must be captured again, never inferred from the pre-edit bytes.
    sources = {label: resolve(label, obj, key) for label, obj in
               (("bound", None), ("input", original), ("selection", selected))}
    canonical = {r: resolve(f"live {r}", obj, profile.membership[r]) for r, obj in census.items()}
    sources["live"] = canonical[target]
    identities = {label: tuple(_identity(app, point, other) for other in
                               (original, selected, census[target], canonical[target], anchor))
                  for label, point in sources.items()}
    require(all(values[0] == int(not proxy) and values[3] == values[4] == 1
                for values in identities.values()),
            "resolved point differs from original or current canonical point; "
            f"IsSame(original,selected,live,canonical,anchor)={identities!r}")
    for label, obj in (("anchor", anchor), *sources.items()):
        _unique_point(app, profile, canonical, key, obj, label)
        for other, candidate in sources.items():
            require(_identity(app, obj, candidate) == 1,
                    f"{label} and {other} do not agree on canonical point identity")
        for current_role, raw in census.items():
            if current_role != target:
                require(_identity(app, obj, raw) == 0, f"{label} resolved point aliases {current_role}")
    for other, obj in canonical.items():
        if other != target:
            require(_identity(app, selected, obj) == 0 and _identity(app, census[target], obj) == 0
                    and _identity(app, original, obj) == 0,
                    f"target wrapper aliases resolved point at {other}")


def verify_selected(app, doc, profile, identity, selected, original, refs):
    """Direct identity or a strict round trip for a verified same-sketch relation."""
    owner, code, key = identity
    direct = _identity(app, selected, original)
    if direct and not (owner == 0 and code == 2 and refs is not None and key in refs.points
                       and refs.points[key].proxy):
        return
    if owner == 0 and code == 2 and refs is not None:
        try:
            _verify_point(app, read(doc, "Extension"), profile, key, original, selected, refs)
        except Exception as exc:
            raise ValueError(f"IsSame=({direct},{direct}) local point {key} reference proof failed: {exc}") from exc
        return
    require(owner == 0 and code in (3, 4) and refs and key in refs.segments,
            "IsSame=(0,0) without a verified local segment binding")
    ext = read(doc, "Extension")
    row = profile.rows[key]
    # Validate the entire census, including unique local keys, sketch ownership,
    # trim and construction flags. All input references must still resolve to
    # their original role in this census, irrespective of enumeration order.
    live = _live(app, ext, profile.sketch, profile.rows, dict(refs.segments))
    for label, obj in (("input", original), ("selection", selected)):
        _, resolved = _canonical(app, ext, profile.sketch, obj, key, row)
        for other, current in live.items():
            require(_identity(app, resolved, current) == int(other == key),
                    f"{label} reference did not resolve uniquely to the bound segment")
    getters = [name for role, name in (("start_mm", "GetStartPoint2"), ("end_mm", "GetEndPoint2"),
                                      ("center_mm", "GetCenterPoint2")) if role in row["geometry"]]
    require(bool(getters), "missing segment points")
    for first in getters:
        for second in getters:
            require(_identity(app, read(selected, first), read(original, second)) == int(first == second),
                    "input and selection point identities disagree")
