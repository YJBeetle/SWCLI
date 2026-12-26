"""Build two annotation-free drawings from the synthetic SDK seed. No preferences touched."""
import hashlib
import json
import math
from pathlib import Path

from swcli.hosts.drawing_geometry import require
from swcli.hosts.windows_drawings import _get, _observe, _source, create_drawing_windows_with_handle
from swcli.hosts.windows_feature_inspection import _same
from swcli.hosts.windows_drawing_view import _put
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.hosts.windows_open_modes import open_explicit_document
from swcli.hosts.windows_drawing_dimension import projection_context


def digest(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1, "ordinary isolated file required")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(mode, app, base, record):
    require(mode == "views" and _get(app, "GetDocumentCount") == 0, "fresh fixture instance required")
    path = base / "anchor130.SLDPRT"
    seed = json.loads((base / "seed130.json").read_text(encoding="utf-8"))
    require(digest(path) == seed["part"], "seed changed")
    observed = {}
    part = open_explicit_document(app, path, 1, "resolved", {}, True, None, observed)
    record(opened=observed)
    source = _source(part)
    title = _get(part, "GetTitle")
    require(observed["open_mode"]["actual"] == "resolved"
            and not observed["api_errors"] and not observed["api_warnings"]
            and _get(part, "IsOpenedReadOnly") is True and source["modified"] is False
            and Path(source["path"]).resolve() == path.resolve(), "unexpected seed state")
    names = _get(part, "GetModelViewNames")
    name, = [n for n in names if n in ("*前视", "*Front")]
    folder = Path(_get(app, "GetExecutablePath"))
    template = (folder.parent if folder.suffix.lower() == ".exe" else folder) / "data/templates/gb.drwdot"
    created, drawing = create_drawing_windows_with_handle(app=app, template=template, projection="third-angle")
    record(template=created, orientation=name)
    require(created["ok"], "blank drawing creation failed")
    view = drawing.CreateDrawViewFromModelView3(str(path), name, .142, .131, 0.)
    require(view is not None, "front insertion failed")
    drawing.ClearSelection2(True)
    frames = {}
    for label in ("initial", "moved"):
        if label == "moved":
            x, y = frames["initial"]["position"]
            _put(view, (x+.007, y-.004))
        require(_get(drawing, "EditRebuild3") is True, "drawing rebuild failed")
        out = base / (label + "130.SLDDRW")
        result = save_as_native_windows(str(out), document=drawing)
        record(label=label, save=result)
        require(result["ok"] and result["api_saved"] and not result["save_warnings"]
                and not result["document"]["modified"], "drawing save failed")
        data = {}
        current, = _observe(drawing, data)
        row, = data["views"]
        require(_same(app, view, current) and _same(app, current, view)
                and _same(app, _get(current, "ReferencedDocument"), part)
                and _source(part) == source, "wrong drawing binding")
        view = current
        points, prompt = projection_context(app, view, [[-.009, -.004, .004], [.009, -.004, .004]])
        frames[label] = dict(position=row["position"], sheet=data["sheet"]["name"], view=row["name"],
                             configuration=row["configuration"], points=points, sha=digest(out), prompt=prompt)
        record(frame=frames[label])
    for key in ("position", "points"):
        first, last = frames["initial"][key], frames["moved"][key]
        pairs = [(first, last)] if key == "position" else list(zip(first, last))
        for a, b in pairs:
            require(math.dist([b[0]-a[0], b[1]-a[1]], [.007, -.004]) < 1e-8, "view shift differs")
    app.CloseDoc(_get(drawing, "GetTitle"))
    if _get(app, "GetDocumentCount") == 1:
        require(_same(app, _get(app, "ActiveDoc"), part), "foreign remaining document")
        app.CloseDoc(title)
    require(_get(app, "GetDocumentCount") == 0 and digest(path) == seed["part"]
            and all(digest(base/(k+"130.SLDDRW")) == f["sha"] for k, f in frames.items()), "close changed files")
    with (base/"views130.json").open("x", encoding="utf-8") as stream:
        json.dump(dict(part=seed["part"], frames=frames), stream)
    record(views=frames)
