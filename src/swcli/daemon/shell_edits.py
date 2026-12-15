"""Document-owned, non-rearmable authority for a generated Shell's first edit."""

from dataclasses import dataclass, field
from typing import Any

from .. import shell_edit as contract
from ..hosts.windows_feature_inspection import _state
from ..hosts.windows_entity_observation import _identical
from .shell_results import require_supported_shell_host


class ShellEditUnavailable(RuntimeError):
    pass


@dataclass
class ShellEditBinding:
    feature_id: str
    feature: Any = field(repr=False)
    opening_reference: bytes = field(repr=False)
    session_id: str
    lease_id: str = field(repr=False)
    configuration: str
    update_stamp: int
    consumed: bool = False


def remember_creation(context, result, feature, opening_reference):
    """Only the successful public creation path can issue authority; never rearm."""
    entry = context.entry
    if not result.get("ok") or entry is None or entry.shell_edit_binding is not None:
        return
    state = _state(context.app, entry.document)[0]
    entry.shell_edit_binding = ShellEditBinding(
        result["feature"]["feature_id"], feature, opening_reference, context.session_id,
        context.lease_id, state["configuration"], state["update_stamp"])


def require_binding(context, values):
    if context.documents is None or context.entry is None:
        raise ShellEditUnavailable("exact document registry is required")
    require_supported_shell_host(context.app)
    binding = context.entry.shell_edit_binding
    if not isinstance(binding, ShellEditBinding) or binding.consumed:
        raise ShellEditUnavailable("no unused Shell creation binding; foreign/reopened/repeated edits are refused")
    state = _state(context.app, context.entry.document)[0]
    if (binding.feature_id != values["feature_id"] or binding.session_id != context.session_id
            or binding.lease_id != context.lease_id or binding.update_stamp != context.expected_update_stamp
            or binding.update_stamp != state["update_stamp"] or binding.configuration != state["configuration"]):
        raise ShellEditUnavailable("Shell creation session, lease, configuration or stamp no longer matches")
    feature = context.documents.resolve_feature(context.entry, values["feature_id"])
    if not _identical(context.app, feature, binding.feature):
        raise ShellEditUnavailable("Shell native identity differs from its creation binding")
    return binding


def preflight(context, values):
    if context.documents is None or context.entry is None:
        raise ShellEditUnavailable("exact document registry is required")
    if context.operation == contract.EDIT:
        require_binding(context, values)
    else:
        require_supported_shell_host(context.app)
        contract.decode_readback(values["readback_reference"])


def run(context, values):
    from ..hosts.windows_shell_edits import inspect_shell, set_shell_thickness

    preflight(context, values)
    entry = context.entry
    binding = require_binding(context, values) if context.operation == contract.EDIT else None

    def check_context(stamp):
        context.documents.require_lease(entry, session_id=context.session_id, lease_id=context.lease_id)
        state = _state(context.app, entry.document)[0]
        if (entry.shell_edit_binding is not binding or state["configuration"] != binding.configuration
                or state["update_stamp"] != stamp
                or not _identical(context.app, context.documents.resolve_feature(entry, binding.feature_id), binding.feature)):
            raise ShellEditUnavailable("Shell binding changed while its scope was owned")

    def consume():
        if binding.consumed:
            raise ShellEditUnavailable("Shell edit authority was already consumed")
        binding.consumed = True

    try:
        if binding is not None:
            result = set_shell_thickness(
                app=context.app, document=entry.document, feature=binding.feature,
                opening_reference=binding.opening_reference, thickness_mm=values["thickness_mm"],
                check_context=check_context, consume=consume)
            result.update(feature_id=values["feature_id"], thickness_mm=values["thickness_mm"])
        else:
            result = inspect_shell(app=context.app, document=entry.document, **values)
    except Exception as exc:
        # An escaped adapter error has unknown scope/mutation history. Do not mint
        # a clean prewrite rejection or leave this authority reusable.
        if binding is not None:
            binding.consumed = True
        if entry.entities is not None:
            entry.entities.retire_scope()
        raise ShellEditUnavailable("unexpected Shell adapter failure; authority invalidated: " + str(exc)) from exc
    if result["mutation"]["may_have_changed"] or result["cleanup_errors"]:
        if binding is not None:
            binding.consumed = True
        try:
            if entry.entities is not None:
                entry.entities.retire_scope()
        except Exception as exc:
            finalization_failed(result, exc, "retire-entities")
    return result


def finalization_failed(result, exc, stage):
    result["ok"] = False
    result.setdefault("error", {"type": type(exc).__name__, "message": str(exc)})
    result["cleanup_errors"].append({"stage": stage, "error": str(exc)})
    return result
