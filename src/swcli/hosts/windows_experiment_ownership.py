"""Read-only host and exact-pair guards for the in-memory trial.

Never toggle DocumentVisible, Visible, or user control in response to a drift.
Log only scalar observations, not titles, paths or native pointers.
"""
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


def confirm_hidden(flags, prior=None):
    require(flags["Visible"] is False, "experiment host Visible is true")
    require(flags["UserControlBackground"] is True, "experiment background control unavailable")
    if prior is not None:
        for name, value in prior.items():
            require(flags[name] is value, "experiment control changed: " + name)


def pair(ctx, source, copy, path, title, baseline, phase, prior):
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
    require(same(read(app, "ActiveDoc"), copy, "activeCopy"), f"{phase}: snapshot not active")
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
    return flags
