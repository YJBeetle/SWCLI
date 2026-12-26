"""Route only current, explicitly leased Move Face operations to the active STA."""
from .. import move_face as contract
from ..hosts.windows_feature_inspection import _state
from ..hosts.windows_move_face import apply
from .operations import DocumentUpdateConflict


def execute(context, values, with_document):
    registry, entry = context.documents, context.entry
    contract.validate_parameters(context.operation, values)
    result = dict(ok=False, action=context.operation, inputs=values, initial_update_stamp=context.expected_update_stamp,
                  session_id=context.session_id, cleanup_errors=[], mutation={key: False for key in contract.MUTATION})

    def fail(exc, stage=None):
        result["ok"] = False
        result.pop("references", None)
        result.setdefault("error", dict(type=getattr(exc, "code", type(exc).__name__), message=str(exc)))
        if stage:
            result["cleanup_errors"].append(dict(stage=stage, error=str(exc)))

    def check(stamp):
        if (context.document_id != entry.document_id
                or registry.resolve(context.document_id, session_id=context.session_id) is not entry
                or registry.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id) is None):
            raise DocumentUpdateConflict("Move Face document or lease changed")
        observed = registry.describe(entry, session_id=context.session_id)
        if observed["active"] is not True or observed["update_stamp"] != stamp:
            raise DocumentUpdateConflict("Move Face active document or stamp changed")

    try:
        if registry is None or entry is None or entry.entities is None:
            raise DocumentUpdateConflict("Move Face needs an entity registry")
        check(context.expected_update_stamp)
        bindings = {}
        if context.operation == contract.CREATE:
            state = _state(context.app, entry.document)[0]
            for key, kind in (("face", "face"), ("direction", "edge")):
                if key + "_id" in values:
                    bindings[key] = entry.entities.resolve(
                        values[key + "_id"], kind=kind, configuration=state["configuration"],
                        update_stamp=context.expected_update_stamp).binding
        apply(context.app, entry.document, result, bindings, check)
    except Exception as exc:
        fail(exc)
    if registry is not None and entry is not None:
        try:
            with_document(result, registry, entry, session_id=context.session_id)
        except Exception as exc:
            fail(exc, "describe-document")
        if result["mutation"]["may_have_changed"] and entry.entities is not None:
            try:
                entry.entities.retire_scope()
            except Exception as exc:
                fail(exc, "retire-entity-scope")
    if result["ok"]:
        try:
            check(result["final_update_stamp"])
            contract.validate_result(context.operation, result)
        except Exception as exc:
            fail(exc, "final-state")
    return result
