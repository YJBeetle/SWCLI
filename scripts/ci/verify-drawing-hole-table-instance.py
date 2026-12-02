"""Private COM gate for one four-column hole table on a copied plate drawing."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil

from swcli.daemon.server import acquire_resident_app
from swcli.hosts.drawing_geometry import require
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.hosts.windows_drawing_hole_tables import insert_plate_hole_table
from swcli.hosts.windows_drawings import _get
from swcli.hosts.windows_open_modes import open_explicit_document


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def open_resolved(app, path, kind, read_only, record):
    document = open_explicit_document(app, path, kind, "resolved", {}, read_only, None, record)
    mode = record["open_mode"]
    require(document is not None and record["api_errors"] == 0 and mode["actual"] == "resolved"
            and mode["actual_read_only"] is read_only and not mode["view_only"], "actual native open mode differs")
    return document


def run(args, app, record):
    import pythoncom
    from win32com.client import VARIANT

    fixture = json.loads((args.fixture_dir / "plate.json").read_text(encoding="utf-8"))
    for name, expected in fixture["files"].items():
        source = args.fixture_dir / name
        require(digest(source) == expected, f"fixture SHA-256 mismatch for {name}")
        shutil.copyfile(source, args.output_dir / name)

    part = (args.output_dir / "drilled-plate.SLDPRT").resolve()
    drawing = (args.output_dir / "drilled-plate.SLDDRW").resolve()
    target = dict(sheet=fixture["sheet"], parent_view=fixture["parent_view"],
                  source_path=str(part), configuration=fixture["configuration"])
    z = args.face_z_mm / 1000
    datum = (-.02, -.015, z)
    holes = [(-.008, -.003, z, .002), (.01, .005, z, .003)]
    record["expected"] = dict(datum=datum, holes=holes, native_view=target)
    def save_receipt():
        (args.output_dir / "hole-table.json").write_text(
            json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")

    open_resolved(app, part, 1, True, record.setdefault("part_open", {}))
    doc = open_resolved(app, drawing, 3, False, record.setdefault("copy_open", {}))
    title = _get(doc, "GetTitle")
    errors = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
    require(app.ActivateDoc3(title, False, 1, errors) is not None, f"cannot activate drawing: {errors.value}")
    insert = record["insert"] = insert_plate_hole_table(
        app=app, document=doc, target=target, datum=datum, x_endpoint=(.02, -.015, z),
        y_endpoint=(-.02, .015, z), holes=holes, template=args.hole_template,
        position=(.2, .19),
    )
    save_receipt()
    require(insert["ok"], "hole table insertion or binding failed")
    output = drawing.with_name("drilled-plate-with-hole-table.SLDDRW")
    saved = record["save"] = save_as_native_windows(str(output), document=doc)
    save_receipt()
    require(saved["ok"] and saved["save_errors"] == saved["save_warnings"] == 0
            and not _get(doc, "GetSaveFlag"), "native drawing SaveAs3 failed")
    record["saved_sha256"] = digest(output)
    app.CloseDoc(_get(doc, "GetTitle"))
    require(app.GetOpenDocumentByName(str(output)) is None, "saved drawing did not close")
    record["source_hashes_after_close"] = {path.name: digest(path) for path in (part, drawing)}
    require(record["source_hashes_after_close"] == fixture["files"],
            "insertion or save changed the original fixture")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for label in ("fixture-dir", "output-dir", "hole-template"):
        parser.add_argument("--" + label, type=Path, required=True)
    parser.add_argument("--face-z-mm", type=int, choices=(0, 8), required=True)
    args = parser.parse_args()
    args.output_dir.mkdir()
    import pythoncom
    import win32com.client

    record = dict(ok=False, cleanup_errors=[])
    app = None
    pythoncom.CoInitialize()
    try:
        app, owned = acquire_resident_app(win32com.client, visible=True)
        require(owned, "exclusive owned SOLIDWORKS required")
        record["cad_pid"] = _get(app, "GetProcessID")
        run(args, app, record)
        record["ok"] = True
    except Exception as error:
        record["error"] = dict(type=type(error).__name__, message=str(error))
    finally:
        if app is not None:
            try:
                for document in _get(app, "GetDocuments") or ():
                    app.CloseDoc(_get(win32com.client.Dispatch(document), "GetTitle"))
                require(not _get(app, "GetDocuments"), "owned CAD still has documents")
                _get(app, "ExitApp")
            except Exception as error:
                record["cleanup_errors"].append(str(error))
        pythoncom.CoUninitialize()
        (args.output_dir / "hole-table.json").write_text(
            json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    require(record["ok"] and not record["cleanup_errors"], "private hole-table gate failed; inspect receipt")


if __name__ == "__main__":
    main()
