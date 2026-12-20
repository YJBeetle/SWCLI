"""Bind an exact face and publish a sketch ID only after post-edit verification."""
from ..face_circle import OP
from ..hosts.windows import _error
from ..hosts.windows_face_circle import create_circle
from ..hosts.windows_feature_inspection import _state


def run(context, values):
    from .operations import _observe_entities, _register_entities, _with_document

    registry, entry = context.documents, context.entry
    result = dict(action=OP, ok=False, mutation=dict(attempted=False, may_have_changed=False), cleanup_errors=[])
    session = context.session_id

    def check_target(stamp):
        if registry.resolve(context.document_id, session_id=session) is not entry:
            raise ValueError("document binding changed")
        if registry.require_lease(entry, session_id=session, lease_id=context.lease_id) is None:
            raise ValueError("writer lease required")
        desc = registry.describe(entry, session_id=session)
        if not desc["active"] or (stamp is not None and desc["update_stamp"] != stamp):
            raise ValueError("active document or update stamp changed")
        return desc

    try:
        stamp = context.expected_update_stamp
        check_target(stamp)
        state, _, _ = _state(context.app, entry.document)
        token = values["entity_id"]
        scope = dict(kind="face", configuration=state["configuration"], update_stamp=stamp)
        entry.entities.resolve(token, **scope)
        observed, bindings = _observe_entities(context, "face")
        if not observed["ok"]:
            result["error"] = observed["error"]
            return result
        _register_entities(context, observed, bindings, "face")
        target = entry.entities.resolve(token, **scope)
        feature, center, final = create_circle(context.app, entry.document, target.binding, values,
                                                stamp, check_target, result)
        desc = check_target(final)
        _with_document(result, registry, entry, session_id=session, descriptor=desc)
        result.update(values, ok=True, support_verified=True, center_sketch_mm=center,
                      update_stamp=final, sketch_id=registry.register_sketch(entry, feature))
    except Exception as exc:
        result.update(ok=False, error=_error(exc))
    finally:
        if result["mutation"]["may_have_changed"]:
            entry.entities.retire_scope()
    return result
