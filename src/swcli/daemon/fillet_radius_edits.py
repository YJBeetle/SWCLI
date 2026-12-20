"""F17 daemon wiring: generation-only authority and context/lease rechecks."""
from dataclasses import replace

from ..fillet_radius_contract import MUTATION_KEYS, OPERATION, SOURCE_RADIUS_MM, validate_result
from ..hosts.windows_feature_inspection import _FeatureError, _same, _state
from ..hosts.windows_fillet_radius_edit import (
    FilletEditBinding, capture_source, edit_fillet_radius, supported_host,
)
from ..hosts.windows_sketch_inspection import _list_features


def create_bound_fillet(context, values, create_entity_feature, create_native):
    source = None
    created = None
    reason = None

    def create(**kwargs):
        nonlocal source, created, reason
        if (values["radius_mm"] == 2 and context.documents is not None and context.entry is not None
                and context.document_id == context.entry.document_id and context.lease_id
                and context.expected_update_stamp is not None):
            try:
                if not supported_host(context.app):
                    return create_native(**kwargs)
                before, edit, foreground = _state(context.app, context.entry.document)
                references = capture_source(context.app, context.entry.document, kwargs["binding"])
                after, final_edit, final_foreground = _state(context.app, context.entry.document)
                if not (before == after and _same(context.app, edit, final_edit)
                        and _same(context.app, foreground, final_foreground)):
                    raise _FeatureError("DocumentUpdateConflict", "fillet source observation changed state")
                source = references
            except Exception as exc:
                # Creation retains its existing contract; no edit authority is
                # issued on failed/unsupported source capture.
                reason = str(exc)
        result, created = create_native(**kwargs)
        return result, created

    result = create_entity_feature(context, values, "feature.fillet", ("radius_mm",), create)
    if source is not None and result["ok"] and created is not None:
        try:
            feature_id = result["feature"]["feature_id"]
            state, _, _ = _state(context.app, context.entry.document)
            binding = FilletEditBinding(created, context.entry.document, state["configuration"],
                                        context.session_id, context.lease_id, source[0], source[1],
                                        tuple(_list_features(context.app, context.entry.document)))
            context.entry.fillet_radius_bindings[feature_id] = binding
        except Exception as exc:
            reason = str(exc)
    if reason is not None:
        result.setdefault("warnings", []).append(dict(code="fillet-edit-authority-unavailable", message=reason))
    return result


def set_fillet_radius(context, values, with_document):
    result = dict(ok=False, action=OPERATION, feature_id=values["feature_id"], radius_mm=values["radius_mm"],
                  mutation={key: False for key in MUTATION_KEYS}, cleanup_errors=[], ticket_consumed=False,
                  rollback_restored=True, native_acceptance=False)
    if "expected_radius_mm" in values:
        result["expected_radius_mm"] = values["expected_radius_mm"]
    registry, entry = context.documents, context.entry
    binding = None
    try:
        if registry is None or entry is None:
            raise _FeatureError("FilletEditSourceMismatch", "document registry is unavailable")
        feature = registry.resolve_feature(entry, values["feature_id"])
        binding = entry.fillet_radius_bindings.get(values["feature_id"])
        if (binding is None or binding.consumed or binding.session_id != context.session_id
                or binding.lease_id != context.lease_id):
            raise _FeatureError("FilletEditSourceMismatch", "original creation session/lease and unused authority required")

        if (values.get("expected_radius_mm", SOURCE_RADIUS_MM) != binding.source_radius_mm
                or values["radius_mm"] == binding.source_radius_mm):
            raise _FeatureError("FilletEditSourceMismatch", "expected radius differs or target is unchanged")

        def check_target(stamp):
            if (context.document_id != entry.document_id
                    or registry.resolve(context.document_id, session_id=context.session_id) is not entry
                    or entry.fillet_radius_bindings.get(values["feature_id"]) is not binding
                    or binding.consumed is not result["ticket_consumed"]
                    or binding.session_id != context.session_id or binding.lease_id != context.lease_id
                    or not _same(context.app, registry.resolve_feature(entry, values["feature_id"]), feature)):
                raise _FeatureError("FilletEditSourceMismatch", "generated fillet binding changed")
            state = registry.describe(entry, session_id=context.session_id)
            if (state["active"] is not True or type(state["update_stamp"]) is not int
                    or state["update_stamp"] != stamp):
                raise _FeatureError("DocumentUpdateConflict", "fillet document/stamp changed")
            if registry.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id) is None:
                raise _FeatureError("DocumentLeaseConflict", "fillet creation lease expired")

        def consume():
            binding.consumed = True

        edit_fillet_radius(context.app, entry.document, feature, binding=binding, radius_mm=values["radius_mm"],
                           expected_update_stamp=context.expected_update_stamp, check_target=check_target,
                           consume=consume, result=result)
        if result["cleanup_errors"] or result["rollback_restored"] is not True:
            raise _FeatureError("FilletEditRestorationFailed", "selection access restoration incomplete")
        result["ok"] = True
    except Exception as exc:
        result["error"] = dict(type=getattr(exc, "code", type(exc).__name__), message=str(exc))
    if registry is not None and entry is not None:
        try:
            result = with_document(result, registry, entry, session_id=context.session_id)
        except Exception as exc:
            result["ok"] = False
            result.setdefault("error", dict(type="DocumentRegistrationFailed", message=str(exc)))
            result["cleanup_errors"].append(dict(stage="describe-document", error=str(exc)))
            # A finalization observation failure is uncertainty, not proof of
            # a zero-impact request, even if setter was never reached.
            result["mutation"]["may_have_changed"] = True
    if result["mutation"]["may_have_changed"]:
        if binding is not None:
            binding.consumed = True
            result["ticket_consumed"] = True
        if entry is not None and entry.entities is not None:
            try:
                entry.entities.retire_scope()
            except Exception as exc:
                result["ok"] = False
                result.setdefault("error", dict(type="FeatureFinalizationFailed", message=str(exc)))
                result["cleanup_errors"].append(dict(stage="retire-entity-scope", error=str(exc)))
        # The spent binding stays spent. Only a verified result can issue its successor.
        if result["ok"] and binding.consumed and all(result["mutation"].values()):
            try:
                validate_result(result)
                check_target(result["document"]["update_stamp"])
                entry.fillet_radius_bindings[values["feature_id"]] = replace(
                    binding, consumed=False, source_radius_mm=values["radius_mm"])
            except Exception as exc:
                result["ok"] = False
                result["error"] = dict(type="FeatureFinalizationFailed", message=str(exc))
    return result
