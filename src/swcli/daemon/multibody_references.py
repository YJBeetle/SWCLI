"""Read-only multibody snapshot and comparison on the resident worker."""

from ..hosts.windows import _com_value, _error
from ..hosts.windows_feature_inspection import _same, _state
from ..hosts.windows_multibody_references import (
    capture_census, compare_census, confirm_census, describe_census, observe_census, scoped_path,
)
from ..hosts.windows_topology_references import PersistentReferenceScopeMismatch
from ..multibody_reference_contracts import COMPARE, POLICY, decode_snapshot, encode_snapshot


def multibody_reference_operation(context, values, *, with_document):
    result = {"ok": False, "action": context.operation}
    document = context.entry.document
    app = context.app
    before = path = None
    staged = {}
    try:
        before, edit, foreground = _state(app, document)
        result["observation"] = {"before": before, "unchanged": False}
        path = scoped_path(document, before)
        payload = decode_snapshot(values["reference"]) if context.operation == COMPARE else None
        scope = {"document_path": path, "configuration": before["configuration"]}
        if payload and any(payload[key] != value for key, value in scope.items()):
            raise PersistentReferenceScopeMismatch("saved path or exact configuration differs from snapshot")
        current = observe_census(app, document)
        extension = _com_value(document, "Extension")
        if payload is None:
            stamp = before["update_stamp"]
            staged["reference"] = encode_snapshot(dict(
                version=2, **scope, captured_update_stamp=stamp,
                bodies=capture_census(app, extension, current),
            ))
        else:
            stamp = payload["captured_update_stamp"]
            staged["correspondence"] = compare_census(
                app, extension, payload["bodies"], current, bidirectional=True)
            staged["native_status"] = 0
        staged.update(reference_scope=scope, topology_policy=POLICY,
                      captured_update_stamp=stamp, bodies=describe_census(current))
        confirm_census(app, current, observe_census(app, document))
    except Exception as exc:
        result["error"] = _error(exc)
        if type(getattr(exc, "native_status", None)) is int:
            result["native_status"] = exc.native_status
    finally:
        if before is not None:
            try:
                after, edit_after, foreground_after = _state(app, document)
                unchanged = (before == after and _same(app, edit, edit_after)
                             and _same(app, foreground, foreground_after)
                             and (path is None or scoped_path(document, after) == path))
                result["observation"].update(after=after, unchanged=unchanged)
                if not unchanged:
                    raise RuntimeError("multibody reference observation changed document/configuration/state")
            except Exception as exc:
                if "error" in result:
                    result.setdefault("warnings", []).append({
                        "code": "reference-final-state-check-failed", "message": str(exc)})
                else:
                    result["error"] = _error(exc)
    if "error" not in result:
        result.update(ok=True, **staged)
    try:
        return with_document(result, context.documents, context.entry, session_id=context.session_id)
    except Exception as exc:
        if "error" not in result:
            raise
        result.setdefault("warnings", []).append({
            "code": "reference-document-description-failed", "message": str(exc)})
        result["session_id"] = context.session_id
        return result
