"""Read-only, document-bound witness face trace. No native handle leaves the worker."""

from ..face_trace import REBIND, decode, deformation_errors, encode, prove, validate_request
from ..hosts.windows import _com_value, _error
from ..hosts.windows_entity_observation import _identical
from ..hosts.windows_entity_references import capture_verified_reference, resolve_verified_reference
from ..hosts.windows_face_lineage import trace_face_references, trace_native_faces
from ..hosts.windows_surface_trace import observe_surface_samples
from ..hosts.windows_feature_inspection import _same, _state
from ..hosts.windows_multibody_references import scoped_path
from ..hosts.windows_trace_rectangles import observe_rectangles
from ..topology_references import _b64, _unb64


def _mode(document):
    return (_com_value(document, "IsOpenedReadOnly") is True
            and _com_value(document, "IsOpenedViewOnly") is False)


def _trace(app, document, values, scope, stamp):
    deform = values.get("allow_deformation", False)
    if deform:
        validate_request(values)
    previous = decode(values["reference"]) if "reference" in values else None
    if previous is not None and any(previous[key] != value for key, value in scope.items()):
        raise ValueError("face trace path, configuration or witnesses differ")
    extension = _com_value(document, "Extension")
    original = (resolve_verified_reference(extension, _unb64(previous["body"]))
                if previous is not None else None)
    if "bridge_mm" in values:
        body, faces, indices, evidence = observe_surface_samples(
            app, document, scope["witness_mm"], values["bridge_mm"],
            require_double_curvature=values.get("require_double_curvature", False),
            projection_limit_mm=values.get("projection_limit_mm"),
            **({"previous_face": _unb64(previous["faces"][0])} if deform else {}))
        if deform:
            distances = evidence.pop("distances_mm")
        shape = dict(bridge_mm=values["bridge_mm"], surface_evidence=evidence)
        if "projection_limit_mm" in values:
            shape.update(projection_limit_mm=values["projection_limit_mm"], projected_mm=evidence.pop("projected_mm"))
    else:
        body, plane, bounds, faces, indices = observe_rectangles(app, document, scope["witness_mm"])
        shape = dict(bounds=[list(rect) for rect in bounds], plane=list(plane))
    if previous is not None:
        pair = _identical(app, original, body), _identical(app, body, original)
        if pair != (True, True):
            raise ValueError("face trace body identity differs")

    def capture(entity):
        return _b64(capture_verified_reference(app, extension, entity))

    current = dict(scope, stamp=stamp, body=capture(body), faces=[capture(face) for face in faces],
                   indices=list(indices), **shape)
    if deform:
        errors = deformation_errors(previous, current, distances)
        relation = REBIND
    else:
        relation, old, new = prove(previous, current)
    links = []
    if previous is not None:
        if "bridge_mm" in shape:
            links = trace_native_faces(app, extension, previous["faces"], current["faces"])
        else:
            links = trace_face_references(app, extension, old, new)
    if deform:
        link, = links
        if link["status"] != 0 or link["match"] != 0:
            raise ValueError(f"deformation requires unique native face: status={link['status']} match={link['match']}")
    return dict(reference=encode(current), relation=relation, face_indices=list(indices),
                **({"deformation": errors} if deform else {}),
                **({"surface_evidence": evidence} if "bridge_mm" in shape else {}),
                native_status=[link["status"] for link in links],
                native_matches=[-1 if link["match"] is None else link["match"] for link in links])


def face_trace_operation(context, values, *, with_document):
    app, document = context.app, context.entry.document
    result = dict(ok=False, action=context.operation)
    before = path = mode = None
    try:
        before, edit, foreground = _state(app, document)
        result["observation"] = dict(before=before, unchanged=False)
        path = scoped_path(document, before)
        mode = _mode(document)
        if not mode or before["modified"]:
            raise ValueError("face trace requires a clean read-only part outside view-only mode")
        if before["update_stamp"] != context.expected_update_stamp:
            raise ValueError("face trace update stamp changed")
        scope = dict(path=path, configuration=before["configuration"], witness_mm=values["witness_mm"])
        staged = _trace(app, document, values, scope, before["update_stamp"])
    except Exception as exc:
        result["error"] = _error(exc)
    finally:
        if before is not None:
            try:
                after, edit_after, foreground_after = _state(app, document)
                unchanged = (before == after and _same(app, edit, edit_after)
                             and _same(app, foreground, foreground_after)
                             and _same(app, foreground_after, foreground)
                             and (path is None or scoped_path(document, after) == path)
                             and (mode is None or _mode(document) == mode))
                result["observation"].update(after=after, unchanged=unchanged)
                if not unchanged:
                    raise ValueError("face trace document or state changed")
            except Exception as exc:
                if "error" in result:
                    result.setdefault("warnings", []).append({
                        "code": "face-trace-final-state-check-failed", "message": str(exc)})
                else:
                    result["error"] = _error(exc)
    if "error" not in result:
        result.update(ok=True, **staged)
    try:
        return with_document(result, context.documents, context.entry, session_id=context.session_id)
    except Exception as exc:
        if "error" not in result:
            raise
        result.setdefault("warnings", []).append({
            "code": "face-trace-document-description-failed", "message": str(exc)})
        result["session_id"] = context.session_id
        return result
