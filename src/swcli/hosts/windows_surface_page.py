"""Read a bounded portion of the native face chain on the owning STA."""

from dataclasses import dataclass
from hashlib import sha256
from typing import Any, Set, Tuple

from ..surface_page import DEFAULT_SIZE, OP, TOTAL_LIMIT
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


def _member(face, name):
    # Owner identity needs only the raw pointer. Surface and successor
    # properties are read lazily on the owning worker thread.
    from win32com.client.dynamic import DumbDispatch

    raw = face_dispatch(face, name, OP)
    if raw is None or name == "GetBody":
        return raw
    return DumbDispatch(raw)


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


def _read(app, document, before, cursor, page_size, surface_kind):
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
        counts, offset, seen = cursor.counts, cursor.offset, cursor.seen
        bodies = _check_bodies(app, document, cursor.bodies, counts)
    extension = _com_value(document, "Extension")
    total = sum(counts)
    end = min(total, offset + size)
    rows = []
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
            if kind in ("all", actual):
                rows.append(dict(body_index=b, face_index=i, face=_surface_record(face, surface, actual)))
            previous, face = face, _member(face, "GetNextFace")
            if (face is None) != (i + 1 == count):
                raise PersistentReferenceTopologyChanged("face chain length disagrees with GetFaceCount")
        start += count
    _check_bodies(app, document, bodies, counts)
    continuation = (Continuation(before.copy(), bodies, counts, kind, size, end, previous, face, seen)
                    if end < total else None)
    return dict(body_face_counts=list(counts), total_face_count=total, offset=offset,
                visited_count=end - offset, page_size=size, surface_kind=kind,
                faces=rows, has_more=end < total), continuation


def observe(app, document, stamp, cursor, *, page_size=None, surface_kind=None):
    result = {"ok": False, "action": OP}
    before = None
    try:
        before, edit, foreground = _state(app, document)
        result["observation"] = {"before": before, "unchanged": False}
        if _integer(_com_value(document, "GetType"), "GetType") != 1 or before["editing"]:
            raise PersistentReferenceUnsupportedScope("a part outside sketch edit is required")
        if before["update_stamp"] != stamp:
            raise PersistentReferenceTopologyChanged("part changed before surface traversal")
        payload, continuation = _read(app, document, before, cursor, page_size, surface_kind)
    except Exception as exc:
        result["error"] = _error(exc)
    finally:
        if before is not None:
            _finish_read(app, document, result, before, edit, foreground, "surface page")
    if "error" in result:
        return result, None
    result.update(ok=True, **payload)
    return result, continuation
