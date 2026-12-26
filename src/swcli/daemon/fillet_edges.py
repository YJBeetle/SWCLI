"""Document registry and lease boundaries for selection-access fillet operations."""
from .. import fillet_edges as contract
from ..hosts import windows_fillet_edges as host
from ..hosts.windows_feature_inspection import _state
from ..hosts.windows_fillet_radius_edit import _matches, require


def execute(context, values, with_document):
    entry, registry, app = context.entry, context.documents, context.app
    result = dict(action=contract.OP, ok=False, requested=values, native_acceptance=False,
                  mutation=dict.fromkeys(contract.FLAGS, False), rollback_restored=True,
                  cleanup_errors=[], rebuilt=False)
    if "feature_id" in values:
        result["feature_id"] = values["feature_id"]
    stamp = context.expected_update_stamp
    session = context.session_id
    restored = None
    try:
        contract.validate(values)
        require(entry is not None and registry is not None, "document registry required")
        doc = entry.document
        state = _state(app, doc)[0]
        require(state["update_stamp"] == stamp, "stale document", "DocumentUpdateConflict")
        scope = dict(kind="edge", configuration=state["configuration"], update_stamp=stamp)
        bindings = [entry.entities.resolve(token, **scope).binding for token in values.get("add_entity_ids", [])]
        feature = registry.resolve_feature(entry, values["feature_id"]) if "feature_id" in values else None

        def check_target(expected):
            require(entry.document_id == context.document_id
                    and registry.resolve(context.document_id, session_id=session) is entry
                    and _matches(app, doc, entry.document)
                    and registry.require_lease(entry, session_id=session, lease_id=context.lease_id) is not None,
                    "fillet document or lease changed", "DocumentLeaseConflict")
            require(registry.describe(entry, session_id=session)["update_stamp"] == expected,
                    "fillet stamp changed", "DocumentUpdateConflict")
            if feature is not None:
                require(_matches(app, feature, registry.resolve_feature(entry, result["feature_id"])),
                        "registered fillet changed")
            if expected == stamp:
                for token, binding in zip(values.get("add_entity_ids", []), bindings):
                    require(entry.entities.resolve(token, **scope).binding is binding, "fillet edge binding changed")

        def register(created):
            nonlocal feature
            feature = created
            return registry.register_feature(entry, created)

        restored = host.execute(app, doc, values, bindings, feature, stamp, check_target, register, result)
    except Exception as exc:
        result["error"] = dict(type=getattr(exc, "code", type(exc).__name__), message=str(exc))
    if entry is not None and registry is not None:
        if result["mutation"]["may_have_changed"]:
            if restored is None:
                try:
                    state, editing, active = _state(app, doc)
                    require(editing is None and _matches(app, doc, active) and state["configuration"] == scope["configuration"],
                            "fillet failure left a changed context")
                    host._selected(app, host._com_value(doc, "SelectionManager"), ())
                except Exception as exc:
                    result["cleanup_errors"].append(dict(stage="verify-restoration", error=str(exc)))
            entry.entities.retire_scope()
            if result["mutation"]["setter_attempted"]:
                entry.fillet_radius_bindings.pop(values["feature_id"], None)
        try:
            with_document(result, registry, entry, session_id=session)
            if restored is not None:
                require(result["document"]["update_stamp"] == restored["update_stamp"]
                        and result["document"]["modified"] is restored["modified"]
                        and result["document"]["active"] is True, "final document changed")
                result["ok"] = True
                contract.validate_result(result)
        except Exception as exc:
            result["ok"] = False
            result.setdefault("error", dict(type="FilletFinalizationFailed", message=str(exc)))
            result["cleanup_errors"].append(dict(stage="finalize", error=str(exc)))
    return result
