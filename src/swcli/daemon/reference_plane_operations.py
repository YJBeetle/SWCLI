"""Small public/STA bridge for P7; no independent host or reference registry."""
from .. import reference_planes as contract
from ..hosts import windows_reference_planes as host


def preflight_refusal(operation, error):
    """Only for a known refusal before the native handler has run."""
    return dict(ok=False, action=operation,
                error=dict(type=type(error).__name__, message=str(error)),
                mutation=dict(attempted=False, creation_returned=False, may_have_changed=False),
                cleanup_errors=[])


def run(context, values):
    from .operations import _with_document
    from ..result_schemas import validate_operation_result

    docs, entry = context.documents, context.entry
    if docs is None or entry is None:
        raise RuntimeError("explicit registered plane document required")
    plane = docs.resolve_feature(entry, values["feature_id"]) if "feature_id" in values else None
    sketch = docs.resolve_sketch(entry, values["sketch_id"]) if "sketch_id" in values else None

    def live(stamp=context.expected_update_stamp):
        if docs.resolve(context.document_id, session_id=context.session_id) is not entry:
            raise RuntimeError("plane document identity changed")
        state = docs.describe(entry, session_id=context.session_id)
        if not state["active"] or state["update_stamp"] != stamp:
            raise RuntimeError("plane document update stamp changed")
        if context.operation in contract.WRITES:
            docs.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id)

    if context.operation in contract.datum_planes.OPERATIONS:
        from ..hosts import windows_datum_planes

        document = entry.document

        def owned(stamp):
            live(stamp)
            if not host.same(context.app, document, entry.document):
                raise RuntimeError("datum document changed during native access")

        result = windows_datum_planes.run(
            context.app, document, context.operation, values, context.expected_update_stamp, owned,
            lambda handle: docs.resolve_feature(entry, handle),
            lambda feature: docs.register_feature(entry, feature))
        try:
            _with_document(result, docs, entry, session_id=context.session_id)
            validate_operation_result(context.operation, result)
            if result["ok"]:
                contract.datum_planes.correlate(
                    context.operation, result, values, context.expected_update_stamp)
        except Exception as exc:
            result = preserve_failure(context.operation, result, exc)
        return result

    result, new_plane, new_sketch = host.run(
        app=context.app, document=entry.document, operation=context.operation, values=values,
        expected_stamp=context.expected_update_stamp, check_live=live,
        plane=plane, sketch_feature=sketch)
    try:
        if new_plane is not None:
            feature_id = docs.register_feature(entry, new_plane)
        else:
            feature_id = values.get("feature_id")
        if new_sketch is not None:
            sketch_id = docs.register_sketch(entry, new_sketch)
        else:
            sketch_id = values.get("sketch_id")
        if "plane" in result:
            result["plane"]["feature_id"] = feature_id
        elif new_plane is not None:
            result["partial_feature_id"] = feature_id
        if sketch_id is not None:
            result["sketch_id"] = sketch_id
        _with_document(result, docs, entry, session_id=context.session_id)
        validate_operation_result(context.operation, result)
    except Exception as exc:
        result = preserve_failure(context.operation, result, exc)
    return result


def preserve_failure(operation, result, error):
    """Malformed observation/finalization must not erase first error or mutation."""
    import re
    from ..result_schemas import validate_operation_result

    def text(value):
        return str(value).encode("utf-8", errors="replace").decode("utf-8")[:4000]

    previous = result.get("error", {}) if isinstance(result, dict) else {}
    previous = previous if isinstance(previous, dict) else {}
    detail = {key: text(previous[key]) for key in ("type", "message", "stage")
              if isinstance(previous.get(key), str)}
    if not all(key in detail for key in ("type", "message")):
        detail = dict(type=type(error).__name__, message=text(error), stage="finalize")
    original = result if isinstance(result, dict) else {}
    mutation = original.get("mutation")
    if (not isinstance(mutation, dict) or set(mutation) != {"attempted", "creation_returned", "may_have_changed"}
            or any(type(value) is not bool for value in mutation.values())
            or mutation["creation_returned"] and not mutation["attempted"]
            or mutation["attempted"] and not mutation["may_have_changed"]
            or operation not in contract.WRITES and (mutation["attempted"] or mutation["creation_returned"])):
        mutation = dict(attempted=operation in contract.WRITES, creation_returned=False, may_have_changed=True)
    errors = original.get("cleanup_errors")
    errors = errors if isinstance(errors, list) else []
    cleanup = [dict(stage=text(item["stage"]), error=text(item["error"]))
               for item in errors if isinstance(item, dict)
               and isinstance(item.get("stage"), str) and isinstance(item.get("error"), str)]
    cleanup.append(dict(stage="finalize", error=text(error)))
    minimal = dict(ok=False, action=operation, mutation=mutation, cleanup_errors=cleanup, error=detail)
    partial = dict(original, **minimal)
    try:
        validate_operation_result(operation, partial)
        return partial
    except Exception:
        for field, prefix in (("partial_feature_id", "f"), ("sketch_id", "s")):
            value = original.get(field)
            if field == "partial_feature_id" and not value and isinstance(original.get("plane"), dict):
                value = original["plane"].get("feature_id")
            if field == "sketch_id" and operation not in (contract.CIRCLE, contract.SUPPORT):
                continue
            if isinstance(value, str) and re.fullmatch(prefix + r"-[a-z0-9]{6}", value):
                minimal[field] = value
        return minimal
