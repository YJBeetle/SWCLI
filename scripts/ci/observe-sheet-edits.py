"""Private E22 probe. Only called by the isolated, retained-handle supervisor.

No CLI, host launch, attachment or product gate overrides. The writer receives
the pinned blank drawing. A separate reader receives a sealed writer output.
"""
import hashlib
import json
import os
from pathlib import Path
import traceback

from swcli.hosts.windows import _com_value as get, _dispatch
from swcli.hosts.windows_documents import open_windows_document_with_handle
from swcli.hosts.windows_drawing_sheets import _check_navigation, _names
from swcli.hosts.windows_feature_inspection import _same
from swcli.hosts.windows_save_as import save_as3

BLANK = "fdccf0b4daeca9ec8186e6984c7803ca073a4d4899fb96902c76d7a2207c0b8f"
BEFORE = ("Sheet1", "E22-Blank-2")
RENAMED = ("Sheet1", "E22-Checked")
FINAL = RENAMED[::-1]
SHEET = "{83A33D80-27C5-11CE-BFD4-00400513BB57}"
DRAWING = "{83A33D33-27C5-11CE-BFD4-00400513BB57}"


def require(value, message):
    if not value:
        raise RuntimeError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def record(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, allow_nan=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())


def typed_call(target, iid, member, result, argument, value):
    import pythoncom
    interface = target._oleobj_.QueryInterface(pythoncom.MakeIID(iid), pythoncom.IID_IDispatch)
    return interface.InvokeTypes(member, 0, pythoncom.DISPATCH_METHOD, (result, 0),
                                 ((argument, 1),), value)


def rename(sheet):
    import pythoncom
    return typed_call(sheet, SHEET, 4, pythoncom.VT_VOID, pythoncom.VT_BSTR, RENAMED[1])


def reorder(document):
    import pythoncom
    from win32com.client import VARIANT
    # Installed TLB specifies VARIANT only. Test this one array encoding.
    order = VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_BSTR, list(FINAL))
    return typed_call(document, DRAWING, 236, pythoncom.VT_BOOL, pythoncom.VT_VARIANT, order)


def observe(app, doc, path, readonly, handles):
    require(get(app, "GetDocumentCount") == 1 and get(app, "Visible") is False
            and _same(app, doc, get(app, "ActiveDoc")) and get(doc, "GetType") == 3
            and Path(get(doc, "GetPathName")).samefile(path), "wrong active drawing")
    require(get(doc, "IsOpenedReadOnly") is readonly and get(doc, "IsOpenedViewOnly") is False
            and get(doc, "IsDetailingMode") is False, "drawing mode")
    _check_navigation(app, doc)
    stamp = get(doc, "GetUpdateStamp")
    dirty = get(doc, "GetSaveFlag")
    require(type(dirty) is bool and type(stamp) is int and stamp >= 0, "state unavailable")
    names = _names(doc)
    groups = get(doc, "GetViews")
    require(len(names) == 2 and isinstance(groups, (list, tuple)) and len(groups) == 2, "page count")
    # GetViews groups are unordered. Each must contain only a sheet pseudo-view.
    for group in groups:
        require(isinstance(group, (list, tuple)) and len(group) == 1, "unexpected model view")
        view = _dispatch(group[0])
        require(get(view, "Type") == 1 and not get(view, "GetReferencedModelName"), "view type")
        for key in ("GetAnnotationCount", "GetTableAnnotationCount", "GetSketchPictureCount"):
            count = get(view, key)
            require(type(count) is int and count == 0, key)
    current = get(doc, "GetCurrentSheet")
    active = get(current, "GetName")
    require(active in names, "unknown active sheet")
    ids = []
    for name in names:
        sheet = doc.Sheet(name)
        sid = get(sheet, "GetID")
        require(type(sid) is int and sid >= 0 and sid not in ids and get(sheet, "GetName") == name,
                "invalid sheet inventory")
        require(get(sheet, "TitleBlock") is None and get(sheet, "GetTemplateName") in ("", "*.drt"),
                "unexpected title block or template")
        sketch = get(sheet, "GetTemplateSketch")
        if sketch is not None:
            require(not get(sketch, "GetSketchSegments") and get(sketch, "GetSketchBlockInstanceCount") == 0,
                    "template geometry")
        if name == active:
            require(get(current, "GetID") == sid and _same(app, current, sheet)
                    and _same(app, sheet, current), "active identity")
        if handles:
            require(sid in handles and _same(app, sheet, handles[sid])
                    and _same(app, handles[sid], sheet), "sheet replaced")
        ids.append(sid)
    if not handles:
        handles.update((sid, doc.Sheet(name)) for sid, name in zip(ids, names))
    require(_names(doc) == names and get(doc, "GetUpdateStamp") == stamp
            and get(doc, "GetSaveFlag") is dirty, "state changed during observation")
    _check_navigation(app, doc)
    return dict(names=list(names), ids=ids, active=active, stamp=stamp, modified=dirty, read_only=readonly)


def run(app, root, *, writer=None):
    """Supervisor binds writer=None for generation, or a verified prior writer report for reading."""
    root = Path(root)
    require(root.is_dir() and not root.is_symlink() and not any(root.iterdir()), "need new empty root")
    source = Path(__file__).resolve().with_name("source.SLDDRW")
    local = root / "copy.SLDDRW"
    readonly = writer is not None
    report = dict(success=False, native_acceptance=False, phase="reader" if readonly else "writer")
    handles = {}

    def check(stage, path, names, ids, clean):
        state = observe(app, doc, path, readonly, handles)
        record(root / (stage + ".json"), state)
        require(state["names"] == list(names) and state["active"] == names[0 if names == FINAL else 1],
                stage + " name/order/active mismatch")
        require(ids is None or state["ids"] == ids, stage + " ID mismatch")
        require(not clean or not state["modified"], stage + " unexpectedly dirty")
        require(state == observe(app, doc, path, readonly, handles), stage + " unstable")
        return state

    try:
        pid = get(app, "GetProcessID")
        require(type(pid) is int and pid > 0 and get(app, "GetDocumentCount") == 0
                and get(app, "Visible") is False and get(app, "RevisionNumber") == "33.5.0", "host")
        report.update(pid=pid)
        expected = BLANK
        if readonly:
            require(writer["success"] is True and writer["phase"] == "writer" and writer["pid"] != pid
                    and writer["input_sha256"] == BLANK and writer["sha256"] != BLANK
                    and writer["final"]["names"] == list(FINAL) and writer["final"]["ids"] == [10, 5]
                    and writer["final"]["active"] == FINAL[0] and writer["final"]["modified"] is False,
                    "untrusted writer result")
            expected = writer["sha256"]
        require(source.is_file() and not source.is_symlink() and digest(source) == expected, "input hash")
        report.update(input_sha256=expected)
        with local.open("xb") as out:
            out.write(source.read_bytes())
        require(digest(local) == expected, "copy hash")
        record(root / "open.intent.json", dict(sha256=expected, read_only=readonly))
        opened, doc = open_windows_document_with_handle(str(local), app=app, read_only=readonly, mode="resolved")
        record(root / "open.result.json", opened)
        mode = opened["open_mode"]
        require(opened["ok"] is True and opened["api_errors"] == opened["api_warnings"] == 0
                and mode["actual_read_only"] is readonly and mode["view_only"] is False
                and mode["actual"] in ("resolved", "unknown") and doc is not None, "open failed")
        if readonly:
            target = local
            final = check("reopened", target, FINAL, None, True)
            report.update(ids_match_writer=final["ids"] == writer["final"]["ids"],
                          cross_process_identity_verified=False)
            require(final["ids"] == writer["final"]["ids"], "reopened GetID differs")
        else:
            check("initial", local, BEFORE, [5, 10], True)
            record(root / "rename.intent.json", dict(id=10, old=BEFORE[1], new=RENAMED[1]))
            value = rename(handles[10])
            record(root / "rename.result.json", dict(value=value, type=type(value).__name__))
            require(value is None, "unexpected SetName return")
            check("renamed", local, RENAMED, [5, 10], False)
            record(root / "reorder.intent.json", dict(names=list(FINAL), variant="VT_ARRAY|VT_BSTR"))
            value = reorder(doc)
            record(root / "reorder.result.json", dict(value=value, type=type(value).__name__))
            require(value is True, "ReorderSheets failed")
            check("reordered", local, FINAL, [10, 5], False)
            target = root / "edited.SLDDRW"
            require(not target.exists() and not target.is_symlink() and digest(local) == expected, "save target")
            record(root / "save.intent.json", dict(path=str(target)))
            receipt = {}
            saved = save_as3(doc, str(target), receipt=receipt)
            record(root / "save.result.json", receipt)
            require(saved is True and receipt["save_errors"] == receipt["save_warnings"] == 0
                    and digest(target) != BLANK, "SaveAs3 failed")
            final = check("saved", target, FINAL, [10, 5], True)
        sha = digest(target)
        app.CloseDoc(get(doc, "GetTitle"))
        require(get(app, "GetDocumentCount") == 0 and digest(source) == digest(local) == expected
                and digest(target) == sha, "close or hash mismatch")
        report.update(success=True, sha256=sha, final=final)
        return report
    except BaseException as exc:
        report["first_error"] = dict(type=type(exc).__name__, message=str(exc), trace=traceback.format_exc())
        raise
    finally:
        record(root / "observation.json", report)
