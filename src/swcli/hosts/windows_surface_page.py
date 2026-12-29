"""Read a bounded portion of the native face chain on the owning STA."""

from dataclasses import dataclass
from hashlib import sha256
from typing import Any, Optional, Set, Tuple

from ..surface_page import DEFAULT_SIZE, OP, TOTAL_LIMIT, small_offsets
from .windows import _com_value, _error
from .windows_entity_observation import _identical, _integer, classify_surface, face_dispatch, _surface_record
from .windows_entity_references import _reference_bytes, capture_and_resolve
from .native_trace import native_call
from .windows_feature_inspection import _state
from .windows_multibody_references import (
    PersistentReferenceTopologyChanged, PersistentReferenceUnsupportedScope,
    _counts, _finish_read, _solid_bodies, _unique_index,
)


@dataclass(frozen=True, repr=False)
class Continuation:
    state: dict
    bodies: Tuple[Any, ...]
    counts: Tuple[int, ...]
    surface_kind: str
    page_size: int
    offset: int
    previous: Any
    following: Any
    # The worker consumes a cursor before reading. Transfer this set instead of
    # copying every earlier digest on each page.
    seen: Set[bytes]
    points_mm: Tuple[Tuple[float, ...], ...]
    samples_only: bool
    small_face_mm2: Optional[float]
    tessellation: bool
    region: Optional[Tuple[Tuple[float, ...], float]]


class _Surface:
    """Resolve each zero-argument method on this surface, without a property probe."""

    def __init__(self, raw):
        self._raw = raw

    def _read(self, name, member, kind):
        actual = self._raw.GetIDsOfNames(name)
        if type(actual) is not int or actual != member:
            raise ValueError("unexpected surface member: " + name)
        return self._raw.Invoke(member, 0, kind, True)

    def IsPlane(self):
        return self._read("IsPlane", 6, 1)

    def IsCylinder(self):
        return self._read("IsCylinder", 7, 1)

    def IsCone(self):
        return self._read("IsCone", 8, 1)

    @property
    def PlaneParams(self):
        return self._read("PlaneParams", 1, 2)

    @property
    def CylinderParams(self):
        return self._read("CylinderParams", 2, 2)

    @property
    def ConeParams2(self):
        return self._read("ConeParams2", 82, 2)


def _member(face, name):
    # Owner identity needs only the raw pointer. Surface and successor
    # properties are read lazily on the owning worker thread.
    from win32com.client.dynamic import DumbDispatch

    raw = face_dispatch(face, name, OP)
    if raw is None or name == "GetBody":
        return raw
    return _Surface(raw) if name == "GetSurface" else DumbDispatch(raw)


def _require_same(app, left, right, label):
    if not _identical(app, left, right) or not _identical(app, right, left):
        raise PersistentReferenceTopologyChanged(label)


def _check_bodies(app, document, bodies, counts):
    fresh = _solid_bodies(app, document, 1)
    if len(fresh) != len(bodies):
        raise PersistentReferenceTopologyChanged("solid body count changed")
    indices = [_unique_index(app, body, fresh, "paged solid", bidirectional=True) for body in bodies]
    ordered = tuple(fresh[i] for i in indices)
    if len(set(indices)) != len(indices) or tuple(_counts(ordered, "Face", TOTAL_LIMIT)) != counts:
        raise PersistentReferenceTopologyChanged("paged body identity or face count changed")
    return ordered


def _read(app, document, before, cursor, page_size, surface_kind, points_mm, samples_only,
          small_face_mm2, tessellation, region_mm):
    if type(tessellation) is not bool or (tessellation and (points_mm is not None or samples_only)):
        raise ValueError("invalid tessellation query")
    if points_mm is not None and not 1 <= len(points_mm) <= 32:
        raise ValueError("surface page requires 1 to 32 sample points when supplied")
    points = tuple(tuple(point) for point in points_mm) if points_mm is not None else ()
    region = None
    region_checks = []
    if region_mm is not None:
        region = (tuple(region_mm["center_mm"]), region_mm["radius_mm"])
    if cursor is None:
        bodies = _solid_bodies(app, document, 1)
        counts = tuple(_counts(bodies, "Face", TOTAL_LIMIT))
        offset, seen = 0, set()
        size, kind = page_size or DEFAULT_SIZE, surface_kind or "all"
    else:
        if before != cursor.state:
            raise PersistentReferenceTopologyChanged("configuration, stamp or document state changed between pages")
        size, kind = cursor.page_size, cursor.surface_kind
        if page_size not in (None, size) or surface_kind not in (None, kind):
            raise ValueError("cannot change page size or surface filter during traversal")
        if small_face_mm2 != cursor.small_face_mm2:
            raise ValueError("small_face_mm2 must be repeated unchanged on every surface page")
        if tessellation != cursor.tessellation:
            raise ValueError("tessellation must be repeated unchanged on every surface page")
        if samples_only != cursor.samples_only:
            raise ValueError("samples_only must be repeated unchanged on every surface page")
        if region != cursor.region:
            raise ValueError("region_mm must be repeated unchanged on every surface page")
        if points != cursor.points_mm:
            raise ValueError("points_mm must be repeated unchanged on every surface page")
        counts, offset, seen = cursor.counts, cursor.offset, cursor.seen
        bodies = _check_bodies(app, document, cursor.bodies, counts)
    extension = _com_value(document, "Extension")
    total = sum(counts)
    end = min(total, offset + size)
    rows = []
    candidates = []
    start = 0
    for b, (body, count) in enumerate(zip(bodies, counts)):
        if start >= end:
            break
        if start + count <= offset:
            start += count
            continue
        first = max(0, offset - start)
        if first:
            face = _member(cursor.previous, "GetNextFace")
            _require_same(app, face, cursor.following, "next face changed between pages")
        else:
            face = _com_value(body, "GetFirstFace")
        if face is None:
            raise PersistentReferenceTopologyChanged("nonempty solid has no starting face")
        for i in range(first, min(end - start, count)):
            _require_same(app, body, _member(face, "GetBody"), "face belongs to another solid")
            # Native resolution proves each identity. A repeated byte digest
            # can only reject an ambiguous traversal, never establish identity.
            reference, resolved = capture_and_resolve(app, extension, face)
            if not _identical(app, resolved, face):
                raise PersistentReferenceTopologyChanged("asymmetric face resolution")
            rebound = native_call(OP, "IModelDocExtension.GetPersistReference3",
                                  lambda: extension.GetPersistReference3(resolved))
            keys = {sha256(reference).digest(), sha256(_reference_bytes(rebound)).digest()}
            if not keys.isdisjoint(seen):
                raise PersistentReferenceTopologyChanged("ambiguous or repeated face in traversal")
            seen.update(keys)
            surface, actual = classify_surface(_member(face, "GetSurface"))
            matched = kind in ("all", actual)
            if matched and region is not None:
                from .windows_closest_points import sample_page
                hit, = sample_page([(b, i, face)], [list(region[0])])
                region_checks.append(dict(offset=start + i - offset, point_mm=hit["point_mm"],
                                          distance_mm=hit["distance_mm"]))
                matched = hit["distance_mm"] <= region[1]
            if matched:
                rows.append(dict(body_index=b, face_index=i, face=_surface_record(face, surface, actual)))
                if points or tessellation:
                    candidates.append((b, i, face))
            previous, face = face, _member(face, "GetNextFace")
            if (face is None) != (i + 1 == count):
                raise PersistentReferenceTopologyChanged("face chain length disagrees with GetFaceCount")
        start += count
    payload = dict(body_face_counts=list(counts), total_face_count=total, offset=offset,
                   visited_count=end - offset, page_size=size, surface_kind=kind,
                   faces=rows, has_more=end < total)
    if region is not None:
        payload.update(region_mm=dict(center_mm=list(region[0]), radius_mm=region[1]),
                       region_checks=region_checks)
    if small_face_mm2 is not None:
        payload["small_face_mm2"] = small_face_mm2
        payload["small_face_offsets"] = small_offsets(payload)
    if tessellation:
        from .windows_surface_tessellation import observe as observe_mesh
        payload["tessellation"] = observe_mesh(candidates, rows)
    if points:
        from .windows_closest_points import sample_page
        payload["page_samples"] = sample_page(candidates, [list(point) for point in points])
    _check_bodies(app, document, bodies, counts)
    continuation = (Continuation(before.copy(), bodies, counts, kind, size, end, previous, face, seen, points,
                                 samples_only, small_face_mm2, tessellation, region)
                    if end < total else None)
    return payload, continuation


def observe(app, document, stamp, cursor, *, page_size=None, surface_kind=None, points_mm=None,
            samples_only=False, small_face_mm2=None, tessellation=False, region_mm=None):
    result = {"ok": False, "action": OP}
    before = None
    try:
        before, edit, foreground = _state(app, document)
        result["observation"] = {"before": before, "unchanged": False}
        if _integer(_com_value(document, "GetType"), "GetType") != 1 or before["editing"]:
            raise PersistentReferenceUnsupportedScope("a part outside sketch edit is required")
        if before["update_stamp"] != stamp:
            raise PersistentReferenceTopologyChanged("part changed before surface traversal")
        payload, continuation = _read(app, document, before, cursor, page_size, surface_kind, points_mm,
                                      samples_only, small_face_mm2, tessellation, region_mm)
    except Exception as exc:
        result["error"] = _error(exc)
    finally:
        if before is not None:
            _finish_read(app, document, result, before, edit, foreground, "surface page")
    if "error" in result:
        return result, None
    result.update(ok=True, **payload)
    return result, continuation
