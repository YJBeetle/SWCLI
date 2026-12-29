"""Read-only multibody snapshot and comparison on the resident worker."""

from ..hosts.windows import _com_value, _error
from ..hosts.windows_feature_inspection import _same, _state
from ..hosts.windows_multibody_references import (
    capture_census, compare_census, confirm_census, describe_census, observe_census, scoped_path,
)
from ..hosts.windows_topology_references import PersistentReferenceScopeMismatch
from ..multibody_reference_contracts import ADDITIONS, COMPARE, POLICY, decode_snapshot, encode_snapshot


def multibody_reference_operation(context, values, *, with_document):
    result = {"ok": False, "action": context.operation}
    document = context.entry.document
    app = context.app
    before = path = None
    staged = {}
    diagnostic = None
    try:
        before, edit, foreground = _state(app, document)
        result["observation"] = {"before": before, "unchanged": False}
        path = scoped_path(document, before)
        large = values.get("large_topology", False)
        payload = decode_snapshot(values["reference"], large=large) if context.operation == COMPARE else None
        scope = {"document_path": path, "configuration": before["configuration"]}
        if payload and any(payload[key] != value for key, value in scope.items()):
            raise PersistentReferenceScopeMismatch("saved path or exact configuration differs from snapshot")
        extension = _com_value(document, "Extension")
        additions = values.get("allow_added_members", False)
        if additions and (not large or payload is None):
            raise ValueError("additions require large topology comparison")
        if large:
            from ..hosts.windows_large_topology import confirm_large, observe_large
            current, members = observe_large(app, document, extension, payload, allow_added_members=additions)
            staged["large_topology"] = True
        else:
            current = observe_census(app, document)
        if payload is None:
            stamp = before["update_stamp"]
            staged["reference"] = encode_snapshot(dict(
                version=3 if large else 2, **scope, captured_update_stamp=stamp,
                bodies=members if large else capture_census(app, extension, current),
            ), large=large)
        else:
            stamp = payload["captured_update_stamp"]
            staged["correspondence"] = members if large else compare_census(
                app, extension, payload["bodies"], current, bidirectional=True)
            staged["native_status"] = 0
            if additions:
                staged["added_members"] = []
                for row in members:
                    body = current[row["body"]]
                    extra = {"body": row["body"]}
                    for kind in ("faces", "edges"):
                        mapped = set(row[kind])
                        extra[kind] = [i for i in range(len(getattr(body, kind))) if i not in mapped]
                    staged["added_members"].append(extra)
        staged.update(reference_scope=scope, topology_policy=ADDITIONS if additions else POLICY,
                      captured_update_stamp=stamp, bodies=describe_census(current))
        if large:
            confirm_large(app, document, current)
        else:
            confirm_census(app, current, observe_census(app, document))
    except Exception as exc:
        result["error"] = _error(exc)
        diagnostic = getattr(exc, "topology_diagnostic", None)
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
    if diagnostic and result["observation"]["unchanged"]:
        result["topology_diagnostic"] = diagnostic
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
