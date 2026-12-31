"""Diagnostic links only, independent of geometric face partition proofs."""

from .windows_entity_references import _resolve_native, resolve_verified_reference
from ..topology_references import _unb64


def _pair(app, a, b):
    pair = [app.IsSame(a, b), app.IsSame(b, a)]
    if any(type(x) is not int or x not in (0, 1) for x in pair) or pair[0] != pair[1]:
        raise ValueError("ambiguous native face comparison")
    return pair


def trace_face_references(app, extension, previous, current):
    """Use only within a verified body and configuration. Never return live handles."""
    if not 1 <= len(previous) <= 64 or not 1 <= len(current) <= 64:
        raise ValueError("invalid face trace size")
    for group in (previous, current):
        if any(face.scope != previous[0].scope or face.plane != previous[0].plane for face in group):
            raise ValueError("different scope or oriented plane")
    return trace_native_faces(app, extension, [f.identity for f in previous], [f.identity for f in current])


def trace_native_faces(app, extension, previous, current):
    """Resolve references only after the caller has verified body identity and geometry."""
    targets = []
    for face in current:
        obj = resolve_verified_reference(extension, _unb64(face))
        if any(_pair(app, obj, other)[0] for other in targets):
            raise ValueError("duplicate current face")
        targets.append(obj)
    links = []
    for face in previous:
        obj, status = _resolve_native(extension, _unb64(face))
        if type(status) is not int or status < 0 or (status == 0 and obj is None):
            raise ValueError("invalid native face status")
        pairs = [_pair(app, obj, other) for other in targets] if status == 0 else []
        matches = [i for i, pair in enumerate(pairs) if pair[0]]
        if len(matches) > 1:
            raise ValueError("ambiguous face resolution")
        links.append(dict(status=status, present=obj is not None, pairs=pairs,
                          match=matches[0] if matches else None))
    return links
