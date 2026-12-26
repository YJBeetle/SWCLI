"""Add a second independent configuration to a fresh copy of the SDK seed only."""
import hashlib
import math
import shutil

from swcli.hosts.windows import _com_value as read
from swcli.hosts.windows_documents import open_windows_document_with_handle
from swcli.hosts.windows_feature_inspection import _same
from swcli.hosts.windows_measurements import measure_part_windows
from swcli.hosts.windows_save_as import save_as3


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def digest(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1, "unexpected seed")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(mode, app, base, record):
    require(mode == "dual" and read(app, "GetDocumentCount") == 0 and read(app, "Visible") is False,
            "exclusive hidden instance required")
    seed = base / "seed.SLDPRT"
    path = base / "dual.SLDPRT"
    original = digest(seed)
    require(original == seed.with_suffix(".sha256").read_text(encoding="ascii").strip()
            and not path.with_suffix(".sha256").exists(), "unexpected SDK seed")
    with seed.open("rb") as src, path.open("xb") as dst:
        shutil.copyfileobj(src, dst)
    require(not seed.samefile(path) and digest(path) == original, "copy mismatch")
    report, doc = open_windows_document_with_handle(str(path), app=app, mode="resolved", read_only=False)
    record(opened=report, input_sha256=original)
    require(report["ok"] and report["api_errors"] == report["api_warnings"] == 0
            and report["open_mode"]["actual"] == "resolved" and report["open_mode"]["matches_request"]
            and not read(doc, "GetSaveFlag"), "unexpected input")

    def bound():
        require(read(app, "GetDocumentCount") == 1 and _same(app, read(app, "ActiveDoc"), doc)
                and path.samefile(read(doc, "GetPathName")) and not read(doc, "IsOpenedReadOnly")
                and read(doc, "SelectionManager").GetSelectedObjectCount2(-1) == 0
                and read(read(doc, "SketchManager"), "ActiveSketch") is None, "document or selection changed")
        measured = measure_part_windows(document=doc)
        require(measured["ok"] and abs(measured["metrics"]["volume_mm3"]-(12000-40*(1-math.pi/4))) < 1e-5,
                "seed geometry differs")

    bound()
    old, = read(doc, "GetConfigurationNames")
    manager = read(doc, "ConfigurationManager")
    name = "ExperimentControl"
    require(name != old, "duplicate configuration")
    record(begin="ConfigurationManager.AddConfiguration2", configuration=name)
    added = manager.AddConfiguration2(name, "experiment", "", 0, "", "", True)
    require(added is not None and read(added, "Name") == name and read(added, "GetParent") is None
            and set(read(doc, "GetConfigurationNames")) == {old, name}, "configuration creation failed")
    require(doc.ForceRebuild3(False) is True, "rebuild failed")
    bound()
    receipt = {}
    try:
        saved = save_as3(doc, str(path), receipt=receipt, stage="experiment-fixture")
    finally:
        record(save=receipt)
    require(saved and receipt["save_errors"] == receipt["save_warnings"] == 0
            and not read(doc, "GetSaveFlag"), "save failed")
    bound()
    sha = digest(path)
    app.CloseDoc(read(doc, "GetTitle"))
    require(read(app, "GetDocumentCount") == 0 and digest(path) == sha and digest(seed) == original
            and sha != original, "fixture changed on close")
    with path.with_suffix(".sha256").open("x", encoding="ascii") as stream:
        stream.write(sha)
    record(proof=True, sha256=sha)
