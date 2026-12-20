"""A12 registry authority and result finalization; no native scheduling."""
from dataclasses import replace

from ..linear_pattern_edit import EDIT, INSPECT, VERIFY, LinearPatternEditBinding
from ..hosts.windows_feature_inspection import _state
from .operations import DocumentUpdateConflict


def record_created(context, values, result, created):
    """Only a successful 8 mm creation can start a sequence of verified edits."""
    capture = values.get("include_references") is True
    if result.get("ok") is not True:
        return result
    context.entry.linear_pattern_preparation_used = True
    if values["pitch_mm"] != 8 and not capture:
        return result
    try:
        from ..result_schemas import validate_operation_result
        validate_operation_result("feature.linear-pattern", result)
        pattern, seed, direction = (created[k] for k in ("pattern", "seed", "direction"))
        feature_id = result["feature"]["feature_id"]
        state, _, foreground = _state(context.app, context.entry.document)
        if (not context.session_id or not context.lease_id or state["editing"]
                or context.documents.resolve_feature(context.entry, feature_id) is not pattern):
            raise DocumentUpdateConflict("exact generated pattern binding unavailable")
        if capture:
            from ..hosts.windows_linear_pattern_observation import reference_identity, same
            document = context.entry.document
            same(context.app, document, foreground, "active document")
            refs, _ = reference_identity(context.app, document, created)
            after, _, active = _state(context.app, document)
            same(context.app, document, active, "active document after reference capture")
            if after != state:
                raise DocumentUpdateConflict("document changed during pattern reference capture")
            validate_operation_result("feature.linear-pattern", dict(result, references=refs))
            result["references"] = refs
        if values["pitch_mm"] != 8:
            context.entry.linear_pattern_edit_binding = None
            return result
        context.entry.linear_pattern_edit_binding = LinearPatternEditBinding(
            feature_id, pattern, seed, direction, context.session_id, context.lease_id,
            state["update_stamp"], state["configuration"], references=dict(refs) if capture else None)
    except Exception as exc:
        context.entry.linear_pattern_edit_binding = None
        result["ok"] = False
        result.pop("references", None)
        result.setdefault("error", dict(type="PatternBindingFailed", message=str(exc)))
        result.setdefault("cleanup_errors", []).append(dict(stage="bind-created-pattern", error=str(exc)))
    return result


def _saved_file(document, expected):
    import hashlib
    from pathlib import Path
    from ..hosts.windows import _com_value

    path = Path(_com_value(document, "GetPathName"))
    if (not path.is_absolute() or path.suffix.lower() != ".sldprt" or not path.is_file()
            or _com_value(document, "IsOpenedReadOnly") is not False):
        raise DocumentUpdateConflict("expected writable saved part")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != expected:
        raise DocumentUpdateConflict("saved part SHA-256 differs from request")
    return path, expected


def execute(context, values, with_document):
    from ..hosts.windows_linear_pattern_edits import edit_linear_pattern, inspect_linear_pattern
    registry, entry = context.documents, context.entry
    if registry is None or entry is None:
        raise RuntimeError("document registry unavailable")
    preparation = values.get("prepare_edit_sha256")
    prepared = {}
    if preparation is not None:
        if (context.operation != VERIFY or entry.linear_pattern_edit_binding is not None
                or entry.linear_pattern_preparation_used):
            raise DocumentUpdateConflict("pattern preparation unavailable in this document")
        saved = _saved_file(entry.document, preparation)
    feature_id = values.get("feature_id")
    if feature_id is not None:
        pattern = registry.resolve_feature(entry, feature_id)
    else:
        from ..linear_pattern_edit import decode_references
        from ..hosts.windows_entity_references import resolve_verified_reference
        from ..hosts.windows import _com_value
        raw = decode_references(values["references"])
        pattern = resolve_verified_reference(_com_value(entry.document, "Extension"), raw["pattern"])
    if context.operation in (INSPECT, VERIFY):
        if context.operation == VERIFY:
            result = _verify_axis(context, pattern, values["references"],
                                  prepared if preparation is not None else None)
            if preparation is not None and result["modification_may_have_happened"]:
                entry.linear_pattern_preparation_used = True
        else:
            result = inspect_linear_pattern(app=context.app, document=entry.document, pattern=pattern,
                                            references=values.get("references"))
        if result["modification_may_have_happened"]:
            entry.linear_pattern_edit_binding = None
            if entry.entities is not None:
                try:
                    entry.entities.retire_scope()
                except Exception as exc:
                    result["ok"] = False
                    result.setdefault("error", dict(type="PatternFinalizationFailed", message=str(exc)))
                    result["cleanup_errors"].append(dict(stage="retire-inspection-topology", error=str(exc)))
        if result["ok"] and feature_id is None:
            try:
                feature_id = registry.register_feature(entry, pattern)
            except Exception as exc:
                result["ok"] = False
                result.setdefault("error", dict(type="PatternRegistrationFailed", message=str(exc)))
    else:
        binding = entry.linear_pattern_edit_binding
        if (binding is None or binding.feature_id != feature_id or binding.pattern is not pattern
                or binding.session_id != context.session_id or binding.lease_id != context.lease_id
                or binding.update_stamp != context.expected_update_stamp
                or (binding.saved_file is not None and "expected_pitch_mm" not in values)
                or values.get("expected_pitch_mm", 8) != binding.source_pitch_mm
                or values["pitch_mm"] == binding.source_pitch_mm):
            raise DocumentUpdateConflict("expected generated pattern, matching prior pitch, creation session, lease and stamp")
        consumed = False

        def check_target(stamp, *, postcommit=False):
            if (registry.resolve(context.document_id, session_id=context.session_id) is not entry
                    or registry.resolve_feature(entry, feature_id) is not pattern
                    or (not consumed and entry.linear_pattern_edit_binding is not binding)):
                raise DocumentUpdateConflict("generated pattern authority changed")
            if binding.saved_file is not None and not postcommit:
                if _saved_file(entry.document, binding.saved_file[1]) != binding.saved_file:
                    raise DocumentUpdateConflict("prepared pattern file changed")
            state = registry.describe(entry, session_id=context.session_id)
            if (state["document_id"] != context.document_id or state["active"] is not True
                    or type(state["update_stamp"]) is not int or state["update_stamp"] != stamp
                    or (postcommit and (not consumed or stamp <= binding.update_stamp + 3))
                    or (not postcommit and stamp - binding.update_stamp not in (0, 2, 3))):
                raise DocumentUpdateConflict("generated pattern document or stamp changed")
            if registry.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id) is None:
                raise DocumentUpdateConflict("pattern edit lease expired")

        def consume():
            nonlocal consumed
            if consumed or entry.linear_pattern_edit_binding is not binding:
                raise DocumentUpdateConflict("pattern edit already consumed")
            entry.linear_pattern_edit_binding = None
            consumed = True

        check_target(binding.update_stamp)
        try:
            result = edit_linear_pattern(app=context.app, document=entry.document, binding=binding,
                                         pitch_mm=values["pitch_mm"], check_target=check_target, consume=consume)
        except Exception:
            # Uncaught adapter exceptions carry no reliable boundary. Never permit reuse.
            entry.linear_pattern_edit_binding = None
            if entry.entities is not None:
                entry.entities.retire_scope()
            raise
        if "expected_pitch_mm" in values:
            result["expected_pitch_mm"] = values["expected_pitch_mm"]
        if result["mutation"]["may_have_changed"]:
            entry.linear_pattern_edit_binding = None
            if entry.entities is not None:
                try:
                    entry.entities.retire_scope()
                except Exception as exc:
                    result["ok"] = False
                    result.setdefault("error", dict(type="PatternFinalizationFailed", message=str(exc)))
                    result["cleanup_errors"].append(dict(stage="retire-topology", error=str(exc)))
    if feature_id is not None:
        result["feature_id"] = feature_id
    try:
        result = with_document(result, registry, entry, session_id=context.session_id)
        if result["ok"] and "document" in result:
            state = result["document"]
            final = result["after"] if context.operation == EDIT else result["snapshot"]
            if (state["document_id"] != context.document_id or state["active"] is not True
                    or state["update_stamp"] != final["update_stamp"] or state["modified"] != final["modified"]):
                raise DocumentUpdateConflict("final document differs from native pattern snapshot")
            if preparation is not None:
                from ..result_schemas import validate_operation_result
                validate_operation_result(VERIFY, result)
                if (_saved_file(entry.document, preparation) != saved
                        or registry.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id) is None
                        or registry.resolve_feature(entry, feature_id) is not pattern):
                    raise DocumentUpdateConflict("preparation file, lease or feature changed")
                entry.linear_pattern_edit_binding = LinearPatternEditBinding(
                    feature_id, pattern, prepared["seed"], prepared["direction"], context.session_id,
                    context.lease_id, final["update_stamp"], final["configuration"], final["pitch_mm"],
                    dict(final["references"]), saved)
                result["prepared_edit_sha256"] = preparation
            if context.operation == EDIT:
                from ..result_schemas import validate_operation_result
                validate_operation_result(EDIT, result)
                check_target(final["update_stamp"], postcommit=True)
                if (entry.linear_pattern_edit_binding is not None or final["modified"] is not True
                        or result["pitch_mm"] != values["pitch_mm"]):
                    raise DocumentUpdateConflict("unexpected state after pattern edit")
                if binding.saved_file is None:
                    entry.linear_pattern_edit_binding = replace(
                        binding, update_stamp=final["update_stamp"], source_pitch_mm=values["pitch_mm"],
                        references=dict(final["references"]))
        return result
    except Exception as exc:
        result["ok"] = False
        result.setdefault("error", dict(type="PatternFinalizationFailed", message=str(exc)))
        result["cleanup_errors"].append(dict(stage="describe-document", error=str(exc)))
        return result

def _verify_axis(context, pattern, references, prepared=None):
    from ..hosts.windows_linear_pattern_observation import snapshot
    from ..hosts.windows import _error

    registry, entry = context.documents, context.entry
    result = dict(ok=False, action=VERIFY, modification_may_have_happened=False, cleanup_errors=[])

    def checkpoint(stamp):
        if registry.resolve(context.document_id, session_id=context.session_id) is not entry:
            raise DocumentUpdateConflict("axis verification document changed")
        state = registry.describe(entry, session_id=context.session_id)
        expected = context.expected_update_stamp + (2 if result["modification_may_have_happened"] else 0)
        if (state["active"] is not True or state["modified"] is not False
                or type(state["update_stamp"]) is not int or state["update_stamp"] != stamp
                or stamp != expected
                or registry.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id) is None):
            raise DocumentUpdateConflict("axis verification stamp, lease or document changed")

    try:
        checkpoint(context.expected_update_stamp)
        row, objects, _ = snapshot(context.app, entry.document, pattern, result["cleanup_errors"],
                                   references=references, axis_check=checkpoint, audit=result,
                                   preparing=prepared is not None)
        if prepared is not None:
            prepared.update(objects)
        checkpoint(row["update_stamp"])
        result.update(ok=True, snapshot=row)
    except Exception as exc:
        result["error"] = _error(exc)
    return result
