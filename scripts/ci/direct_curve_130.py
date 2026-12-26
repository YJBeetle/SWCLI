"""Supervised fixture creation only. Never attach, launch, retry or edit an input."""
import hashlib
import sys

INITIAL = ['"rise"*t', '20*t', '0*t']


def require(condition, message):
    if not condition:
        raise ValueError(message)


def run(mode, app, base, record):
    from swcli.hosts.windows import _com_value as read
    from swcli.hosts.windows_documents import diagnose_active_windows_document
    from swcli.hosts.windows_equation_curve import same
    from swcli.hosts.windows_native_files import save_as_native_windows
    from swcli.hosts.windows_parts import create_part_windows_with_handle

    require(mode in ("fixture", "dual") and base.is_absolute() and not any(base.iterdir()),
            "empty absolute fixture directory required")
    path = base / "curve.SLDPRT"
    if mode == "dual":
        from scripts.ci.make_loft_three_sections import run as make_loft
        return make_loft(app, path, record, dual_guides=True)

    require(read(app, "GetDocumentCount") == 0 and read(app, "RevisionNumber") == "33.5.0",
            "isolated empty 2025 SP5 host required")
    created, doc = create_part_windows_with_handle(app=app)
    record(created=created)
    require(doc is not None and created["ok"], "new part failed")
    try:
        manager = read(doc, "GetEquationMgr")
        require(read(manager, "GetCount") == 0, "unexpected pre-existing equations")
        index = manager.Add2(-1, '"rise"=3', True)
        record(equation_index=index)
        require(type(index) is int and index == 0, "global variable creation failed")
        sketches = read(doc, "SketchManager")
        require(read(sketches, "ActiveSketch") is None, "unexpected active sketch")
        sketches.Insert3DSketch(True)
        sketch = read(sketches, "ActiveSketch")
        require(sketch is not None, "3D sketch did not open")
        try:
            result = sketches.CreateEquationSpline2(*INITIAL, "0", "1", False, 0., 0., 0., False, False)
            require(result is not None, "equation creation failed")
        finally:
            failed = sys.exc_info()[0] is not None
            try:
                require(same(app, read(sketches, "ActiveSketch"), sketch), "lost sketch ownership")
                sketches.Insert3DSketch(True)
            except Exception as exc:
                record(sketch_cleanup_error=str(exc))
                if not failed:
                    raise
        doc.ClearSelection2(True)
        require(doc.ForceRebuild3(False) is True, "fixture rebuild failed")
        report = diagnose_active_windows_document(app=app, document=doc, parametric=True)
        record(fixture=report)
        require(report["ok"] and report["diagnostics"]["healthy"] and report["needs_rebuild"] == 0,
                "unhealthy fixture")
        frame = report["parametric"]
        row, = frame["equations"]
        curve, = frame["features"][-1]["equation_curves"]
        require(curve["xyz"] == INITIAL and curve["locked"] == [False, False]
                and curve["parameter_range"] == [0, 1] and row["global_variable"]
                and row["configuration_option"] == 2 and row["value"] == 3,
                "unexpected fixture variable, expression or locks")
        saved = save_as_native_windows(str(path), document=doc)
        record(saved=saved)
        require(saved["ok"] and saved["save_errors"] == saved["save_warnings"] == 0
                and read(doc, "GetSaveFlag") is False, "fixture save failed")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
    finally:
        failed = sys.exc_info()[0] is not None
        try:
            docs = read(app, "GetDocuments") or ()
            require(len(docs) == 1 and same(app, docs[0], doc), "lost fixture document")
            app.CloseDoc(read(doc, "GetTitle"))
            require(read(app, "GetDocumentCount") == 0, "fixture document remained open")
        except Exception as exc:
            record(cleanup_error=str(exc))
            if not failed:
                raise
    require(hashlib.sha256(path.read_bytes()).hexdigest() == digest, "fixture changed on close")
    record(closed=True, sha256=digest)
    return digest
