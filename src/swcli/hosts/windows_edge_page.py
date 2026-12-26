"""Linear, single-use edge walks. Native arrays stay on the owning STA."""

from dataclasses import dataclass
from hashlib import sha256
import math
import struct

from ..edge_page import DEFAULT_SIZE, OP, OPTIONS, TOTAL_LIMIT, threshold_hits, validate_length
from .native_trace import native_call
from .windows import _com_value as get, _error
from .windows_edge_geometry import observe_edge_with_curve
from .windows_entity_geometry import _numbers
from .windows_entity_observation import _identical, _integer, _sequence
from .windows_entity_references import _reference_bytes, capture_and_resolve, resolve_verified_reference
from .windows_feature_inspection import _state
from .windows_multibody_references import (
    PersistentReferenceTopologyChanged, PersistentReferenceUnsupportedScope,
    _counts, _finish_read, _solid_bodies, _unique_index,
)
from .windows_surface_page import _require_same


@dataclass
class _Walk:
    state: dict
    bodies: tuple
    counts: tuple
    edges: tuple
    options: dict
    seen: set
    offset: int = 0


def _check(condition, reason):
    if not condition:
        raise PersistentReferenceTopologyChanged(reason)


def _area(face):
    area, = _numbers([get(face, "GetArea")], 1, "GetArea")
    _check(area > 0, "face has invalid area")
    return area * 1e6


def _scope(app, extension, registry, state, bodies, options):
    if "face_id" not in options:
        return bodies
    _check(len(bodies) == 1, "face ID requires one solid")
    binding = registry.resolve(options["face_id"], kind="face", configuration=state["configuration"],
                               update_stamp=state["update_stamp"]).binding
    _require_same(app, binding.body, bodies[0], "registered face body changed")
    resolved = resolve_verified_reference(extension, binding.reference)
    _require_same(app, binding.face, resolved, "registered face changed")
    _require_same(app, get(binding.face, "GetBody"), bodies[0], "registered face owner changed")
    return (binding.face,)


def _arrays(owners, counts):
    # GetEdges is a SAFEARRAY, not a linked list. Bound it before fetching and
    # retain just one snapshot across pages, then reconcile once at the end.
    arrays = []
    for owner, count in zip(owners, counts):
        edges = _sequence(get(owner, "GetEdges"), "GetEdges")
        _check(len(edges) == count, "incomplete native edge array")
        arrays.append(edges)
    return tuple(arrays)


def _bodies(app, document, previous):
    current = _solid_bodies(app, document, 1)
    _check(len(previous) == len(current), "solid count changed")
    order = [_unique_index(app, body, current, "edge owner", bidirectional=True) for body in previous]
    _check(len(set(order)) == len(order), "ambiguous solid identity")
    return tuple(current[i] for i in order)


def _check_trim(curve, data, low, high):
    # A general curve need not have constant speed. Confirm both endpoints
    # before trusting a length integrated over its native parameter interval.
    def evaluate(u):
        raw = native_call(OP, "ICurve.Evaluate2", lambda: curve.Evaluate2(u, 0))
        _check(isinstance(raw, (tuple, list)) and len(raw) == 4 and type(raw[3]) is float
               and struct.unpack("<ii", struct.pack("<d", raw[3]))[0] == 1, "curve evaluation failed")
        return [v * 1000 for v in _numbers(raw[:3], 3, "Evaluate2")]

    first, last = evaluate(low), evaluate(high)
    start, end = data["start_point_mm"], data["end_point_mm"]
    _check(any(math.dist(first, a) <= 1e-6 and math.dist(last, b) <= 1e-6
               for a, b in ((start, end), (end, start))), "curve interval misses edge endpoints")


def _measure(app, extension, walk, b, i, face):
    edge, body = walk.edges[b][i], walk.bodies[b]
    _require_same(app, get(edge, "GetBody"), body, "foreign edge")
    reference, resolved = capture_and_resolve(app, extension, edge)
    _check(_identical(app, resolved, edge), "asymmetric edge resolution")
    rebound = native_call(OP, "IModelDocExtension.GetPersistReference3",
                          lambda: extension.GetPersistReference3(resolved))
    # Digests reject ambiguous duplicates only. They never establish identity.
    keys = {sha256(reference).digest(), sha256(_reference_bytes(rebound)).digest()}
    _check(walk.seen.isdisjoint(keys), "repeated edge or ambiguous reference")
    walk.seen.update(keys)
    adjacent = _sequence(get(edge, "GetTwoAdjacentFaces2"), "adjacent faces")
    _check(len(adjacent) == 2, "expected both sides of a solid edge")
    for side in adjacent:
        _require_same(app, get(side, "GetBody"), body, "foreign adjacent face")
    if face is not None:
        matches = [_identical(app, face, side) for side in adjacent]
        _check(any(matches) and matches == [_identical(app, side, face) for side in adjacent],
               "edge does not bound the requested face")
    areas = [_area(side) for side in adjacent]
    descriptor, curve = observe_edge_with_curve(edge)
    data = descriptor["parameter_data"]
    low, high = data["u_min_native"], data["u_max_native"]
    if not data["curve_and_edge_same_direction"]:
        low, high = -high, -low
    if descriptor["curve_kind"] == "unclassified":
        _check_trim(curve, data, low, high)
    raw = native_call(OP, "ICurve.GetLength3", lambda: curve.GetLength3(low, high))
    length = _numbers([raw], 1, "GetLength3")[0] * 1000
    validate_length(descriptor, length)
    return dict(body_index=b, edge_index=i, edge=descriptor, length_mm=length, adjacent_areas_mm2=areas)


def _read(app, document, registry, before, walk, values):
    extension = get(document, "Extension")
    if walk is None:
        options = {k: values[k] for k in OPTIONS if k in values}
        options["page_size"] = values.get("page_size", DEFAULT_SIZE)
        bodies = _solid_bodies(app, document, 1)
        owners = _scope(app, extension, registry, before, bodies, options)
        counts = tuple(_counts(owners, "Edge", TOTAL_LIMIT))
        walk = _Walk(before.copy(), bodies, counts, _arrays(owners, counts), options, set())
    else:
        _check(walk.state == before, "part state changed between edge pages")
        options = walk.options
        _check(all(options.get(k) == v for k, v in values.items() if k != "cursor"),
               "edge page options changed")
        bodies = _bodies(app, document, walk.bodies)
        owners = _scope(app, extension, registry, before, bodies, options)
        _check(tuple(_counts(owners, "Edge", TOTAL_LIMIT)) == walk.counts, "edge count changed")
    face = owners[0] if "face_id" in options else None
    total, offset = sum(walk.counts), walk.offset
    end = min(total, offset + options["page_size"])
    rows, start = [], 0
    for b, count in enumerate(walk.counts):
        for i in range(max(0, offset - start), min(count, end - start)):
            rows.append(_measure(app, extension, walk, b, i, face))
        start += count
    fresh = _bodies(app, document, walk.bodies)
    current = _scope(app, extension, registry, before, fresh, options)
    _check(tuple(_counts(current, "Edge", TOTAL_LIMIT)) == walk.counts, "edge count changed")
    if end == total:
        # Fail closed even on an unexplained reordering with the same stamp.
        for old, new in zip(walk.edges, _arrays(current, walk.counts)):
            for first, second in zip(old, new):
                _require_same(app, first, second, "native edge order or membership changed")
    payload = dict(**options, scope="face-boundary" if face is not None else "solids",
                   edge_counts=list(walk.counts), total_edge_count=total, offset=offset,
                   visited_count=len(rows), has_more=end < total, area_accuracy="approximate",
                   edges=rows, **threshold_hits(rows, options))
    if face is not None:
        payload["face_area_mm2"] = _area(face)
    if "cursor" in values:
        payload["cursor"] = values["cursor"]
    walk.offset = end
    return payload, walk if end < total else None


def observe(app, document, registry, stamp, walk, values):
    result = dict(ok=False, action=OP)
    before = None
    try:
        before, edit, foreground = _state(app, document)
        result["observation"] = dict(before=before, unchanged=False)
        if _integer(get(document, "GetType"), "GetType") != 1 or before["editing"]:
            raise PersistentReferenceUnsupportedScope("a part outside sketch edit is required")
        _check(before["update_stamp"] == stamp, "part changed before edge traversal")
        payload, continuation = _read(app, document, registry, before, walk, values)
    except Exception as exc:
        result["error"] = _error(exc)
    finally:
        if before is not None:
            _finish_read(app, document, result, before, edit, foreground, "edge page")
    if "error" in result:
        return result, None
    result.update(ok=True, **payload)
    return result, continuation
