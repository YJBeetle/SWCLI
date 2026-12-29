"""Native body and per-body topology enumeration and reference comparison."""

from dataclasses import dataclass
from typing import Any, Tuple

from .native_trace import native_call
from .windows import _com_value, _error
from .windows_feature_inspection import _same, _state
from .windows_edge_geometry import observe_edge_geometry
from .windows_entity_observation import (
    _geometry, _identical, _integer, _sequence, confirm_face_chain, solid_face_member,
)
from .windows_entity_references import _resolve_native, capture_verified_reference
from .windows_topology_references import (
    PersistentReferenceNativeState, PersistentReferenceScopeMismatch,
    PersistentReferenceTopologyChanged,
)
from ..multibody_reference_contracts import MAX_BODIES, MAX_MEMBERS
from ..topology_references import _b64, _unb64, document_path


class PersistentReferenceUnsupportedScope(RuntimeError):
    """Full native topology is outside the bounded part scope."""


@dataclass(frozen=True)
class BodyCensus:
    body: Any
    faces: Tuple[Any, ...]
    edges: Tuple[Any, ...]


def scoped_path(document, state):
    if _integer(_com_value(document, "GetType"), "GetType") != 1 or state["editing"]:
        raise PersistentReferenceUnsupportedScope("a part outside sketch edit is required")
    count = _integer(_com_value(document, "GetConfigurationCount"), "GetConfigurationCount")
    names = _sequence(_com_value(document, "GetConfigurationNames"), "GetConfigurationNames")
    if count != 1 or names != (state["configuration"],):
        raise PersistentReferenceScopeMismatch("exactly one active named configuration is required")
    return document_path(_com_value(document, "GetPathName"))


def _unique_index(app, obj, candidates, label, *, bidirectional=False):
    matches = [index for index, candidate in enumerate(candidates)
               if _identical(app, obj, candidate)]
    if len(matches) != 1:
        raise PersistentReferenceTopologyChanged(f"{label} is absent or ambiguous in the native census")
    if bidirectional and matches != [i for i, candidate in enumerate(candidates)
                                     if _identical(app, candidate, obj)]:
        raise PersistentReferenceTopologyChanged(f"asymmetric identity for {label}")
    return matches[0]


def _counts(solids, kind, limit=MAX_MEMBERS):
    name = f"Get{kind}Count"
    counts = [_integer(_com_value(body, name), name) for body in solids]
    for index, count in enumerate(counts):
        if count < 1:
            raise PersistentReferenceUnsupportedScope(f"{kind} census requires at least one member "
                                                      f"(body_index={index}, actual={count})")
    total = sum(counts)
    if total > limit:
        raise PersistentReferenceUnsupportedScope(
            f"{kind} census exceeds total limit (actual={total}, limit={limit})")
    return counts


def _members(app, body, kind, remaining):
    """Assembly callers supply a limit, not a previously observed count."""
    count, = _counts((body,), kind, remaining)
    return _read_members(app, body, kind, count)


def _read_members(app, body, kind, count):
    members = _sequence(_com_value(body, f"Get{kind}s"), f"Get{kind}s")
    if len(members) != count:
        raise PersistentReferenceTopologyChanged(f"incomplete native {kind} census")
    _confirm_members(app, body, kind, members)
    return members


def _confirm_members(app, body, kind, members):
    for index, member in enumerate(members):
        if not _identical(app, body, _com_value(member, "GetBody")):
            raise PersistentReferenceTopologyChanged(f"native {kind} belongs to another body")
        if any(_identical(app, member, preceding) for preceding in members[:index]):
            raise PersistentReferenceTopologyChanged(f"repeated native {kind} in the census")


def confirm_enumerated_solid_faces(app, body, faces):
    """Reuse an already bounded, complete single-solid face enumeration."""
    _confirm_members(app, body, "Face", faces)
    return [BodyCensus(body, faces, ())]


def _solid_bodies(app, document, minimum):
    solids = _sequence(native_call("multibody-reference", "IPartDoc.GetBodies2(solids)",
                                   lambda: document.GetBodies2(0, False)), "solid bodies")
    sheets = _sequence(native_call("multibody-reference", "IPartDoc.GetBodies2(sheets)",
                                   lambda: document.GetBodies2(1, False)), "sheet bodies")
    if not minimum <= len(solids) <= MAX_BODIES or sheets:
        raise PersistentReferenceUnsupportedScope(f"{minimum} to {MAX_BODIES} solids and no sheet bodies are required")
    for index, body in enumerate(solids):
        if any(_identical(app, body, previous) for previous in solids[:index]):
            raise PersistentReferenceTopologyChanged("repeated native solid body in the census")
    return solids


def _body_counts(body):
    faces = _integer(_com_value(body, "GetFaceCount"), "GetFaceCount")
    edges = _integer(_com_value(body, "GetEdgeCount"), "GetEdgeCount")
    if faces < 0 or edges < 0:
        raise PersistentReferenceUnsupportedScope("negative topology count")
    return {"face_count": faces, "edge_count": edges}


def _finish_read(app, document, result, before, edit, foreground, label):
    try:
        after, edit_after, foreground_after = _state(app, document)
        unchanged = (before == after and _same(app, edit, edit_after)
                     and _same(app, foreground, foreground_after))
        result["observation"].update(after=after, unchanged=unchanged)
        if not unchanged:
            raise RuntimeError(f"document state changed during {label} observation")
    except Exception as exc:
        if "error" in result:
            result["warnings"] = [{"code": f"{label}-state-check-failed", "message": str(exc)}]
        else:
            result["error"] = _error(exc)


def observe_counts(app, document):
    """Count only. Never enumerate members or register topology handles."""
    from ..multibody_reference_contracts import count_summary

    result = {"ok": False, "action": "entity.counts"}
    before = None
    try:
        before, edit, foreground = _state(app, document)
        result["observation"] = {"before": before, "unchanged": False}
        if _integer(_com_value(document, "GetType"), "GetType") != 1 or before["editing"]:
            raise PersistentReferenceUnsupportedScope("a part outside sketch edit is required")
        solids = _solid_bodies(app, document, 1)
        rows = [_body_counts(body) for body in solids]
        current = _solid_bodies(app, document, 1)
        if len(current) != len(solids):
            raise PersistentReferenceTopologyChanged("solid count changed")
        matched = set()
        for body, expected in zip(solids, rows):
            index = _unique_index(app, body, current, "counted solid", bidirectional=True)
            if index in matched or _body_counts(current[index]) != expected:
                raise PersistentReferenceTopologyChanged("solid identity or counts changed")
            matched.add(index)
    except Exception as exc:
        result["error"] = _error(exc)
    finally:
        if before is not None:
            _finish_read(app, document, result, before, edit, foreground, "count")
    if "error" not in result:
        result.update(ok=True, **count_summary(rows))
    return result


def observe_census(app, document, *, faces_only=False):
    solids = _solid_bodies(app, document, 1 if faces_only else 2)
    census = []
    # Reject oversized parts before fetching any arrays or comparing member identities.
    face_counts = _counts(solids, "Face")
    edge_counts = [] if faces_only else _counts(solids, "Edge")
    for index, body in enumerate(solids):
        faces = _read_members(app, body, "Face", face_counts[index])
        edges = () if faces_only else _read_members(app, body, "Edge", edge_counts[index])
        census.append(BodyCensus(body, faces, edges))
    return census


# Volume comparisons keep faces only for the lifetime of the request.
# Persistent snapshots and operations that expose faces retain MAX_MEMBERS.
MAX_VOLUME_FACES = 2048


def _volume_member(obj, method):
    return solid_face_member(obj, method, "volume-diff", PersistentReferenceTopologyChanged)


def observe_volume_census(app, document):
    solids = _solid_bodies(app, document, 1)
    counts = _counts(solids, "Face", MAX_VOLUME_FACES)
    result = []
    for body, count in zip(solids, counts):
        if count <= MAX_MEMBERS:
            faces = _read_members(app, body, "Face", count)
        else:
            faces = _sequence(_volume_member(body, "GetFaces"), "GetFaces")
            if len(faces) != count:
                raise PersistentReferenceTopologyChanged("incomplete volume face census")
            confirm_face_chain(app, body, faces, "volume", _volume_member, PersistentReferenceTopologyChanged)
            for face in faces:
                owner = _volume_member(face, "GetBody")
                if not _identical(app, body, owner) or not _identical(app, owner, body):
                    raise PersistentReferenceTopologyChanged("volume face owner mismatch")
        result.append(BodyCensus(body, faces, ()))
    return result


def capture_census(app, extension, census):
    def capture(obj):
        return _b64(capture_verified_reference(app, extension, obj))

    return [{"body": capture(row.body), "faces": [capture(face) for face in row.faces],
             "edges": [capture(edge) for edge in row.edges]} for row in census]


def _resolve(extension, ref):
    obj, status = _resolve_native(extension, _unb64(ref))
    if type(status) is not int or status != 0 or obj is None:
        raise PersistentReferenceNativeState(status)
    return obj


def compare_census(app, extension, original, current, *, bidirectional=False):
    if len(original) != len(current):
        raise PersistentReferenceTopologyChanged("complete solid body count changed")
    body_objects = [row.body for row in current]
    mapping = []
    seen_bodies = set()
    for stored in original:
        body = _resolve(extension, stored["body"])
        index = _unique_index(app, body, body_objects, "resolved body", bidirectional=bidirectional)
        if index in seen_bodies:
            raise PersistentReferenceTopologyChanged("multiple stored bodies resolve to one solid")
        seen_bodies.add(index)
        row = {"body": index}
        for kind in ("faces", "edges"):
            members = getattr(current[index], kind)
            if len(stored[kind]) != len(members):
                raise PersistentReferenceTopologyChanged(f"complete per-body {kind} count changed")
            matches = []
            for reference in stored[kind]:
                member = _resolve(extension, reference)
                target = _unique_index(app, member, members, f"resolved {kind} member of the stored body",
                                       bidirectional=bidirectional)
                if target in matches:
                    raise PersistentReferenceTopologyChanged(f"multiple stored {kind} resolve to one member")
                matches.append(target)
            row[kind] = matches
        mapping.append(row)
    return mapping


def _permutation(app, previous, current, label):
    if len(previous) != len(current):
        raise PersistentReferenceTopologyChanged(f"{label} count changed during observation")
    indices = [_unique_index(app, member, current, f"observed {label}", bidirectional=True)
               for member in previous]
    if len(set(indices)) != len(current):
        raise PersistentReferenceTopologyChanged(f"multiple observed {label} map to one native object")
    return indices


def confirm_volume_census(app, before, after):
    order = _permutation(app, [row.body for row in before], [row.body for row in after], "solid body")
    for row, index in zip(before, order):
        old, new = row.faces, after[index].faces
        if len(old) != len(new):
            raise PersistentReferenceTopologyChanged("faces count changed during observation")
        if len(old) <= MAX_MEMBERS:
            _permutation(app, old, new, "faces")
            continue
        # Both enumerations already matched their respective native chains.
        # Reject order changes rather than falling back to a quadratic match.
        for pos, (first, second) in enumerate(zip(old, new)):
            if not _identical(app, first, second) or not _identical(app, second, first):
                raise PersistentReferenceTopologyChanged(f"volume face changed at index {pos}")


def confirm_census(app, before, after):
    order = _permutation(app, [row.body for row in before], [row.body for row in after], "solid body")
    for row, index in zip(before, order):
        fresh = after[index]
        for kind in ("faces", "edges"):
            _permutation(app, getattr(row, kind), getattr(fresh, kind), kind)


def describe_census(census):
    return [{"faces": [_geometry(face) for face in row.faces],
             "edges": [observe_edge_geometry(edge) for edge in row.edges]} for row in census]


def _selected_faces(app, census, registry, ids, state):
    if len(census) != 1 or registry is None:
        raise ValueError("live face IDs require one registered solid")
    row, = census
    selected = {}
    for token in ids:
        binding = registry.resolve(token, kind="face", configuration=state["configuration"],
                                   update_stamp=state["update_stamp"]).binding
        index = _unique_index(app, binding.face, row.faces, "candidate face")
        if (index in selected or not _identical(app, row.faces[index], binding.face)
                or not _identical(app, row.body, binding.body) or not _identical(app, binding.body, row.body)):
            raise ValueError("candidate face or body identity changed")
        selected[index] = token
    return selected


def observe_surfaces(app, document, *, points=None, normals=False, tie_details=False, face_ids=None, registry=None):
    """Read the current configuration only. No persistent IDs or edge traversal."""
    result = {"ok": False, "action": "entity.surfaces" if points is None else "entity.closest-points"}
    before = None
    try:
        before, edit, foreground = _state(app, document)
        result["observation"] = {"before": before, "unchanged": False}
        if _integer(_com_value(document, "GetType"), "GetType") != 1 or before["editing"]:
            raise PersistentReferenceUnsupportedScope("a part outside sketch edit is required")
        census = observe_census(app, document, faces_only=True)
        bodies = [{"faces": [_geometry(face) for face in row.faces]} for row in census]
        if points is not None:
            from .windows_closest_points import sample_faces
            selected = None if face_ids is None else _selected_faces(app, census, registry, face_ids, before)
            samples = sample_faces(census, points, selected=selected, normals=normals, tie_details=tie_details)
        confirm_census(app, census, observe_census(app, document, faces_only=True))
    except Exception as exc:
        result["error"] = _error(exc)
    finally:
        if before is not None:
            _finish_read(app, document, result, before, edit, foreground, "surface")
    if "error" not in result:
        result.update(ok=True, bodies=bodies, body_count=len(bodies),
                      face_count=sum(len(row.faces) for row in census))
        if points is not None:
            result.update(samples=samples, coordinate_system="part-model", distance_kind="unsigned")
            if selected is not None:
                result["candidates"] = [dict(face_index=i, face_id=token) for i, token in selected.items()]
    return result
