"""F17 daemon wiring: creation and explicit reopen authority and context/lease rechecks."""
import base64
from dataclasses import replace

from .saved_part import saved_file
from ..fillet_radius_contract import ROLES, decode_references
from ..hosts.windows import _com_value
from ..hosts.windows_entity_references import capture_verified_reference, resolve_verified_reference

from ..fillet_radius_contract import MUTATION_KEYS, OPERATION, SOURCE_RADIUS_MM, distinct_radii, validate_result
from ..hosts.windows_feature_inspection import _FeatureError, _same, _state
from ..hosts.windows_fillet_radius_edit import (
    FilletEditBinding, capture_source, edit_fillet_radius, supported_host,
)
from ..hosts.windows_sketch_inspection import _list_features


def _create_pair(context, values, create_entity_feature):
    from ..hosts.windows_paired_fillet import create_paired_fillet

    entry, registry = context.entry, context.documents

    def create(*, app, document, binding, second_entity_id, radius_mm):
        stamp = context.expected_update_stamp
        state = _state(app, document)[0]
        scope = dict(kind="edge", configuration=state["configuration"], update_stamp=stamp)
        second = entry.entities.resolve(second_entity_id, **scope).binding

        def check_target():
            if (values.get("include_references") is not True or context.document_id != entry.document_id
                    or registry.resolve(context.document_id, session_id=context.session_id) is not entry
                    or registry.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id) is None
                    or _state(app, document)[0] != state or state["update_stamp"] != stamp
                    or entry.entities.resolve(values["entity_id"], **scope).binding is not binding
                    or entry.entities.resolve(second_entity_id, **scope).binding is not second):
                raise _FeatureError("FilletEditSourceMismatch", "paired fillet target changed")

        return create_paired_fillet(app=app, document=document, binding=binding, second_binding=second,
                                    radius_mm=radius_mm, expected_update_stamp=stamp, check_target=check_target)

    result = create_entity_feature(context, values, "feature.fillet", ("radius_mm", "second_entity_id"), create)
    if not result["ok"]:
        result.pop("references", None)
    return result


def create_bound_fillet(context, values, create_entity_feature, create_native):
    if "second_entity_id" in values:
        return _create_pair(context, values, create_entity_feature)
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
                    if not values.get("include_references"):
                        return create_native(**kwargs)
                    raise _FeatureError("UnsupportedFilletEditHost", "unsupported reference capture host")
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
        if values.get("include_references") and source is None:
            return dict(ok=False, action="feature.fillet", cleanup_errors=[],
                        mutation=dict(attempted=False, creation_returned=False, may_have_changed=False),
                        error=dict(type="FilletReferenceCaptureFailed",
                                   message=reason or "explicit document, lease and stamp required")), None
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
            if values.get("include_references"):
                extension = _com_value(context.entry.document, "Extension")
                reference = capture_verified_reference(context.app, extension, created)
                if _state(context.app, context.entry.document)[0] != state:
                    raise _FeatureError("DocumentUpdateConflict", "fillet changed during reference capture")
                result["references"] = {role: base64.b64encode(raw).decode("ascii")
                                        for role, raw in zip(ROLES, (reference, source[0], *source[1]))}
            context.entry.fillet_radius_bindings[feature_id] = binding
        except Exception as exc:
            reason = str(exc)
    if values.get("include_references") and result["ok"] and "references" not in result:
        result["ok"] = False
        result["error"] = dict(type="FilletReferenceCaptureFailed", message=reason or "references unavailable")
    if reason is not None:
        result.setdefault("warnings", []).append(dict(code="fillet-edit-authority-unavailable", message=reason))
    return result


def _reopen(context, values, feature):
    entry, app = context.entry, context.app
    if entry.fillet_radius_bindings or not supported_host(app):
        raise _FeatureError("FilletEditSourceMismatch", "requires a fresh supported document")
    raw = decode_references(values["references"])
    saved = saved_file(entry.document, values["reopen_sha256"])
    state, _, active = _state(app, entry.document)
    if (state["modified"] or state["editing"] or state["update_stamp"] != context.expected_update_stamp
            or not _same(app, active, entry.document)):
        raise _FeatureError("DocumentUpdateConflict", "clean active reopened document required")
    original = resolve_verified_reference(_com_value(entry.document, "Extension"), raw["fillet"])
    if not (_same(app, feature, original) and _same(app, original, feature)):
        raise _FeatureError("FilletEditSourceMismatch", "original fillet differs")
    binding = FilletEditBinding(feature, entry.document, state["configuration"], context.session_id,
                                context.lease_id, raw["edge"], (raw["support_x"], raw["support_y"]),
                                tuple(_list_features(app, entry.document)), source_radius_mm=values["expected_radius_mm"],
                                reopened=True, second_edge_reference=raw.get("second_edge"),
                                second_support_references=(raw["second_support_x"], raw["second_support_y"])
                                if "second_edge" in raw else ())
    return binding, saved


def set_fillet_radius(context, values, with_document):
    result = dict(ok=False, action=OPERATION, feature_id=values["feature_id"], radius_mm=values["radius_mm"],
                  mutation={key: False for key in MUTATION_KEYS}, cleanup_errors=[], ticket_consumed=False,
                  rollback_restored=True, native_acceptance=False)
    if "expected_radius_mm" in values:
        result["expected_radius_mm"] = values["expected_radius_mm"]
    registry, entry = context.documents, context.entry
    binding = None
    saved = None
    try:
        if registry is None or entry is None:
            raise _FeatureError("FilletEditSourceMismatch", "document registry is unavailable")
        feature = registry.resolve_feature(entry, values["feature_id"])
        if "references" in values:
            binding, saved = _reopen(context, values, feature)
            entry.fillet_radius_bindings[values["feature_id"]] = binding
        else:
            binding = entry.fillet_radius_bindings.get(values["feature_id"])
        if (binding is None or binding.consumed or binding.session_id != context.session_id
                or binding.lease_id != context.lease_id):
            raise _FeatureError("FilletEditSourceMismatch", "original creation session/lease and unused authority required")

        if (values.get("expected_radius_mm", SOURCE_RADIUS_MM) != binding.source_radius_mm
                or not distinct_radii(binding.source_radius_mm, values["radius_mm"])):
            raise _FeatureError("FilletEditSourceMismatch", "expected radius differs or change does not exceed 0.00002 mm")

        def check_target(stamp):
            if saved is not None and not result["mutation"]["commit_attempted"]:
                if saved_file(entry.document, saved[1]) != saved:
                    raise _FeatureError("DocumentUpdateConflict", "reopened file changed")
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
                if not binding.reopened:
                    entry.fillet_radius_bindings[values["feature_id"]] = replace(
                        binding, consumed=False, source_radius_mm=values["radius_mm"])
            except Exception as exc:
                result["ok"] = False
                result["error"] = dict(type="FeatureFinalizationFailed", message=str(exc))
    elif saved is not None and entry.fillet_radius_bindings.get(values["feature_id"]) is binding:
        del entry.fillet_radius_bindings[values["feature_id"]]
    return result
