"""Document-local authority and conservative finalization for cut-end operations."""

from .. import cut_end as contract
from ..hosts.windows_cut_end import apply
from ..hosts.windows_feature_inspection import _state
from .operations import DocumentUpdateConflict


def execute(context, values, with_document):
    registry, entry = context.documents, context.entry
    offset = contract.validate_parameters(context.operation, values)
    result = dict(ok=False, action=context.operation, feature_id=values["feature_id"], face_id=values["face_id"],
                  offset_mm=offset, initial_update_stamp=context.expected_update_stamp,
                  session_id=context.session_id, cleanup_errors=[],
                  mutation={key: False for key in contract.MUTATION_KEYS})

    def fail(exc, stage=None):
        result["ok"] = False
        result.pop("references", None)
        result.setdefault("error", dict(type=getattr(exc, "code", type(exc).__name__), message=str(exc)))
        if stage:
            result["mutation"]["may_have_changed"] = True
            result["cleanup_errors"].append(dict(stage=stage, error=str(exc)))

    try:
        if not registry or not entry or entry.entities is None:
            raise DocumentUpdateConflict("cut requires a document and its entity registry")
        state, _, _ = _state(context.app, entry.document)
        if state["update_stamp"] != context.expected_update_stamp:
            raise DocumentUpdateConflict("cut document changed before face lookup")
        feature = registry.resolve_feature(entry, values["feature_id"])
        binding = entry.entities.resolve(values["face_id"], kind="face", configuration=state["configuration"],
                                         update_stamp=state["update_stamp"]).binding

        def check_target(stamp):
            if (context.document_id != entry.document_id
                    or registry.resolve(context.document_id, session_id=context.session_id) is not entry
                    or registry.resolve_feature(entry, values["feature_id"]) is not feature
                    or registry.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id) is None):
                raise DocumentUpdateConflict("cut document, feature or lease changed")
            observed = registry.describe(entry, session_id=context.session_id)
            if observed["active"] is not True or observed["update_stamp"] != stamp:
                raise DocumentUpdateConflict("active part or update stamp changed")

        apply(context.app, entry.document, feature, binding, offset=offset,
              references=values.get("references"), result=result, check_target=check_target,
              mode=values.get("end_condition", contract.DEFAULT_END),
              previous=values.get("expected_offset_mm") if context.operation == contract.EDIT else None)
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
            check_target(result["final_update_stamp"])
            contract.validate_result(context.operation, result)
        except Exception as exc:
            fail(exc, "verify-final-state")
    return result
