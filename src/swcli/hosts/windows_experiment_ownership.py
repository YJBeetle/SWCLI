"""Host and exact-pair guards for the in-memory trial.

Never toggle DocumentVisible, Visible, or user control in response to a drift.
Log only scalar observations, not titles, paths or native pointers.
"""
from contextlib import contextmanager
from pathlib import Path

from ..experiments import ACTIVATION_UNWRITTEN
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


def activate_snapshot(app, path, copy, source, receipt):
    """Use the ISldWorks dual interface and the in/out I4 from its installed TLB."""
    import pythoncom

    iid = pythoncom.MakeIID("{83A33D22-27C5-11CE-BFD4-00400513BB57}")
    dispatch = _observe("activate", "QueryInterface", lambda: app._oleobj_.QueryInterface(
        iid, pythoncom.IID_IDispatch))
    # ActivateDoc3(BSTR, BOOL, I4, I4*) -> IDispatch. The fourth argument
    # has PARAMFLAG_FIN | PARAMFLAG_FOUT. Pass a scalar sentinel, not a
    # VARIANT wrapper, and only accept the typed tuple's explicit output.
    sentinel = ACTIVATION_UNWRITTEN
    signature = ((pythoncom.VT_BSTR, 1), (pythoncom.VT_BOOL, 1), (pythoncom.VT_I4, 1),
                 (pythoncom.VT_BYREF | pythoncom.VT_I4, 3))
    receipt["attempted"] = True
    result = _observe("activate", "ActivateDoc3", lambda: dispatch.InvokeTypes(
        306, 0, pythoncom.DISPATCH_METHOD, (pythoncom.VT_DISPATCH, 0), signature,
        path.name, False, 1, sentinel))  # swDontRebuildActiveDoc
    size = _observe("activate", "arity", lambda: len(result) if type(result) is tuple else None)
    require(size == 2, "ActivateDoc3 expected a typed document and status tuple")
    selected, code = result
    _observe("activate", "status", lambda: code)
    if type(code) is int:
        receipt.update(status=code, status_returned=code != sentinel)
    _observe("activate", "document", lambda: selected)
    _observe("activate", "returned", lambda: selected is not None)
    typed = _observe("activate", "dispatch", lambda: type(selected) is type(dispatch))
    require(typed and selected is not None, "ActivateDoc3 returned no valid dispatch")
    for label, expected, handle in (("copy", 1, copy), ("source", 0, source)):
        forward = _observe("activate", label + ".forward", lambda: app.IsSame(selected, handle))
        reverse = _observe("activate", label + ".reverse", lambda: app.IsSame(handle, selected))
        require(type(forward) is type(reverse) is int and forward == reverse == expected,
                f"ActivateDoc3 returned the wrong document ({label})")
    require(type(code) is int, "ActivateDoc3 status is not an integer")
    # The sentinel is pending, never success. The caller must independently
    # verify the 33.5.0 postconditions AFTER restoring the part visibility policy.
    require(code in (0, sentinel), f"ActivateDoc3 did not verify the snapshot (status {code})")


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
