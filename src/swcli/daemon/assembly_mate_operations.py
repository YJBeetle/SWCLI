"""Read-only active assembly dispatch, before generic document activation."""
from ..assembly_mate_contracts import OPERATION, SCOPE
from ..hosts import windows_assembly_mates as native
from ..hosts.windows_assembly_target_observation import AssemblyTargetObservationError
from ..hosts.windows_document_preferences_guard import require_native_windows


def prepare_request(app, parameters, *, documents, session_id, document_id, expected_update_stamp, lease_id):
    from ..operation_schemas import validate_operation_request
    from .operations import DocumentUpdateConflict, DocumentUpdateStampUnavailable

    validate_operation_request(OPERATION, parameters, document_id=document_id,
                               expected_update_stamp=expected_update_stamp, lease_id=lease_id)
    if documents is None:
        raise RuntimeError("document registry is unavailable")
    entry = documents.resolve(document_id, session_id=session_id)
    identity = entry.assembly_targets
    identity.live()
    documents.require_lease(entry, session_id=session_id, lease_id=lease_id)
    native.require_active_assembly(app, entry.document, stage=native.STAGE)
    native.require(native.same(app, entry.document, identity.document), "registered assembly identity changed",
                   "AssemblyMateStale")
    try:
        require_native_windows()
    except ValueError as error:
        raise AssemblyTargetObservationError(
            "mate listing requires a proven native Windows host", "UnsupportedAssemblyMateScope") from error
    stamp = native.read(entry.document, "GetUpdateStamp")
    if type(stamp) is not int or stamp < 0:
        raise DocumentUpdateStampUnavailable("assembly update stamp is not a native integer")
    if stamp != expected_update_stamp:
        raise DocumentUpdateConflict("assembly update stamp differs from expected_update_stamp")
    return entry


def run(context, values):
    from ..result_schemas import validate_operation_result
    from .operations import _with_document

    entry = prepare_request(context.app, values, documents=context.documents,
                            session_id=context.session_id, document_id=context.document_id,
                            expected_update_stamp=context.expected_update_stamp, lease_id=context.lease_id)
    inventory = native.observe(context.app, entry.document, document_id=entry.document_id,
                               expected_update_stamp=context.expected_update_stamp)
    result = _with_document(
        dict(ok=True, action=OPERATION, scope=SCOPE, configuration=inventory.assembly["configuration"],
             update_stamp=inventory.assembly["update_stamp"], mates=inventory.mates,
             read_gate=dict(identity="assembly-mate-group", component_relationships_verified=True,
                            write_authorized=False, assembly=inventory.assembly, sources=inventory.sources)),
        context.documents, entry, session_id=context.session_id,
    )
    validate_operation_result(OPERATION, result)
    inventory.verify_context()
    context.documents.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id)
    return result
