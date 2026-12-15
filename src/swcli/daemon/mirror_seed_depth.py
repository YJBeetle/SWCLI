"""Exact document/seed/mirror binding for the independent M15 candidate."""

from copy import deepcopy

from .operations import DocumentUpdateConflict
from .feature_depth_results import feature_depth_result
from ..hosts.windows_mirror_seed_depth import set_mirror_seed_depth


def execute(context, values):
    registry, entry = context.documents, context.entry
    if registry is None or entry is None:
        raise RuntimeError("document registry unavailable")
    seed = registry.resolve_feature(entry, values["feature_id"])
    mirror = registry.resolve_feature(entry, values["mirror_id"])

    def check_target(stamp, *, initial):
        if registry.resolve(context.document_id, session_id=context.session_id) is not entry:
            raise DocumentUpdateConflict("M15 document binding changed")
        if registry.resolve_feature(entry, values["feature_id"]) is not seed or registry.resolve_feature(
                entry, values["mirror_id"]) is not mirror:
            raise DocumentUpdateConflict("M15 feature binding changed")
        state = registry.describe(entry, session_id=context.session_id)
        if not state["active"] or state["update_stamp"] != stamp or (
                initial and stamp != context.expected_update_stamp):
            raise DocumentUpdateConflict("M15 update stamp changed")
        registry.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id)

    native = set_mirror_seed_depth(app=context.app, document=entry.document, seed=seed, mirror=mirror,
                                   depth_mm=values["depth_mm"], check_target=check_target)
    # Both topology writes and uncertain rollback observations invalidate handles.
    if entry.entities is not None and (native["mutation"]["staging_attempted"]
                                       or native["observation_may_have_changed"]):
        try:
            entry.entities.retire_scope()
        except Exception as exc:
            native["ok"] = False
            if "error" in native:
                native.setdefault("warnings", []).append(dict(code="mirror-retire-failed", message=str(exc)))
            else:
                native["error"] = dict(type="MirrorFinalizationFailed", message=str(exc))
    result = feature_depth_result(native, values["feature_id"])
    result["mirror_id"] = values["mirror_id"]
    for key in ("mirror_checks", "observation_may_have_changed"):
        if key in native:
            result[key] = deepcopy(native[key])
    return result
