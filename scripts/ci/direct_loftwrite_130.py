"""Build only the stock and unused sketches of one isolated guided-loft case."""
import hashlib
import sys
from pathlib import Path

from swcli.guided_loft import require
from swcli.hosts.windows import _com_value as read
from swcli.hosts.windows_features import extrude_sketch_windows_with_handle
from swcli.hosts.windows_loft_scope import same
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.hosts.windows_parts import create_part_windows_with_handle
from swcli.hosts.windows_reference_planes import inventory
from swcli.hosts.windows_sketches import create_circle_sketch_windows_with_handle, _standard_plane


def run(mode, app, base, record):
    require(mode in ("boss", "cut") and not read(app, "GetDocuments")
            and read(app, "RevisionNumber") == "33.5.0", "expected exclusive empty host")
    path = Path(base)/(mode+".SLDPRT")
    require(path.is_absolute() and not path.exists() and not path.is_symlink(), "new path required")
    created, doc = create_part_windows_with_handle(app=app)
    record(created=created)
    require(created["ok"] and doc is not None, "new part failed")
    try:
        if mode == "cut":
            for radius, x, depth in ((5., 0., 30.), (2., 30., 15.)):
                result, feature = create_circle_sketch_windows_with_handle(
                    app=app, document=doc, plane="top", radius_mm=radius, center_x_mm=x)
                record(stock_sketch=result)
                require(result["ok"] and feature is not None, "stock sketch failed")
                result, stock = extrude_sketch_windows_with_handle(
                    app=app, document=doc, sketch_feature=feature, depth_mm=depth, merge=False)
                record(stock_extrude=result)
                require(result["ok"] and stock is not None, "stock extrusion failed")
            require(len(doc.GetBodies2(0, False)) == 2, "expected two solids")
        top = _standard_plane(doc, "top", primary_only=True)
        manager, sketches = read(doc, "FeatureManager"), read(doc, "SketchManager")
        planes = [top]
        for y in (15., 30.):
            prior = inventory(doc)
            doc.ClearSelection2(True)
            require(top.Select2(False, 0) is True and manager.InsertRefPlane(8, y/1000, 0, 0., 0, 0.)
                    is not None, "failed to offset Top")
            doc.ClearSelection2(True)
            plane, = [p for p in inventory(doc) if not any(same(app, p, q) for q in prior)]
            planes.append(plane)
        for plane, x in zip(planes, (2., 2.2, 2.)):
            require(plane.Select2(False, 0) is True, "plane selection failed")
            sketches.InsertSketch(True)
            try:
                require(read(sketches, "ActiveSketch") is not None, "missing sketch")
                vertices = [(x-.7, -.45), (x+.7, -.45), (x+.7, .45), (x-.7, .45)]
                old = read(sketches, "AddToDB")
                try:
                    sketches.AddToDB = True
                    for (a, b), (c, d) in zip(vertices, vertices[1:] + vertices[:1]):
                        require(sketches.CreateLine(a/1000, b/1000, 0., c/1000, d/1000, 0.) is not None,
                                "section line failed")
                finally:
                    sketches.AddToDB = old
            finally:
                if read(sketches, "ActiveSketch") is not None:
                    sketches.InsertSketch(True)
            doc.ClearSelection2(True)
        for expr in ("2.7+0.8*t*(1-t)", "1.3+0.8*t*(1-t)"):
            sketches.Insert3DSketch(True)
            try:
                require(sketches.CreateEquationSpline2(expr, "30*t", "0", "0", "1", False, 0., 0., 0.,
                                                       False, False) is not None, "guide creation failed")
            finally:
                if read(sketches, "ActiveSketch") is not None:
                    sketches.Insert3DSketch(True)
            doc.ClearSelection2(True)
        require(doc.ForceRebuild3(False) is True, "stock rebuild failed")
        saved = save_as_native_windows(str(path), document=doc)
        record(saved=saved)
        require(saved["ok"] and saved["save_errors"] == saved["save_warnings"] == 0
                and read(doc, "GetSaveFlag") is False, "fixture save failed")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        record(output=str(path), sha256=digest)
    finally:
        failed = sys.exc_info()[0] is not None
        try:
            owned, = read(app, "GetDocuments")
            require(same(app, owned, doc), "lost owned document")
            app.CloseDoc(read(doc, "GetTitle"))
            require(not read(app, "GetDocuments"), "close failed")
        except Exception as exc:
            record(cleanup_error=str(exc))
            if not failed:
                raise
    require(hashlib.sha256(path.read_bytes()).hexdigest() == digest, "fixture changed on close")
    return digest
