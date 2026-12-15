"""Independent S14 worker handler; no source/document activation or fallback."""
from ..hosts.windows_sweep_cuts import create_sweep_cut_windows_with_handle
from ..sweep_cut import preserve_failure, require


def execute_sweep_cut(context, values, *, describe):
    documents, entry = context.documents, context.entry
    require(documents is not None and entry is not None, "SweepCutContextUnavailable", "document registry required")
    sources = {key: documents.resolve_sketch(entry, values[key]) for key in ("sketch_id", "path_sketch_id")}

    def recheck():
        documents.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id)
        require(documents.describe(entry, session_id=context.session_id).get("update_stamp") == context.expected_update_stamp,
                "DocumentUpdateConflict", "document changed immediately before native cut")
        for key, source in sources.items():
            require(documents.resolve_sketch(entry, values[key]) is source,
                    "SweepCutSourceConflict", "registered source binding changed")

    result, feature = create_sweep_cut_windows_with_handle(
        app=context.app, document=entry.document, profile=sources["sketch_id"], path=sources["path_sketch_id"],
        expected_update_stamp=context.expected_update_stamp, recheck_context=recheck)
    result.update(values)
    if entry.entities is not None and (result["mutation"]["may_have_changed"] or result["cleanup_errors"]):
        try:
            entry.entities.retire_scope()
        except Exception as exc:
            result = preserve_failure(result, exc, stage="retire-entity-scope")
    if feature is not None:
        try:
            result.setdefault("feature", {})["feature_id"] = documents.register_feature(entry, feature)
        except Exception as exc:
            result = preserve_failure(result, exc, stage="register-created-feature")
    try:
        if result["ok"]:
            documents.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id)
        return describe(result, documents, entry, session_id=context.session_id)
    except Exception as exc:
        return preserve_failure(result, exc, stage="describe-document")
