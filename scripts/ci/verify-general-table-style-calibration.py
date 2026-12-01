"""Calibrate one General table decoration on a native disposable drawing."""

import argparse
import hashlib
import json
import os
from pathlib import Path
from shutil import copyfile
from uuid import uuid4

from swcli.hosts import windows_general_table_font as general
from swcli.hosts.native_trace import trace_native_request
from swcli.hosts.windows import _com_value as get
from swcli.hosts.windows_documents import open_windows_document_with_handle
from swcli.hosts.windows_native_files import save_as_native_windows


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(app, source, output, field, report):
    require(get(app, "RevisionNumber") == "33.5.0" and get(app, "GetDocumentCount") == 0,
            "Calibration requires an empty SOLIDWORKS 33.5.0 session")
    source_hash = report["source_sha256"] = digest(source)
    working = output / "working.SLDDRW"
    copyfile(source, working)
    saved = output / "changed.SLDDRW"
    constants = general.fonts._installed_constants(general_table_write=True, include_linear=True)
    document = None

    def close():
        nonlocal document
        app.CloseDoc(get(document, "GetTitle"))
        document = None
        require(get(app, "GetDocumentCount") == 0, "Calibration drawing remained open")

    def inspect():
        return general._observe(document, constants, include_linear=True)[1]

    try:
        report["open"], document = open_windows_document_with_handle(str(working), app=app)
        require(report["open"]["ok"] and document is not None, "Opening the working drawing failed")
        report["before"] = before = inspect()
        require(before["general"][field] is False, "Fixture must start with decoration disabled")

        def check_binding():
            require(get(app, "GetDocumentCount") == 1
                    and general.fonts._same(app, document, get(app, "ActiveDoc"))
                    and Path(get(document, "GetPathName")).resolve() == working,
                    "Working drawing binding changed")

        def edit(value, expected):
            result = {"mutation": {"attempted": False, "may_have_changed": False}}
            request_id = uuid4().hex
            report.setdefault("edits", []).append({"request_id": request_id, "value": value, "receipt": result})
            with trace_native_request(request_id, "general-table-style-calibration"):
                return general.calibrate_general_table_style(
                    app, document, field, value, before["defaults"], expected,
                    general.fonts._state(document)[1], check_binding, result)

        try:
            edit(True, {**before["general"], field: True})
        except general.fonts.DocumentFontScopeConflict:
            require(report["edits"][-1]["receipt"]["mutation"]["attempted"] is False and inspect() == before,
                    "Stale snapshot reached a write")
        else:
            raise RuntimeError("Stale snapshot was accepted")
        require(edit(False, before["general"])["changed"] is False, "Same value changed the drawing")
        require(edit(True, before["general"])["changed"] is True, "Style did not change")
        report["after"] = after = inspect()
        require(edit(True, after["general"])["changed"] is False, "Repeated target changed the drawing")
        report["save"] = save_as_native_windows(str(saved), document=document)
        require(report["save"]["ok"] and report["save"]["save_warnings"] == 0, "Saving a copy failed")
        saved_hash = report["saved_sha256"] = digest(saved)
        close()
        report["reopen"], document = open_windows_document_with_handle(str(saved), app=app, read_only=True)
        require(report["reopen"]["ok"] and document is not None
                and general.fonts._general_table_read_access(document) == (True, False, False)
                and get(document, "GetSaveFlag") is False, "Saved drawing did not reopen cleanly in read-only mode")
        report["reopened_observation"] = inspect()
        require(report["reopened_observation"] == after, "Complete font state changed on reopen")
        close()
        require(digest(saved) == saved_hash and digest(working) == source_hash and digest(source) == source_hash,
                "A readback or working copy changed input bytes")
    except Exception:
        if document is not None:
            try:
                close()
            except Exception as exc:
                report["cleanup_error"] = {"type": type(exc).__name__, "message": str(exc)}
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--field", required=True, choices=("underline", "strikeout"))
    parser.add_argument("--source-head", required=True)
    args = parser.parse_args()
    os.environ["SWCLI_TRACE_NATIVE_CALLS"] = "1"
    output = args.output_dir.resolve()
    output.mkdir()
    report = {"field": args.field, "source_head": args.source_head,
              "public_acceptance": False, "success": False}
    try:
        require(general.fonts._native_windows_runtime(), "Native Windows is required")
        import win32com.client

        app = win32com.client.GetActiveObject("SldWorks.Application")
        run(app, args.source.resolve(), output, args.field, report)
        report["success"] = True
    except Exception as exc:
        report["error"] = {"type": type(exc).__name__, "message": str(exc)}
        raise
    finally:
        (output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
