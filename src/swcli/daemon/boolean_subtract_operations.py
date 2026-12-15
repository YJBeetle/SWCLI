"""B10 worker dispatch. No activation, name lookup, caller COM or swref2 writes."""
from .. import boolean_subtract as b10
from ..hosts import windows_boolean_subtract as native
from ..hosts.windows import _com_value
from ..hosts.windows_feature_inspection import _same


def _error(error):
    return dict(type=getattr(error, "code", type(error).__name__), message=str(error))


def run(context, values):
    from .operations import _with_document
    from ..result_schemas import validate_operation_result

    operation, docs, app = context.operation, context.documents, context.app
    result = dict(ok=False, action=operation, scope=b10.SCOPE, native_verified=False,
                  full_acceptance_eligible=False, main_feature_id=values["main_feature_id"],
                  tool_feature_id=values["tool_feature_id"])
    writing = operation == b10.CREATE
    if writing:
        result.update(mutation=b10.mutation(), cleanup_errors=[])
    entry = ticket = None
    try:
        b10.require(docs is not None, "document registry unavailable")
        entry = docs.resolve(context.document_id, session_id=context.session_id)
        context.entry = entry
        b10.require(_same(app, entry.document, _com_value(app, "ActiveDoc")), "document must already be active")

        def check_context():
            b10.require(docs.resolve(context.document_id, session_id=context.session_id) is entry,
                        "document generation changed", "SubtractTicketStale")
            b10.require(docs.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id) is not None,
                        "exclusive lease required", "DocumentLeaseNotFound")
            stamp = _com_value(entry.document, "GetUpdateStamp")
            b10.require(type(stamp) is int and stamp == context.expected_update_stamp,
                        "document update stamp changed", "DocumentUpdateConflict")
            b10.require(_same(app, entry.document, _com_value(app, "ActiveDoc")), "active document changed")

        check_context()
        roles = (values["main_feature_id"], values["tool_feature_id"])
        b10.require(roles[0] != roles[1], "main and tool features must differ")
        binding = (context.document_id, context.session_id, context.lease_id, context.expected_update_stamp, *roles)
        sources = tuple(docs.resolve_feature(entry, role) for role in roles)
        if not writing:
            # Replace authority before observing. A failed refresh cannot resurrect
            # the previous snapshot, even if native stamp later returns to it.
            entry.subtract_ticket = None
            operands = native.observe_operands(app, entry.document, *sources)
            check_context()
            ticket = b10.SubtractTicket.issue(binding, operands)
            if entry.subtract_source is not None:
                try:
                    native.require_native_calibration(app, docs, entry, context.session_id, entry.subtract_source)
                except b10.SubtractError:
                    pass  # keep read-only evidence, never arm this ticket later
                else:
                    ticket.source = entry.subtract_source
            result.update(ok=True, ticket_id=ticket.token, expires_in_seconds=60,
                          native_write_enabled=ticket.source is not None, update_stamp=context.expected_update_stamp)
        else:
            ticket = entry.subtract_ticket
            b10.require(isinstance(ticket, b10.SubtractTicket), "no live subtract preparation", "SubtractTicketStale")
            ticket.check(values["ticket_id"], binding)
            b10.require(all(_same(app, old, current) for old, current in zip(ticket.operands.features, sources)),
                        "source feature identity changed", "SubtractTicketStale")

            def commit():
                check_context()
                b10.require(entry.subtract_ticket is ticket, "preparation superseded", "SubtractTicketStale")
                ticket.check(values["ticket_id"], binding)
                native.revalidate(app, entry.document, ticket.operands)
                native.require_native_calibration(app, docs, entry, context.session_id, ticket.source)
                # Final context check follows the slow COM observation, not before.
                check_context()
                b10.require(entry.subtract_ticket is ticket, "preparation superseded", "SubtractTicketStale")
                ticket.check(values["ticket_id"], binding)
                ticket.consumed = True
                if entry.entities is not None:
                    entry.entities.retire_scope()

            feature, stamp = native.create_candidate(app, entry.document, ticket.operands, commit=commit,
                         registry=docs, entry=entry, session=context.session_id, source=ticket.source,
                         mutation=result["mutation"], cleanup_errors=result["cleanup_errors"],
                         on_returned=lambda created: setattr(ticket, "returned_feature", created))
            native.require_native_calibration(app, docs, entry, context.session_id, ticket.source, after=True)
            b10.require(docs.resolve(context.document_id, session_id=context.session_id) is entry and
                        entry.subtract_ticket is ticket and ticket.consumed, "lost document generation")
            feature_id = docs.register_feature(entry, feature)
            result.update(ok=True, feature=dict(feature_id=feature_id, name=_com_value(feature, "Name"), type="CombineBodies"),
                update_stamp=stamp, volume_accounting=dict(main_before_mm3=b10.MAIN_VOLUME,
                    tool_before_mm3=b10.TOOL_VOLUME, main_removed_mm3=b10.REMOVED_VOLUME,
                    result_mm3=b10.RESULT_VOLUME, all_solids_drop_mm3=b10.TOTAL_DROP))
        result = _with_document(result, docs, entry, session_id=context.session_id)
        validate_operation_result(operation, result)
        docs.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id)
        if not writing:
            check_context()
            entry.subtract_ticket = ticket
        return result
    except Exception as error:
        # Do not retain any apparent verified geometry/ticket on a late failure.
        for key in ("ticket_id", "expires_in_seconds", "native_write_enabled", "update_stamp", "volume_accounting", "feature"):
            result.pop(key, None)
        result.update(ok=False, error=_error(error))
        if entry is not None:
            current_ticket = entry.subtract_ticket
            if writing and current_ticket is not None and values.get("ticket_id") == getattr(current_ticket, "token", None):
                current_ticket.consumed = True
            try:
                result = _with_document(result, docs, entry, session_id=context.session_id)
            except Exception as cleanup:
                if writing:
                    result["cleanup_errors"].append(_error(cleanup))
                else:
                    result.setdefault("warnings", []).append(dict(code="subtract-description-failed", message=str(cleanup)))
        return result
    finally:
        if writing and entry is not None and result["mutation"]["attempted"]:
            entry.subtract_source = None  # unknown writes cannot be prepared again
