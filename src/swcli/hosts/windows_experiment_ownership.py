"""Host and exact-pair guards for the in-memory trial.

Never toggle DocumentVisible, Visible, or user control in response to a drift.
Log only scalar observations, not titles, paths or native pointers.
"""
from contextlib import contextmanager
from pathlib import Path

from .native_trace import native_call
from .windows import _com_value as read
from .windows_open_modes import owned_open_host
from .windows_parametric_edits import require


def _observe(phase, field, getter):
    return native_call("experiment-ownership", phase + "." + field, getter)


def visibility(app, source, phase, copy=None):
    require(owned_open_host(), "experiment requires a daemon-owned instance")
    # DocumentVisible is a setter. Use the type-specific getter (swDocPART).
    flags = {
        "Visible": _observe(phase, "Visible", lambda: read(app, "Visible")),
        "UserControl": _observe(phase, "UserControl", lambda: read(app, "UserControl")),
        "UserControlBackground": _observe(phase, "UserControlBackground",
                                          lambda: read(app, "UserControlBackground")),
        "GetDocumentVisible": _observe(phase, "GetDocumentVisible", lambda: app.GetDocumentVisible(1)),
        "sourceVisible": _observe(phase, "sourceVisible", lambda: read(source, "Visible")),
    }
    if copy is not None:
        flags["copyVisible"] = _observe(phase, "copyVisible", lambda: read(copy, "Visible"))
    for name, value in flags.items():
        require(type(value) is bool, f"{phase}: unreadable {name}")
    return flags


def require_owner(ctx):
    owner = ctx.documents.experiment_owner
    require(owned_open_host() and owner and owner[0] is ctx.app and type(owner[1]) is int
            and owner[1] > 0 and not ctx.documents.experiment_restore_failed,
            "hidden experiment worker required")
    pid = read(ctx.app, "GetProcessID")
    require(type(pid) is int and pid == owner[1], "experiment process changed")


def confirm_hidden(flags, prior=None):
    require(flags["Visible"] is False, "experiment host Visible is true")
    require(flags["sourceVisible"] is False and flags.get("copyVisible", False) is False,
            "experiment document became visible")
    require(flags["UserControlBackground"] is True, "experiment background control unavailable")
    if prior is not None:
        for name, value in prior.items():
            require(flags[name] is value, "experiment control changed: " + name)


def pair(ctx, source, copy, path, title, baseline, phase, prior, *, allow_source=False):
    app = ctx.app
    flags = visibility(app, source, phase, copy)
    count = _observe(phase, "count", lambda: read(app, "GetDocumentCount"))
    require(type(count) is int and count == 2, f"{phase}: expected exactly two documents")

    def same(left, right, label):
        require(left is not None and right is not None, f"{phase}: missing {label}")
        forward = _observe(phase, label + ".forward", lambda: app.IsSame(left, right))
        reverse = _observe(phase, label + ".reverse", lambda: app.IsSame(right, left))
        require(type(forward) is type(reverse) is int and forward == reverse and forward in (0, 1),
                f"{phase}: unreadable or asymmetric {label} identity")
        return forward == 1

    require(not same(source, copy, "sourceCopy"), f"{phase}: source aliases snapshot")
    require(same(source, ctx.entry.document, "sourceBinding"), f"{phase}: rebound source")
    active = read(app, "ActiveDoc")
    _observe(phase, "activePresent", lambda: active is not None)
    is_copy = active is not None and same(active, copy, "activeCopy")
    is_source = active is not None and same(active, source, "activeSource")
    handles = read(app, "GetDocuments")
    require(isinstance(handles, (list, tuple)) and len(handles) == 2, f"{phase}: incomplete document list")
    rows = [(same(handle, source, f"item{i}Source"), same(handle, copy, f"item{i}Copy"))
            for i, handle in enumerate(handles)]
    require(set(rows) == {(True, False), (False, True)}, f"{phase}: document pair changed")
    require(read(source, "GetPathName") == baseline["path"] and read(source, "GetTitle") == baseline["title"],
            f"{phase}: original document path or title changed")
    require(Path(read(copy, "GetPathName")) == path, f"{phase}: snapshot path mismatch")
    require(read(copy, "GetTitle") == title and title.casefold() in (path.name.casefold(), path.stem.casefold())
            and baseline["title"].casefold() != title.casefold(), f"{phase}: ambiguous snapshot title")
    confirm_hidden(flags, prior)
    require(is_copy != is_source and (is_copy or allow_source), f"{phase}: snapshot not active")
    return flags, is_copy


def activate_snapshot(app, path, copy, source):
    """One exact filename including extension. Never invoke the user rebuild preference."""
    import pythoncom
    from win32com.client import VARIANT

    status = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, -2147483648)
    try:
        # swRebuildOnActivation_e.swDontRebuildActiveDoc = 1
        selected = _observe("activate", "ActivateDoc3", lambda: app.ActivateDoc3(path.name, False, 1, status))
    finally:
        code = _observe("activate", "status", lambda: status.value)
    _observe("activate", "returned", lambda: selected is not None)
    if selected is not None:
        for label, expected, handle in (("copy", 1, copy), ("source", 0, source)):
            forward = _observe("activate", label + ".forward", lambda: app.IsSame(selected, handle))
            reverse = _observe("activate", label + ".reverse", lambda: app.IsSame(handle, selected))
            require(type(forward) is type(reverse) is int and forward == reverse == expected,
                    f"ActivateDoc3 returned the wrong document ({label})")
    require(type(code) is int and code == 0 and selected is not None,
            f"ActivateDoc3 did not verify the snapshot (status {code})")


@contextmanager
def hidden_part_open(ctx, source, control, errors):
    """Set only the policy for newly opened parts. Never force an existing window hidden."""
    app = ctx.app
    require_owner(ctx)
    confirm_hidden(visibility(app, source, "beforeMask"), control)
    original = control["GetDocumentVisible"]
    if original is False:
        yield control
        return
    masked = dict(control, GetDocumentVisible=False)
    try:
        # The method is void. A failure can follow the server-side change.
        status = _observe("beforeOpen", "DocumentVisible", lambda: app.DocumentVisible(False, 1))
        require(status is None, "unexpected DocumentVisible return")
        confirm_hidden(visibility(app, source, "masked"), masked)
        yield masked
    finally:
        failures = []
        try:
            require_owner(ctx)
            status = _observe("restore", "DocumentVisible", lambda: app.DocumentVisible(original, 1))
            require(status is None, "unexpected DocumentVisible restore return")
        except Exception as exc:
            failures.append(f"DocumentVisible restore: {exc}")
        try:
            restored = _observe("restore", "GetDocumentVisible", lambda: app.GetDocumentVisible(1))
            require(restored is original, "part visibility restoration unverified")
        except Exception as exc:
            failures.append(f"DocumentVisible readback: {exc}")
        if failures:
            errors.extend(failures)
            ctx.documents.experiment_restore_failed = True
