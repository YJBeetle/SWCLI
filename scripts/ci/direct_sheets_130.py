"""Generate a blank two- or three-tab drawing on a supervisor-owned empty host."""

import gc
from hashlib import sha256
import time
from pathlib import Path

from swcli.hosts.windows import _com_value as read
from swcli.hosts.windows_document_detailing import _load_constants
from swcli.hosts.windows_feature_inspection import _same
from swcli.hosts.windows_save_as import save_as3


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def run(mode, app, base, record):
    import pythoncom

    path = base / "tabs.reorder.SLDDRW"
    require(mode in ("fixture", "fixture2") and base.is_absolute() and not path.exists() and not path.is_symlink(),
            "fresh fixture path required")
    require(read(app, "GetDocumentCount") == 0 and read(app, "Visible") is False
            and read(app, "RevisionNumber") == "33.5.0", "isolated empty hidden host required")
    install = Path(read(app, "GetExecutablePath"))
    if install.suffix.lower() == ".exe":
        install = install.parent
    template = install / "data" / "templates" / "gb.drwdot"
    require(template.is_file() and not template.is_symlink(), "GB drawing template unavailable")
    paper = _load_constants(str(install / "swconst.tlb"), ("swDwgPaperA4size",))["swDwgPaperA4size"]
    record(stage="create", template_sha256=sha256(template.read_bytes()).hexdigest(), paper=paper)
    doc = app.NewDocument(str(template), paper, 0., 0.)
    require(doc is not None and read(doc, "GetSheetCount") == 1, "expected one new sheet")

    def guard():
        require(read(app, "GetDocumentCount") == 1 and _same(app, doc, read(app, "ActiveDoc"))
                and _same(app, read(app, "ActiveDoc"), doc), "generated drawing lost")

    guard()
    props = read(read(doc, "GetCurrentSheet"), "GetProperties2")
    names = list(read(doc, "GetSheetNames"))
    additions = ("Sheet2",) if mode == "fixture2" else ("中间-2", "Review-3")
    for name in additions:
        guard()
        record(stage="new-sheet", name=name)
        added = doc.NewSheet3(name, paper, 13, 1., 1., bool(props[4]), "", props[5], props[6], "")
        record(stage="added", name=name, added=added)
        require(added is True, "NewSheet3 failed")
        names.append(name)
    for name in names:
        guard()
        if read(read(doc, "GetCurrentSheet"), "GetName") != name:
            require(doc.ActivateSheet(name) is True, "fixture activation failed")
        require(read(read(doc, "GetCurrentSheet"), "GetName") == name
                and read(doc, "EditRebuild3") is True, "fixture rebuild failed")
    active = names[0] if mode == "fixture2" else names[1]
    require(doc.ActivateSheet(active) is True and read(read(doc, "GetCurrentSheet"), "GetName") == active
            and list(read(doc, "GetSheetNames")) == names, "fixture active sheet or order differs")
    guard()
    require(not path.exists() and not path.is_symlink(), "fixture path occupied")
    receipt = {}
    rows = [dict(id=read(doc.Sheet(name), "GetID"), name=name) for name in names]
    record(stage="save-fixture", names=names, current=active, sheets=rows, path=str(path))
    try:
        saved = save_as3(doc, str(path), receipt=receipt)
    finally:
        record(stage="fixture-result", receipt=receipt)
    require(saved is True and receipt["save_errors"] == receipt["save_warnings"] == 0
            and read(doc, "GetSaveFlag") is False and path.samefile(read(doc, "GetPathName")),
            "fixture save failed")
    guard()
    digest = sha256(path.read_bytes()).hexdigest()
    title = read(doc, "GetTitle")
    doc = None
    gc.collect()
    app.CloseDoc(title)
    require(read(app, "GetDocumentCount") == 0, "fixture still open")
    record(stage="fixture-empty", sha256=digest)
    until = time.monotonic() + 2
    while time.monotonic() < until:
        pythoncom.PumpWaitingMessages()
        time.sleep(.05)
    require(read(app, "GetDocumentCount") == 0 and digest == sha256(path.read_bytes()).hexdigest(),
            "fixture closure failed")
    record(stage="fixture-closed", sha256=digest)
