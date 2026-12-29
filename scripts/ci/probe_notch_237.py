"""Supervised, single-use notch probe. No user input documents."""
import hashlib
import importlib.util
from pathlib import Path

from swcli.hosts.windows import _com_value
from swcli.hosts.windows_face_lineage import trace_face_references
from swcli.topology_face_relations import prove_face_rebind, prove_face_merge


def run(app, output, record):
    import pythoncom
    spec = importlib.util.spec_from_file_location("notch_fixture", Path(__file__).with_name(
        "verify-topology-calibration.py"))
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    check = fixture.checked
    check(output.is_absolute() and output.resolve() == output and not any(output.iterdir())
          and _com_value(app, "GetDocumentCount") == 0 and _com_value(app, "Visible") is False,
          "empty hidden fixture host required")
    install = Path(r"C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS")
    fixture.TYPE_LIBRARY_PATH = install / "sldworks.tlb"
    constants = fixture.read_constants(pythoncom, install / "swconst.tlb")
    case, live, report = {}, {}, dict(cleanup_errors=[])

    def trace_faces(phase, document, previous, current):
        def state():
            return [_com_value(document, name) for name in ("GetUpdateStamp", "GetSaveFlag")]
        before = state()
        links = trace_face_references(app, _com_value(document, "Extension"), previous, current)
        check(before == state(), "native lookup changed document")
        record(lineage_phase=phase, native_links=links, state=before,
               old_bounds=[x.bounds for x in previous], new_bounds=[x.bounds for x in current])
        if phase == "reopen":
            check(links[-1]["match"] == 0, "merged reference failed after reopening")
        if phase == "split":
            for x in (-10, 10):
                proof = prove_face_rebind(previous[0], current, (x, 5), removed_bounds=(-3, 0, 3, 10))
                check(proof["target_identity"] == next(f.identity for f in current
                      if f.bounds[0] < x < f.bounds[2]), "split witness mismatch")
        else:
            for x in (-10, 10):
                proof = prove_face_merge(previous[:2], current[0], (x, 5), restored_bounds=(-3, 0, 3, 10))
                check(proof["source_identity"] == next(f.identity for f in previous[:2]
                      if f.bounds[0] < x < f.bounds[2]), "merge witness mismatch")

    def call(name, fn):
        record(stage=name)
        return fn()

    try:
        fixture.calibrate_case(app, output, constants, "front", False, call, case, report, live,
                               profile_kind="notch", trace_faces=trace_faces)
    except Exception:
        doc = live.get("document")
        if doc is not None:
            try:
                active = _com_value(app, "ActiveDoc")
                path = _com_value(doc, "GetPathName")
                if (_com_value(app, "Visible") is False and _com_value(app, "GetDocumentCount") == 1
                        and active is not None and fixture.harness._same(app, active, doc)
                        and fixture.harness._same(app, doc, active)
                        and (path == "" or Path(path) == output/"notch.SLDPRT")):
                    title = _com_value(doc, "GetTitle")
                    if title:
                        app.CloseDoc(title)
                        record(failed_fixture_closed=_com_value(app, "GetDocumentCount") == 0)
            except Exception as exc:
                record(cleanup_error=str(exc))
        raise
    check(case["success"] and not report["cleanup_errors"] and live["document"] is None,
          "incomplete notch test")
    check(case["final_file_sha256"] == hashlib.sha256((output/"notch.SLDPRT").read_bytes()).hexdigest(),
          "file changed on close")
    record(notch_complete=True, face_relations=case["face_relations"],
           reopened_sha256=case["final_file_sha256"], split_sha256=case["mutated_file_sha256"])
