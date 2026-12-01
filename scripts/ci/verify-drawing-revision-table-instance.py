"""Private Windows calibration for inserting and editing a real revision table."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from shutil import copyfile
import time

from gate_support.unit_owned_native import capture
from swcli.daemon.server import acquire_resident_app
from swcli.hosts.drawing_geometry import require
from swcli.hosts.windows_documents import export_active_windows_document
from swcli.hosts.windows_drawing_revision_tables import (
    edit_revision_description, insert_revision_table, read_revision_table,
)
from swcli.hosts.windows_drawings import _get, create_drawing_windows_with_handle
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.hosts.windows_open_modes import open_explicit_document


def run(app, args, record, checkpoint):
    path = (args.output_dir / "revision-A.SLDDRW").resolve()
    if args.existing_drawing:
        require(sha256(args.existing_drawing.read_bytes()).hexdigest() == args.existing_sha256,
                "fixture drawing SHA-256 differs")
        copyfile(args.existing_drawing, path)
    else:
        created, document = create_drawing_windows_with_handle(
            app=app, template=str(args.drawing_template), projection="third-angle")
        record["create"] = created
        require(created["ok"], "drawing fixture creation failed")
        inserted = record["insert"] = insert_revision_table(
            app=app, document=document, sheet_name=created["sheet"]["name"], template=args.revision_template,
            position=(.28, .19), initial_revision="A")
        checkpoint()
        require(inserted["ok"], "revision table fixture insertion failed")
        save = record["initial_save"] = save_as_native_windows(str(path), document=document)
        require(save["ok"], "initial revision table save failed")
        app.CloseDoc(_get(document, "GetTitle"))
    original_hash = sha256(path.read_bytes()).hexdigest()
    document = open_explicit_document(app, path, 3, "resolved", {}, False, None,
                                      record.setdefault("writable_open", {}))
    require(document is not None and _get(document, "IsOpenedReadOnly") is False,
            "existing revision drawing did not reopen writable")
    sheet_name = _get(_get(document, "GetCurrentSheet"), "GetName")
    record["baseline"] = read_revision_table(document, sheet_name)
    target = dict(app=app, document=document, sheet_name=sheet_name, revision="A")
    negative = record["stale"] = edit_revision_description(
        **target, expected="stale value", replacement="Changed")
    require(not negative["ok"] and not negative["mutation"]["attempted"], "stale value was accepted")
    changed = record["edit"] = edit_revision_description(
        **target, expected="", replacement="Revision description verified")
    checkpoint()
    require(changed["ok"] and changed["mutation"]["attempted"], "description edit failed")
    noop = record["noop"] = edit_revision_description(
        **target, expected="Revision description verified", replacement="Revision description verified")
    require(noop["ok"] and not noop["mutation"]["attempted"], "matching request wrote again")
    edited = (args.output_dir / "revision-description.SLDDRW").resolve()
    record["edited_save"] = save_as_native_windows(str(edited), document=document)
    require(record["edited_save"]["ok"], "edited revision table save failed")
    app.CloseDoc(_get(document, "GetTitle"))
    saved_hash = sha256(edited.read_bytes()).hexdigest()
    verify_saved(app, args, record, edited, changed["table"])
    require(sha256(edited.read_bytes()).hexdigest() == saved_hash
            and sha256(path.read_bytes()).hexdigest() == original_hash, "native bytes changed unexpectedly")


def verify_saved(app, args, record, edited, expected_table):
    before = sha256(edited.read_bytes()).hexdigest()
    reopened = open_explicit_document(app, edited, 3, "resolved", {}, True, None,
                                      record.setdefault("readonly_open", {}))
    opened = record["readonly_open"]
    mode = opened["open_mode"]
    sheet_only = (reopened is not None and mode["actual"] == "unknown" and mode.get("detailing_mode") is False
                  and all(mode.get(key) == 0 for key in
                          ("lightweight_count", "resolved_count", "unloaded_count"))
                  and all(len(group) == 1 for group in (_get(reopened, "GetViews") or ())))
    require(reopened is not None and opened["api_errors"] == opened["api_warnings"] == 0
            and mode["actual_read_only"] is True and mode["view_only"] is False
            and "observation_error" not in mode and (mode["matches_request"] is True or sheet_only),
            "drawing did not reopen in actual read-only normal sheet mode")
    sheet_name = _get(_get(reopened, "GetCurrentSheet"), "GetName")
    record["reopened"] = read_revision_table(reopened, sheet_name)
    require(record["reopened"] == expected_table and not _get(reopened, "GetSaveFlag"),
            "reopened revision table differs")
    pdf = args.output_dir / "revision-description.PDF"
    record["pdf"] = export_active_windows_document(str(pdf), app=app, document=reopened, strict=True)
    require(record["pdf"]["ok"], "revision PDF export failed")
    app.CloseDoc(_get(reopened, "GetTitle"))
    require(sha256(edited.read_bytes()).hexdigest() == before, "read-only operation changed the saved drawing")


def verify_independent(app, args, record):
    require(sha256(args.existing_drawing.read_bytes()).hexdigest() == args.existing_sha256,
            "saved drawing SHA-256 differs")
    drawing = (args.output_dir / "revision-description.SLDDRW").resolve()
    copyfile(args.existing_drawing, drawing)
    expected = json.loads(args.expected_table.read_text(encoding="utf-8"))
    verify_saved(app, args, record, drawing, expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("output-dir", "drawing-template", "revision-template", "expected-image"):
        parser.add_argument("--" + field, type=Path, required=True)
    parser.add_argument("--admission", type=Path, required=True)
    parser.add_argument("--existing-drawing", type=Path)
    parser.add_argument("--existing-sha256")
    parser.add_argument("--expected-table", type=Path)
    args = parser.parse_args()
    if bool(args.existing_drawing) != bool(args.existing_sha256):
        parser.error("existing drawing and SHA-256 must be supplied together")
    if args.expected_table and not args.existing_drawing:
        parser.error("independent reopen requires an existing drawing")
    args.output_dir.mkdir()
    import pythoncom
    import win32api
    import win32com.client
    import win32event
    import win32process

    record = dict(ok=False, cleanup_errors=[])
    app = handle = None

    def checkpoint():
        output = args.output_dir / "revision-table.json"
        pending = output.with_suffix(".pending")
        pending.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
        pending.replace(output)

    pythoncom.CoInitialize()
    try:
        launched = time.time()
        app, owned = acquire_resident_app(win32com.client, visible=True)
        require(owned, "expected an owned SOLIDWORKS host")
        handle, record["cad_identity"] = capture(_get(app, "GetProcessID"), launched, str(args.expected_image),
                                                terminate_right=False)
        checkpoint()
        deadline = time.monotonic() + 20
        while not args.admission.is_file():
            require(time.monotonic() < deadline, "external owned-handle admission timed out")
            time.sleep(.1)
        require(json.loads(args.admission.read_text(encoding="utf-8")) == record["cad_identity"],
                "external CAD admission differs from worker identity")
        if args.expected_table:
            verify_independent(app, args, record)
        else:
            run(app, args, record, checkpoint)
        record["ok"] = True
    except Exception as error:
        record["error"] = dict(type=type(error).__name__, message=str(error))
    finally:
        if app is not None:
            try:
                for document in _get(app, "GetDocuments") or ():
                    app.CloseDoc(_get(win32com.client.Dispatch(document), "GetTitle"))
                require(not _get(app, "GetDocuments"), "CAD still has documents")
                _get(app, "ExitApp")
                record["exit_app_returned"] = True
            except Exception as error:
                record["cleanup_errors"].append(str(error))
        pythoncom.CoUninitialize()
        if handle is not None:
            try:
                require(win32event.WaitForSingleObject(handle, 30000) == win32event.WAIT_OBJECT_0,
                        "owned CAD did not signal within exit budget")
                record["cad_exit_code"] = win32process.GetExitCodeProcess(handle)
            except Exception as error:
                record["cleanup_errors"].append(str(error))
            finally:
                win32api.CloseHandle(handle)
        checkpoint()
    require(record["ok"] and not record["cleanup_errors"] and record.get("cad_exit_code") == 0,
            "revision table calibration or CAD exit failed; inspect original receipt")


if __name__ == "__main__":
    main()
