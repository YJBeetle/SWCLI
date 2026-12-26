"""Build a disposable dual-guide cut with optional spare sketches for one SDK edit."""
import hashlib
import json
import sys
from pathlib import Path

from swcli.hosts.windows_loft_scope import require, _read_scope, _sources
from swcli.hosts.windows_feature_selections import _null_dispatch
from swcli.hosts.windows_documents import diagnose_active_windows_document
from swcli.hosts.windows_sweeps import _is_source
from swcli.hosts.windows import _com_value as read
from swcli.hosts.windows_features import extrude_sketch_windows_with_handle
from swcli.hosts.windows_loft_scope import same, objects
from swcli.loft_edit import classify
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.hosts.windows_parts import create_part_windows_with_handle
from swcli.hosts.windows_reference_planes import inventory
from swcli.hosts.windows_sketches import create_circle_sketch_windows_with_handle, _standard_plane


def single_scope(app, doc, data, original, raw):
    body, = objects(doc.GetBodies2(0, False), "rollback solids", 1)
    require(not doc.GetBodies2(1, False) and same(app, original, body), "rollback body changed")
    scope = classify(raw)
    if raw["body_count"]:
        selected, = objects(read(data, "FeatureScopeBodies"), "scope array", 1)
        require(same(app, selected, body) and same(app, selected, original), "wrong scoped solid")
    return scope


def run(mode, app, base, record):
    require(mode in ("profiles", "guides", "repair", "repair-auto") and not read(app, "GetDocuments")
            and read(app, "RevisionNumber") == "33.5.0", "expected exclusive empty host")
    path = Path(base)/"seed.SLDPRT"
    require(path.is_absolute() and not path.exists() and not path.is_symlink(), "new path required")
    created, doc = create_part_windows_with_handle(app=app)
    record(created=created)
    require(created["ok"] and doc is not None, "new part failed")
    try:
        single = mode == "repair-auto"
        stocks = [(5., 0., 30.)] if single else [(5., 0., 30.), (2., 30., 15.)]
        for radius, x, depth in stocks:
            result, feature = create_circle_sketch_windows_with_handle(
                app=app, document=doc, plane="top", radius_mm=radius, center_x_mm=x)
            record(stock_sketch=result)
            require(result["ok"] and feature is not None, "stock sketch failed")
            result, stock = extrude_sketch_windows_with_handle(
                app=app, document=doc, sketch_feature=feature, depth_mm=depth, merge=False)
            record(stock_extrude=result)
            require(result["ok"] and stock is not None, "stock extrusion failed")
        require(len(doc.GetBodies2(0, False)) == len(stocks), "unexpected stock count")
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
        def latest(kind):
            reply = diagnose_active_windows_document(app=app, document=doc, parametric=True)
            require(reply["ok"] and not reply["diagnostics"]["truncated"], "missing sketch frame")
            row = reply["parametric"]["features"][-1]
            require(row["kind"] == kind, "unexpected sketch kind")
            return doc.FeatureByName(row["name"])

        profiles, guides = [], []
        sections = list(zip(planes, (2., 2.2, 2.), (.45, .45, .45)))
        if mode == "profiles":
            sections.append((planes[1], 2.2, .61))
        for plane, x, height in sections:
            require(plane.Select2(False, 0) is True, "plane selection failed")
            sketches.InsertSketch(True)
            try:
                require(read(sketches, "ActiveSketch") is not None, "missing sketch")
                vertices = [(x-.7, -height), (x+.7, -height), (x+.7, height), (x-.7, height)]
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
            profiles.append(latest("ProfileFeature"))
        expressions = ["2.7+0.8*t*(1-t)", "1.3+0.8*t*(1-t)"]
        if mode == "guides":
            expressions.append("2.7+0.8*t*(1-t)+0.6*t*(1-t)*(2*t-1)^2")
        for expr in expressions:
            sketches.Insert3DSketch(True)
            try:
                require(sketches.CreateEquationSpline2(expr, "30*t", "0", "0", "1", False, 0., 0., 0.,
                                                       False, False) is not None, "guide creation failed")
            finally:
                if read(sketches, "ActiveSketch") is not None:
                    sketches.Insert3DSketch(True)
            doc.ClearSelection2(True)
            guides.append(latest("3DProfileFeature"))
        require(doc.ForceRebuild3(False) is True, "stock rebuild failed")
        profiles_used, guides_used = profiles[:3], guides[:2]
        for mark, handles in ((1, profiles_used), (2, guides_used)):
            for i, handle in enumerate(handles):
                require(handle.Select2(mark != 1 or i > 0, mark) is True, "selection failed")
        selection = read(doc, "SelectionManager")
        require(selection.GetSelectedObjectCount2(-1) == 5 and all(
            selection.GetSelectedObjectCount2(mark) == len(handles)
            and all(_is_source(app, selection.GetSelectedObject6(i, mark), h)
                    for i, h in enumerate(handles, 1))
            for mark, handles in ((1, profiles_used), (2, guides_used))), "wrong selection")
        cut = manager.InsertCutBlend(False, True, False, 1., 0, 0, False, 0., 0., 0, True, True)
        record(cut_returned=cut is not None)
        require(cut is not None and read(cut, "GetTypeName2") == "BlendCut", "cut failed")
        doc.ClearSelection2(True)
        require(doc.ForceRebuild3(False) is True, "cut rebuild failed")
        def observe(stage):
            if single:
                original, = objects(doc.GetBodies2(0, False), "tree solids", 1)
                passive = {}
                _read_scope(read(cut, "GetDefinition"), passive)
                record(stage=stage, passive=passive)
            data = read(cut, "GetDefinition")
            require(data.AccessSelections(doc, _null_dispatch()) is True, "access failed")
            commit = False
            try:
                source_order = _sources(app, data, profiles_used, guides_used)
                raw = {}
                _read_scope(data, raw)
                record(stage=stage, scope=raw, source_order=source_order)
                require(source_order == ([0, 1, 2], [0, 1]), "wrong loft sources")
                scope = single_scope(app, doc, data, original, raw) if single else classify(raw)
                require(single or scope == "explicit", "unexpected scope")
                # Preserve a naturally empty scope. Never drop a reference to induce failure.
                if stage == "initial" and (mode == "repair" or single and scope in ("explicit", "automatic")):
                    data.FeatureScope = False
                    commit = True
                    require(cut.ModifyDefinition(data, doc, _null_dispatch()) is True, "disable scope failed")
                    record(disabled=True)
                return commit, scope
            finally:
                if not commit:
                    primary = sys.exc_info()[1]
                    try:
                        read(data, "ReleaseSelectionAccess")
                        record(stage=stage, released=True)
                    except Exception as exc:
                        record(release_error=str(exc))
                        if primary is None:
                            raise

        commit, initial = observe("initial")
        if commit:
            require(doc.ForceRebuild3(False) is True, "disabled scope rebuild failed")
        if single:
            _, start = observe("seed")
            require(start == ("disabled" if commit else initial) and start in ("disabled", "empty"),
                    "unverified single-body starting scope")
            health = diagnose_active_windows_document(app=app, document=doc, parametric=True)
            record(seed_health=health)
            require(health["ok"] and health["diagnostics"]["healthy"] and not health["diagnostics"]["truncated"]
                    and health["needs_rebuild"] == 0 and health["parametric"]["scope"] == "tree_end"
                    and not doc.GetBodies2(1, False), "unhealthy single-body seed")
        require(len(doc.GetBodies2(0, False)) == len(stocks), "wrong body count")
        saved = save_as_native_windows(str(path), document=doc)
        record(saved=saved)
        require(saved["ok"] and saved["save_errors"] == saved["save_warnings"] == 0
                and read(doc, "GetSaveFlag") is False, "fixture save failed")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        manifest = dict(mode=mode, sha256=digest, cut=read(cut, "Name"),
                        profiles=[read(p, "Name") for p in profiles], guides=[read(g, "Name") for g in guides])
        if single:
            manifest["starting_scope"] = start
        record(output=str(path), fixture=manifest)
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
    with (path.parent/"seed.json").open("x", encoding="utf-8") as fp:
        json.dump(manifest, fp, ensure_ascii=False)
    return digest
