"""Private COM gate for one four-column hole table on a copied plate drawing."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil

from swcli.daemon.server import acquire_resident_app
from swcli.hosts.drawing_geometry import require
from swcli.hosts.windows_documents import save_active_windows_document
from swcli.hosts.windows_drawing_hole_tables import insert_plate_hole_table, observe_plate_hole_table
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
    saved = record["save"] = save_active_windows_document(app=app, document=doc)
    require(saved["ok"] and not _get(doc, "GetSaveFlag"), "native drawing save failed")
    save_receipt()
    app.CloseDoc(title)
    require(app.GetOpenDocumentByName(str(drawing)) is None, "drawing did not close before reopen")
    saved_hash = digest(drawing)
    reopened = open_resolved(app, drawing, 3, True, record.setdefault("read_only_open", {}))
    observed = record["reopened_table"] = observe_plate_hole_table(
        reopened, target=target, datum=datum, holes=holes, feature=insert["table"]["feature"])
    require(observed == insert["table"] and not _get(reopened, "GetSaveFlag"),
            "native row/geometry evidence changed after reopen")
    app.CloseDoc(_get(reopened, "GetTitle"))
    require(digest(drawing) == saved_hash and digest(part) == fixture["files"][part.name],
            "read-only reopen changed native artifact")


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
