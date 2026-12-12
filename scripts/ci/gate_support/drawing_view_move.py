"""One generated right-view move, guarded by the earlier independent reader."""
from copy import deepcopy
import hashlib
import importlib.util
import math
import os
from pathlib import Path

from gate_support.drawing_view_preflight import _snapshot, preflight, single_layout
from swcli.hosts.drawing_geometry import require, standard_layout
from swcli.hosts.native_trace import native_call
from swcli.hosts.windows import _dispatch
from swcli.hosts.windows_drawing_sheets import _check_navigation, _names
from swcli.hosts.windows_drawings import _empty_target, _get, _healthy, _observe, _source
from swcli.hosts.windows_feature_inspection import _same
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.hosts.windows_open_modes import open_explicit_document

PART = "drilled-plate.SLDPRT"
DRAWING = "drilled-plate.SLDDRW"
MOVED = "drilled-plate-right-1mm.SLDDRW"
SHIFT = .001


def digest(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1
            and path.stat().st_size >= 512, "invalid synthetic file")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def generate_single(app, drawing, part):
    """Insert one right view directly, without creating or detaching any projection."""
    source = _source(part)
    frame = {"source": source}
    require(source["type"] == 1 and not source["modified"] and source["needs_rebuild"] == 0
            and source["configuration"] and _get(_get(part, "SketchManager"), "ActiveSketch") is None
            and _same(app, _get(app, "ActiveDoc"), drawing), "unexpected source or inactive drawing")
    _empty_target(drawing, frame)
    _healthy(part)
    created = native_call("view-fixture", "CreateDrawViewFromModelView3",
                          lambda: drawing.CreateDrawViewFromModelView3(
                              source["path"], "*Right", .1485, .125, 0.))
    require(created is not None and _get(drawing, "EditRebuild3") is True, "single view creation failed")
    handles = _observe(drawing, frame)
    single_layout(frame)
    row = frame["views"][0]
    require(_same(app, handles[0], created) and _same(app, part, _get(created, "ReferencedDocument"))
            and row["configuration"] == source["configuration"]
            and Path(row["path"]).resolve() == Path(source["path"]).resolve()
            and _source(part) == source, "generated view or source changed")
    kind = _get(created, "Type")
    require(type(kind) is int and kind in (6, 7)
            and _get(created, "GetBaseView") is None and _get(created, "PositionLocked") is False,
            "unexpected base or lock")
    _zero(_get(created, "GetAlignment"), "view alignment")
    _zero(native_call("view-fixture", "GetDependentViewCount", lambda: created.GetDependentViewCount(True, 0)),
          "view dependencies")
    obstacles(drawing, _get(drawing, "GetCurrentSheet"), handles, single=True)
    frame["diagnostics"] = _healthy(drawing)
    row["role"] = "right"
    frame["ok"] = True
    return frame


def plan(frame, *, single=False):
    """Require the original controls, plus clearance over the swept rectangle."""
    rows = frame["views"]
    if single:
        single_layout(frame)
        require(rows[0]["role"] == "right", "unexpected single role")
    else:
        standard_layout(frame, "third-angle")
        require(len(rows) == 3 and {r["role"] for r in rows} == {"front", "right", "top"}, "unexpected roles")
    targets = []
    for row in rows:
        key = dict(sheet=frame["sheet"]["name"], view=row["name"])
        x, y = row["position"]
        targets.extend([preflight(frame, **key, position_m=[x + SHIFT, y]),
                        preflight(frame, **key, ratio=[row["scale"][0] * .9, row["scale"][1]])])
    for target in targets[::2]:
        require(not target["blocked_by"], f"blocked {target['view']}: {target['blocked_by']}")
    i, = [i for i, v in enumerate(rows) if v["role"] == "right"]
    row, move = rows[i], targets[2*i]
    width, height = frame["sheet"]["properties"][5:7]
    require(math.isclose(width, .297) and math.isclose(height, .210), "expected A4 landscape")
    left, bottom, _, top = row["outline"]
    right = move["estimated_outline_m"][2]
    require(.010 < left < right < width - .010 and .055 < bottom < top < height - .010,
            "swept outline enters sheet margin or reserved title strip")
    for other in rows:
        if other is row:
            continue
        a, b, c, d = other["outline"]
        require(right + .002 < a or c + .002 < left or top + .002 < b or d + .002 < bottom,
                "insufficient swept clearance")
    return targets, i


def _zero(count, label):
    require(type(count) is int and count == 0, f"occupied or unknown {label}")


def obstacles(drawing, sheet, handles, *, single=False):
    # No assumptions about embedded formats or annotation bounding boxes.
    if single:
        require(_get(sheet, "GetProperties2")[1] == 13, "native template type changed")
    allowed = ("", "*.drt") if single else ("",)
    require(_get(sheet, "TitleBlock") is None and _get(sheet, "GetTemplateName") in allowed,
            "title block or sheet format present")
    extension = _get(drawing, "Extension")
    _zero(native_call("view-move", "GetOLEObjectCount", lambda: extension.GetOLEObjectCount(0)), "OLE count")
    pseudo = _get(drawing, "GetFirstView")
    require(_get(pseudo, "Type") == 1, "expected sheet pseudo-view")
    for view in (pseudo, *handles):
        for key in ("GetAnnotationCount", "GetTableAnnotationCount", "GetSketchPictureCount"):
            _zero(_get(view, key), key)
    for sketch in (_get(pseudo, "GetSketch"), _get(sheet, "GetTemplateSketch")):
        if sketch is not None:
            _zero(_get(sketch, "GetSketchBlockInstanceCount"), "sketch blocks")
            _zero(_get(sketch, "GetSketchPictureCount"), "sketch pictures")
            segments = _get(sketch, "GetSketchSegments")
            require(segments is None or (isinstance(segments, (list, tuple)) and not segments),
                    "unknown sheet or format geometry")


def _context(app, drawing, part, path, sheet, source, *, read_only, dirty):
    require(_same(app, drawing, _get(app, "ActiveDoc")) and _get(app, "GetDocumentCount") == 2
            and _get(drawing, "GetType") == 3 and Path(_get(drawing, "GetPathName")).resolve() == path
            and _get(drawing, "IsOpenedReadOnly") is read_only and _get(drawing, "GetSaveFlag") is dirty
            and _get(drawing, "IsOpenedViewOnly") is False and _get(drawing, "IsDetailingMode") is False,
            "drawing identity or state changed")
    require(_get(part, "IsOpenedReadOnly") is True and _get(part, "IsOpenedViewOnly") is False
            and _source(part) == source, "referenced part changed")
    require(_same(app, sheet, _get(drawing, "GetCurrentSheet"))
            and _names(drawing) == (_get(sheet, "GetName"),), "sheet changed")
    _zero(_get(_get(drawing, "Extension"), "NeedsRebuild2"), "drawing rebuild status")
    _check_navigation(app, drawing)
    stamp = _get(drawing, "GetUpdateStamp")
    require(type(stamp) is int and stamp >= 0, "invalid stamp")
    return stamp


def verify_frame(original, actual, index, moved):
    expected = deepcopy(original)
    if moved:
        target = expected["views"][index]
        observed = actual["views"][index]
        for field, x in (("position", 0), ("transform", 9)):
            delta = observed[field][x] - target[field][x]
            require(abs(delta - SHIFT) <= 1e-8, f"unexpected {field} x increment")
        target["position"][0] += SHIFT
        target["outline"][0] += SHIFT
        target["outline"][2] += SHIFT
        target["transform"][9] += SHIFT
    require(actual["sheet"] == expected["sheet"] and len(actual["views"]) == len(expected["views"]), "sheet or view count differs")
    for prior, row in zip(expected["views"], actual["views"]):
        for key in ("position", "outline", "transform"):
            values = prior.pop(key)
            require(len(values) == len(row[key]) and all(abs(a-b) <= 1e-8 for a, b in zip(values, row[key])),
                    f"unexpected {key} for {row['name']}")
        require(all(type(prior[k]) is type(row[k]) for k in ("use_sheet_scale", "use_parent_scale"))
                and prior == {k: v for k, v in row.items() if k not in ("position", "outline", "transform")},
                "view identity, constraints, reference or scale changed")


def _put(view, position):
    import pythoncom
    from win32com.client import VARIANT

    coordinates = VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, tuple(position))
    dispatch = view._oleobj_
    member = dispatch.GetIDsOfNames("Position")
    dispatch.Invoke(member, 0, pythoncom.DISPATCH_PROPERTYPUT, False, coordinates)


def execute(app, drawing, part, path, generated, proof, note, *, reopen, check_files):
    """Single STA. Never retry a put or save, even on an ambiguous COM return."""
    require(path.name == (MOVED if reopen else DRAWING), "unexpected trial file")
    original = proof["snapshot"]
    targets, index = plan(original, single=True)
    require(proof["targets"] == targets and proof["off_sheet_rejections"] == len(original["views"])
            and proof["write_authorized"] is False, "read-only preflight differs")
    source = _source(part)
    require(source["type"] == 1 and source["modified"] is False and source["needs_rebuild"] == 0
            and Path(source["path"]).resolve() == path.parent / PART, "invalid open plate")
    sheet = _get(drawing, "GetCurrentSheet")
    context = dict(source=source, tabs=proof["context"]["tabs"])
    initial = _context(app, drawing, part, path, sheet, source, read_only=reopen, dirty=False)
    before = None
    for _ in range(2):
        frame, handles = _snapshot(app, drawing, part, context, generated, note, single=True)
        verify_frame(original, frame, index, moved=reopen)
        obstacles(drawing, sheet, handles, single=True)
        if before is not None:
            require(all(_same(app, a, b) for a, b in zip(before, handles)), "view handle changed")
        before = handles
        check_files()
        require(_context(app, drawing, part, path, sheet, source, read_only=reopen, dirty=False) == initial,
                "stale drawing stamp")
    if reopen:
        note("moved-read-only", frame=frame, stamp=initial)
        return
    target = targets[2*index]
    note("position-put-intent", target=target, original_stamp=initial)
    native_call("view-move", "Position.put", lambda: _put(handles[index], target["position_m"]))
    note("position-put-return")
    require(_get(drawing, "EditRebuild3") is True, "rebuild after move failed")
    stamp = _context(app, drawing, part, path, sheet, source, read_only=False, dirty=True)
    frame, after = _snapshot(app, drawing, part, context, generated, note, single=True)
    require(all(_same(app, a, b) for a, b in zip(handles, after)), "view handle changed after move")
    verify_frame(original, frame, index, moved=True)
    obstacles(drawing, sheet, after, single=True)
    check_files()
    require(_context(app, drawing, part, path, sheet, source, read_only=False, dirty=True) == stamp,
            "post-move stamp drift")
    output = path.parent / MOVED
    note("moved-save-intent", frame=frame, stamp=stamp)
    saved = save_as_native_windows(str(output), document=drawing)
    note("moved-save-return", receipt=saved)
    require(saved.get("ok") is True and saved["api_saved"] is True
            and saved["save_warnings"] == saved["save_errors"] == 0, "new drawing save failed")
    _context(app, drawing, part, output, sheet, source, read_only=False, dirty=False)
    note("moved-artifact", sha256=digest(output))


def prior(evidence, fixtures, hashes, *, single=False):
    spec = importlib.util.spec_from_file_location(
        "plate_audit", Path(__file__).resolve().parents[1] / "audit-drawing-view.py")
    audit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(audit)
    matrix = audit.read(evidence / "matrix.json")
    scope = "generated-single-view-move-trial" if single else "generated-drawing-view-move-trial"
    audit.expect(matrix, scope=scope, source_commit=os.environ["GITHUB_SHA"],
                 runner_arch="X64")
    generated, observed = [audit.phase(evidence, tag, matrix["cases"][tag], hashes, single=single)
                           for tag in ("generate", "view-reader")]
    require(matrix["cases"]["generate"]["cad_identity"] != matrix["cases"]["view-reader"]["cad_identity"],
            "missing independent reader")
    for event, filename in (("save-part", PART), ("save-drawing", DRAWING)):
        receipt, = [r["result"] for r in generated if r["event"] == event]
        audit.expect(receipt, ok=True, api_saved=True, save_attempted=True, save_errors=0, save_warnings=0)
        require(Path(receipt["output"]).resolve() == fixtures / filename, "wrong generated path")
    label = "single-right-view" if single else "three-standard-views"
    creation, = [r["result"] for r in generated if r["event"] == label]
    audit.expect(creation, ok=True)
    proof, = [r for r in observed if r["event"] == "view-preflight"]
    reviewed = audit.frames(creation, observed, single=single)
    targets, _ = plan(proof["snapshot"], single=single)
    require(reviewed == targets, "preflight replay differs")
    return creation, proof


def run(args, app, note, hashes):
    fixtures, evidence = args.fixtures, args.output.parent
    require(fixtures.resolve() == fixtures and not fixtures.is_symlink(), "unexpected fixture location")
    single = args.view_single_move
    generated, proof = prior(evidence, fixtures, hashes, single=single)
    require(single, "three-view refusal control never authorizes a move")
    reopen = args.case == "view-reopen"
    saved = fixtures / MOVED
    if reopen:
        import json
        previous = json.loads((evidence / "view-move" / "worker.json").read_bytes())
        require(previous["success"] is True, "move phase failed")
        moved, = [r["sha256"] for r in previous["events"] if r["event"] == "moved-artifact"]
    else:
        require(args.case == "view-move", "wrong phase")
        # Exclusive intent prevents re-entry even after a native exception.
        (evidence / "view-move.once").touch(exist_ok=False)

    def verify():
        require(hashes == {k: digest(fixtures / k) for k in (PART, DRAWING)}, "original bytes changed")
        if reopen:
            require(digest(saved) == moved, "moved drawing bytes changed")
        else:
            require(not saved.exists() and not saved.is_symlink(), "output exists")

    def opened(path, kind, readonly):
        receipt = {}
        document = open_explicit_document(app, path, kind, "resolved", {}, readonly, None, receipt)
        note("move-open", file=path.name, receipt=receipt)
        mode = receipt["open_mode"]
        require(document is not None and receipt["api_errors"] == 0 and mode["actual"] == "resolved"
                and mode["actual_read_only"] is readonly and mode["view_only"] is False
                and Path(_get(document, "GetPathName")).resolve() == path, "unexpected fixture open")
        return document

    verify()
    path = saved if reopen else fixtures / DRAWING
    part = opened(fixtures / PART, 1, True)
    drawing = opened(path, 3, reopen)
    execute(app, drawing, part, path, generated, proof, note, reopen=reopen, check_files=verify)
    if reopen:
        verify()
        note("moved-artifact", sha256=moved)


def close_targets(app, directory):
    owned = {directory / name for name in (PART, DRAWING, MOVED)}
    targets = []
    for raw in _get(app, "GetDocuments") or ():
        document = _dispatch(raw)
        path = Path(_get(document, "GetPathName")).resolve()
        require(path in owned, "unowned document")
        targets.append((path.name, _get(document, "GetTitle")))
    return sorted(targets, key=lambda pair: pair[0] == PART)
