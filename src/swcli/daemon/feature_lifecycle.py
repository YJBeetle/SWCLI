"""Retire all topology-dependent authority on any attempted feature state change."""

from ..feature_lifecycle import FLAGS, OP, require, require_part_update, validate
from ..hosts.windows import _error
from ..hosts.windows_feature_lifecycle import change as native_change
from ..hosts.windows_full_circle import _match


def _retire(entry):
    for mapping in (entry.features, entry.feature_ids_by_native_id, entry.sketches, entry.sketch_ids_by_native_id,
                    entry.dimensions, entry.dimensions_by_sketch, entry.circle_positions, entry.circle_count_bindings,
                    entry.fillet_radius_bindings, entry.surface_cursors):
        mapping.clear()
    entry.plate_depth_binding = entry.line_length_binding = None
    entry.subtract_ticket = entry.subtract_source = None
    entry.linear_pattern_edit_binding = entry.shell_edit_binding = None
    if entry.entities is not None:
        entry.entities.retire_scope()


def change(context, values, with_document):
    registry, entry, key = context.documents, context.entry, values["feature_id"]
    mutation = dict.fromkeys(FLAGS, False)
    result = dict(ok=False, action=OP, mutation=mutation, cleanup_errors=[], **values)
    try:
        validate(values)
        target = registry.resolve_feature(entry, key)
        document = entry.document

        def guard(stamp):
            # resolve() refreshes entry.document with a new COM wrapper. Check
            # the refreshed native document against the original, in both directions.
            live = registry.resolve(context.document_id, session_id=context.session_id)
            require(live is entry and entry.document_id == context.document_id,
                    "feature document registry entry changed")
            try:
                _match(context.app, document, live.document, "registered document")
            except Exception as exc:
                raise ValueError(f"feature document identity check failed: {exc}") from exc
            require(registry.resolve_feature(entry, key) is target, "registered feature binding changed")
            require(registry.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id)
                    is not None, "feature lease expired")
            desc = registry.describe(entry, session_id=context.session_id)
            require(desc["active"], "feature document is no longer active")
            require(desc["update_stamp"] == stamp == context.expected_update_stamp,
                    "feature document update stamp changed")

        guard(context.expected_update_stamp)
        final = native_change(context.app, document, target, result, guard)
        result["ok"] = True
    except Exception as exc:
        result["error"] = _error(exc)
    finally:
        if mutation["attempted"]:
            try:
                _retire(entry)
                mutation["ids_retired"] = True
            except Exception as exc:
                result["cleanup_errors"].append(dict(stage="retire", error=str(exc)))
                result["ok"] = False
                result.setdefault("error", _error(exc))
    try:
        with_document(result, registry, entry, session_id=context.session_id)
        if result["ok"]:
            desc = result["document"]
            require_part_update(desc, context.expected_update_stamp)
            require(desc["document_id"] == context.document_id and desc["update_stamp"] == final,
                    "document changed after verification")
    except Exception as exc:
        result["ok"] = False
        result.setdefault("error", _error(exc))
    return result


def preserve_worker_error(response, request, result, exc):
    """Keep the write boundary if the worker cannot restore state or validate metadata."""
    from ..result_schemas import validate_operation_result

    mutation = result.get("mutation")
    if not isinstance(mutation, dict) or mutation.get("attempted") is not True:
        return
    detail = dict(stage="worker", error=str(exc))
    partial = dict(result, ok=False, error=result.get("error") or _error(exc),
                   cleanup_errors=[*result.get("cleanup_errors", []), detail])
    try:
        validate_operation_result(OP, partial)
    except Exception:
        partial.pop("document", None)
        partial.pop("session_id", None)
        try:
            validate_operation_result(OP, partial)
        except Exception:
            partial = dict(ok=False, action=OP, error=_error(exc), cleanup_errors=[detail], mutation=mutation,
                           **request["parameters"])
    response["result"] = partial
