"""Isolated K20 worker handlers. No two-hole depth binding is ever issued."""
from ..hosts.windows_three_hole_plate import create_plate, inspect_plate


def _bind(result, registry, entry, key, handle, register):
    if handle is not None:
        try:
            result[key] = register(entry, handle)
        except Exception as exc:
            result["ok"] = False
            result.setdefault("error", dict(type="K20RegistrationFailed", message=str(exc)))
            result.setdefault("warnings", []).append(dict(code=key + "-unavailable", message=str(exc)))


def create(context, values):
    from .operations import DocumentUpdateConflict, _with_document_or_observation_error
    registry, entry = context.documents, context.entry
    if registry is None or entry is None:
        raise RuntimeError("document registry is unavailable")

    def check_target(stamp):
        if registry.resolve(context.document_id, session_id=context.session_id) is not entry:
            raise DocumentUpdateConflict("K20 document changed")
        state = registry.describe(entry, session_id=context.session_id)
        if state["active"] is not True or type(state["update_stamp"]) is not int or state["update_stamp"] != stamp:
            raise DocumentUpdateConflict("K20 active document or stamp changed")
        if registry.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id) is None:
            raise DocumentUpdateConflict("K20 writer lease expired")

    result, sketch, boss = create_plate(app=context.app, document=entry.document,
        expected_stamp=context.expected_update_stamp, check_target=check_target, values=values)
    _bind(result, registry, entry, "sketch_id", sketch, registry.register_sketch)
    _bind(result, registry, entry, "feature_id", boss, registry.register_feature)
    result = _with_document_or_observation_error(result, context)
    if result["ok"]:
        doc = result["document"]
        if (doc["document_id"] != context.document_id or not doc["active"] or doc["path"]
                or not doc["modified"] or doc["update_stamp"] != result["update_stamp"]):
            result.update(ok=False, error=dict(type="DocumentUpdateConflict", message="K20 document changed"))
    return result


def inspect(context, values):
    from .operations import _with_document_or_observation_error
    registry, entry = context.documents, context.entry
    if registry is None or entry is None:
        raise RuntimeError("document registry is unavailable")
    feature = registry.resolve_feature(entry, values["feature_id"])
    result, sketch = inspect_plate(app=context.app, document=entry.document, feature=feature)
    result["feature_id"] = values["feature_id"]
    _bind(result, registry, entry, "sketch_id", sketch, registry.register_sketch)
    return _with_document_or_observation_error(result, context)
