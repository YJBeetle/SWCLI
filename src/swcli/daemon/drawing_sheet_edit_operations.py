"""E22 document/lease integration, kept separate from shared operation handlers."""
from .. import drawing_sheet_edits as edits
from ..hosts.windows_drawing_sheet_edits import WindowsSheetMetadata
from ..hosts.windows_blank_sheet_rename import BlankCopyEdit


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
            if isinstance(backend, BlankCopyEdit):
                edits.require(docs.resolve(context.document_id, session_id=context.session_id) is entry,
                              "registered drawing changed")
                backend.check_live_document()
            lease = docs.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id)
            edits.require(lease is not None and lease["expires_in_seconds"] > 0, "live writer lease required")

        bound = ((operation == edits.RENAME and edits.blank_request(values))
                 or (operation == edits.REORDER and "source_sha256" in values))
        if bound and entry.blank_sheet_binding is not None:
            edits.require(before["active"] is before["current"] is True, "current active drawing required")
            backend = BlankCopyEdit(context.app, entry, before["path"], context.expected_update_stamp,
                                    context.session_id, operation, values)
        else:
            backend = WindowsSheetMetadata(context.app, entry.document, before["path"], context.expected_update_stamp)
            if operation == edits.INSPECT and values.get("allow_modified_read_only") is True:
                backend.dirty = before["modified"]
        result = edits.run_edit(backend, operation, values, live)
        if not result["ok"]:
            return result
        result = _with_document(result, docs, entry, session_id=context.session_id)
        edits.require(result["document"]["path"] == before["path"], "drawing path changed")
        if operation == edits.INSPECT:
            edits.require(result["document"]["modified"] is before["modified"], "drawing dirty state changed")
        validate_operation_result(operation, result)
        backend.recheck_identity()
        if operation in edits.WRITES:
            live()
        return result
    except Exception as exc:
        if result is not None and operation in edits.WRITES:
            return edits.preserve_failure(operation, result, exc) or edits.failure(operation, exc)
        return edits.failure(operation, exc)
