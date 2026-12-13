"""E22 document/lease integration, kept separate from shared operation handlers."""
from .. import drawing_sheet_edits as edits
from ..hosts.windows_drawing_sheet_edits import WindowsSheetMetadata


def run(context, values):
    from .operations import _with_document
    from ..result_schemas import validate_operation_result

    operation = context.operation
    result = None
    try:
        docs, entry = context.documents, context.entry
        edits.require(docs is not None and entry is not None, "document registry unavailable")
        before = docs.describe(entry, session_id=context.session_id)

        def live():
            lease = docs.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id)
            edits.require(lease is not None and lease["expires_in_seconds"] > 0, "live writer lease required")

        backend = WindowsSheetMetadata(context.app, entry.document, before["path"], context.expected_update_stamp)
        result = edits.run_edit(backend, operation, values, live)
        if not result["ok"]:
            return result
        result = _with_document(result, docs, entry, session_id=context.session_id)
        edits.require(result["document"]["path"] == before["path"], "drawing path changed")
        validate_operation_result(operation, result)
        backend.recheck_identity()
        if operation in edits.WRITES:
            live()
        return result
    except Exception as exc:
        if result is not None and operation in edits.WRITES:
            return edits.preserve_failure(operation, result, exc) or edits.failure(operation, exc)
        return edits.failure(operation, exc)
