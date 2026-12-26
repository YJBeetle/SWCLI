"""Creation-scoped authority for a single saved full-circle pattern edit."""

from types import SimpleNamespace

from ..circle_count import OP, MUTATION, counts
from ..full_circle import OP as CREATE, _plan
from ..hosts.windows import _com_value as get, _error
from ..hosts.windows_entity_references import capture_verified_reference
from ..hosts.windows_feature_inspection import _state
from ..hosts.windows_full_circle import _check, _match


def create_bound_pattern(context, values, create_entity_feature, create_native):
    seed = context.documents.resolve_feature(context.entry, values["feature_id"])
    capture = {}

    def create(*, app, document, binding, total_instances, **unused):
        return create_native(app=app, document=document, binding=binding, seed=seed,
                             total_instances=total_instances, capture=capture)

    result = create_entity_feature(context, values, CREATE, ("feature_id", "total_instances"), create, kind="face")
    if not result["ok"]:
        return result
    # Failure to issue edit authority must not turn a successful creation into a retry.
    try:
        app, entry = context.app, context.entry
        document = entry.document
        state = _state(app, document)[0]
        key = result["feature"]["feature_id"]
        pattern = context.documents.resolve_feature(entry, key)
        extension = get(document, "Extension")
        refs = tuple(capture_verified_reference(app, extension, item) for item in (seed, pattern))
        _check(_state(app, document)[0] == state and capture["reference"] and capture["geometry"],
               "pattern changed during reference capture")
        entry.circle_count_bindings[key] = SimpleNamespace(
            **capture, seed=seed, pattern=pattern, refs=refs, count=values["total_instances"],
            session=context.session_id, lease=context.lease_id, state=state)
    except Exception as exc:
        result.setdefault("warnings", []).append(dict(code="circle-edit-unavailable", message=str(exc)))
    return result


def set_count(context, values, with_document):
    from ..hosts.windows_circle_counts import edit

    registry, entry, key = context.documents, context.entry, values["feature_id"]
    mutation = dict.fromkeys(MUTATION, False)
    result = dict(ok=False, action=OP, mutation=mutation, cleanup_errors=[], **values)
    try:
        old, new = counts(values)
        binding = entry.circle_count_bindings.get(key)
        _check(binding is not None and binding.count == old and binding.session == context.session_id
               and binding.lease == context.lease_id, "expected original count, creation session and lease")
        _plan(binding.geometry, new)

        def guard(stamp):
            _check(entry.document_id == context.document_id and
                   registry.resolve(context.document_id, session_id=context.session_id) is entry
                   and entry.circle_count_bindings.get(key) is binding, "pattern binding changed")
            _check(registry.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id)
                   is not None, "pattern lease expired")
            _match(context.app, registry.resolve_feature(entry, key), binding.pattern, "registered pattern")
            desc = registry.describe(entry, session_id=context.session_id)
            _check(desc["active"] and desc["update_stamp"] == stamp, "active pattern or stamp changed")

        guard(context.expected_update_stamp)
        edit(context.app, entry.document, binding, new, result, guard)
        result["ok"] = True
    except Exception as exc:
        result["error"] = _error(exc)
    finally:
        if mutation["may_have_changed"]:
            entry.circle_count_bindings.pop(key, None)
            try:
                entry.entities.retire_scope()
            except Exception as exc:
                result["cleanup_errors"].append(dict(stage="retire-entities", error=str(exc)))
                result["ok"] = False
                result.setdefault("error", _error(exc))
    try:
        return with_document(result, registry, entry, session_id=context.session_id)
    except Exception as exc:
        result["ok"] = False
        result.setdefault("error", _error(exc))
        return result
