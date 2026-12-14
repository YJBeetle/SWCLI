"""Document/lease/identity integration for the isolated H8 candidate."""

from ..simple_hole import CREATE, VERIFY, verify_success
from ..hosts.windows_feature_inspection import _state
from ..hosts.windows_simple_holes import create_simple_hole, inspect_simple_hole, base_result, failure


def run(context, values):
    from .operations import _observe_entities, _register_entities, _with_document

    registry, entry = context.documents, context.entry
    result = base_result(context.operation)
    feature = None
    try:
        if registry is None or entry is None or entry.entities is None:
            raise RuntimeError("document/entity registry unavailable")
        if context.operation == CREATE:
            state, _, _ = _state(context.app, entry.document)
            token = values["entity_id"]
            entry.entities.resolve(token, kind="face", configuration=state["configuration"], update_stamp=state["update_stamp"])
            observed, bindings = _observe_entities(context, "face")
            if not observed["ok"]:
                result["error"] = observed["error"]
                return _with_document(result, registry, entry, session_id=context.session_id)
            _register_entities(context, observed, bindings, "face")
            state = observed["observation"]["after"]
            target = entry.entities.resolve(token, kind="face", configuration=state["configuration"], update_stamp=state["update_stamp"])

            def check_target(stamp):
                if registry.resolve(context.document_id, session_id=context.session_id) is not entry:
                    raise RuntimeError("H8 document binding changed")
                doc = registry.describe(entry, session_id=context.session_id)
                if not doc["active"] or type(doc["update_stamp"]) is not int or doc["update_stamp"] != stamp:
                    raise RuntimeError("H8 active document/stamp changed")
                registry.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id)
                fresh, _, _ = _state(context.app, entry.document)
                binding = entry.entities.resolve(token, kind="face", configuration=fresh["configuration"], update_stamp=fresh["update_stamp"])
                if binding is not target:
                    raise RuntimeError("H8 face binding changed")

            try:
                result, feature = create_simple_hole(app=context.app, document=entry.document, binding=target.binding,
                    values=values, expected_stamp=context.expected_update_stamp, check_target=check_target)
            except Exception:
                # No trustworthy adapter boundary after an unexpected exception.
                result["mutation"]["may_have_changed"] = True
                entry.entities.retire_scope()
                raise
            if result["mutation"]["may_have_changed"] or result["cleanup_errors"]:
                entry.entities.retire_scope()
        elif context.operation == VERIFY:
            from ..hosts.windows_simple_holes import verify_simple_hole_scope

            def check_scope_target(stamp):
                if registry.resolve(context.document_id, session_id=context.session_id) is not entry:
                    raise RuntimeError("scope verification document changed")
                doc = registry.describe(entry, session_id=context.session_id)
                if (doc["active"] is not True or doc["modified"] is not False
                        or type(doc["update_stamp"]) is not int or doc["update_stamp"] != stamp):
                    raise RuntimeError("scope verification state changed")
                if registry.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id) is None:
                    raise RuntimeError("scope verification lease expired")

            try:
                result, feature = verify_simple_hole_scope(app=context.app, document=entry.document,
                    expected_stamp=context.expected_update_stamp, check_target=check_scope_target)
            except Exception:
                result["mutation"]["may_have_changed"] = True
                raise
            finally:
                if result["mutation"]["may_have_changed"]:
                    entry.entities.retire_scope()
        else:
            expected = registry.resolve_feature(entry, values["feature_id"]) if "feature_id" in values else None
            result, feature = inspect_simple_hole(app=context.app, document=entry.document, expected_feature=expected)
        if feature is not None:
            result["feature_id"] = registry.register_feature(entry, feature)
        result = _with_document(result, registry, entry, session_id=context.session_id)
        if result["ok"]:
            verify_success(context.operation, result)
    except Exception as exc:
        failure(result, exc, "finalization")
    return result
