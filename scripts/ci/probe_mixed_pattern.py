"""Private experiment on one supervised copy. No SDK operation is enabled here."""
import hashlib
import math
from pathlib import Path

from swcli.hosts import windows_radial_pattern as radial
from swcli.hosts import windows_simple_holes as simple
from swcli.hosts.windows import _com_value as get
from swcli.hosts.windows_feature_inspection import _state, _types
from swcli.hosts.windows_full_circle import _count, _match
from swcli.radial_pattern import compare, require

# Local labels for the internal geometry helper. Never used for object resolution.
VALUES = dict(total_instances=7, geometry_pattern=True, axis_id="outer",
              seed_ids=["cut1", "cut2", "simple"])
CENTERS = ((13, 4, 1), (-2, 21, 1.5), (7, -4, 3))


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def expected(count):
    """Independent XY polar computation, without using the host rotation planner."""
    points = []
    for x, y, radius in CENTERS:
        r = math.hypot(x-2, y-1)
        for index in range(count):
            angle = math.atan2(y-1, x-2) + math.tau*index/count
            points.append(dict(center_mm=[2+r*math.cos(angle), 1+r*math.sin(angle), 0], radius_mm=radius))
    return points


def check_geometry(facts, volume, repeated):
    count = 7 if repeated else 1
    require(all(math.dist(facts[k], [2, 1, 0]) < 1e-5 for k in ("axis_mm", "disk_mm"))
            and math.dist(facts["normal"], [0, 0, 1]) < 1e-8
            and abs(facts["radius_mm"]-30) < 1e-5 and abs(facts["depth_mm"]-6) < 1e-5,
            "unexpected stock or axis")
    compare(facts["seeds"][:2], expected(1)[:2])
    compare(facts["seeds"][2:], expected(1)[2:])
    compare(facts["holes"], expected(count))
    require(abs(volume - math.pi*(900-count*(1+2.25+9))*6) < 1e-4, "wrong mixed volume")


def _features(app, doc, repeated):
    tree = [(f, _types(f)[1]) for f in radial._list_features(app, doc)]
    cuts = [f for f, kind in tree if kind == "Cut"]
    holes = [f for f, kind in tree if kind == "SketchHole"]
    patterns = [f for f, kind in tree if kind == "CirPattern"]
    require(len(cuts) == 2 and len(holes) == 1 and len(patterns) == int(repeated), "unexpected mixed tree")
    hole, = holes
    require(_types(hole)[0] == "SketchHole", "expected genuine SketchHole")
    pattern = patterns[0] if repeated else None
    radial._sources(app, doc, cuts, None, pattern)
    controls = radial._controls(app, doc, hole)
    require(not any(controls[key] for key in ("suppressed", "frozen", "rolled_back", "equation_count",
                                             "has_design_table", "view_only")), "protected SketchHole")
    return [*cuts, hole], pattern


def _scope(app, doc, hole, record):
    receipt = dict(native_evidence={}, cleanup_errors=[], mutation={})
    initial = simple._guard(app, doc, write=False)

    def checkpoint(state):
        require(initial == state, "scope state drift")

    try:
        state = simple._access_scope(app, doc, hole, simple.single_body(doc), receipt, checkpoint=checkpoint)
        require(state is not None, "expected explicit single-body scope access")
        data = simple.read_definition(app, doc, hole, receipt["native_evidence"], verified_scope=True)
        require(data["scope_mode"] == "explicit-single-body" and data["scope_body_count"] == 1
                and simple._guard(app, doc, write=False) == state, "scope check expired")
        receipt["definition"] = data
    finally:
        record(simple_scope=receipt)


def _axis(app, doc):
    observed, handles = radial.observe_part_faces_with_handles(app, doc)
    require(observed["ok"], observed.get("error", {}).get("message", "face observation failed"))
    outer, = [h for row, h in zip(observed["faces"], handles) if row["surface_kind"] == "cylinder"
              and abs(row["surface_geometry"]["cylinder"]["radius_mm"]-30) < 1e-5]
    return outer


def _experiment(app, doc, path, reading, receipt, record):
    initial = simple._guard(app, doc, write=False)
    selection = get(doc, "SelectionManager")
    require(not initial["modified"] and initial["read_only"] is reading and Path(initial["path"]) == path,
            "wrong opening state")
    record(initial=initial, diagnostic=radial._healthy(doc))
    seeds, pattern = _features(app, doc, reading)
    record(seed_types=[_types(f) for f in seeds], seed_names=[get(f, "Name") for f in seeds])
    _scope(app, doc, seeds[2], record)
    ready = simple._guard(app, doc, write=False)
    require(dict(ready, update_stamp=initial["update_stamp"]) == initial, "hole scope changed input")
    stable = _state(app, doc)[0]

    def guard(strict):
        state, edit, active = _state(app, doc)
        _match(app, active, doc, "mixed target")
        require(edit is None and get(app, "GetDocumentCount") == 1 and get(app, "Visible") is False
                and Path(get(doc, "GetPathName")) == path and state["configuration"] == initial["configuration"]
                and get(doc, "IsOpenedReadOnly") is reading and get(doc, "IsOpenedViewOnly") is False
                and radial._running_command(app)["ui_active"] is False, "mixed target changed")
        require(not strict or state == stable, "stamp or save state changed")
        require(not reading or not state["modified"], "read-only copy dirtied")
        return state

    axis = _axis(app, doc)
    before_volume = radial._volume(doc)
    before = radial._disk(app, doc, VALUES, seeds, [], axis.face, axis, before_volume, complete=reading, original=True)
    check_geometry(before, before_volume, reading)
    record(before=before, before_volume_mm3=before_volume)
    settings = dict(radial._settings(False, 360, 7), EqualSpacing=True, GeometryPattern=True)
    guard(True)
    require(_count(selection) == 0, "selection appeared")
    if not reading:
        record(create_entered=True, settings=settings)
        pattern = radial._create(app, doc, selection, axis.face, True, seeds, settings, receipt, guard)
        record(create_returned=True, feature=get(pattern, "Name"))
    guard(reading)
    require(_count(selection) == 0, "pattern selection was not restored")
    radial._definition(app, doc, pattern, axis.reference, seeds, settings, receipt, True)
    record(pattern_definition_verified=True, settings=settings)
    current = guard(False)
    require(_count(selection) == 0 and not receipt["cleanup_errors"], "definition cleanup failed")
    if not reading:
        require(current["modified"] and current["update_stamp"] != stable["update_stamp"], "write not observed")
        _scope(app, doc, seeds[2], record)
        current = guard(False)
    live, last = _features(app, doc, True)
    for a, b in zip(seeds, live):
        _match(app, a, b, "mixed seed")
    _match(app, pattern, last, "mixed pattern")
    resolved = radial.resolve_verified_reference(get(doc, "Extension"), axis.reference)
    volume = radial._volume(doc)
    after = radial._disk(app, doc, VALUES, seeds, [], resolved, axis, volume, complete=True)
    check_geometry(after, volume, True)
    radial._unchanged(before, after)
    record(after=after, after_volume_mm3=volume, diagnostic=radial._healthy(doc))
    require(guard(False) == current and _count(selection) == 0, "state changed during final checks")
    return dict(after=after, volume_mm3=volume, update_stamp=current["update_stamp"],
                pattern_name=get(pattern, "Name"), seed_types=[_types(f)[1] for f in seeds])


def run(app, mode, path, record):
    """Caller must authenticate the private input copy and own the hidden CAD process."""
    import pythoncom
    from win32com.client import VARIANT

    def status_pair():
        return [VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, -1) for _ in range(2)]

    path = Path(path)
    require(mode in ("write", "read") and path.is_absolute() and path.is_file()
            and path.resolve() == path and not path.is_symlink() and path.suffix.lower() == ".sldprt"
            and path.stat().st_nlink == 1, "isolated part copy required")
    require(get(app, "Visible") is False and get(app, "GetDocumentCount") == 0
            and get(app, "RevisionNumber") == "33.5.0", "empty hidden SW 33.5.0 required")
    original = _digest(path)
    reading = mode == "read"
    record(input_sha256=original, read_only=reading)
    errors, warnings = status_pair()
    doc = app.OpenDoc6(str(path), 1, 3 if reading else 1, "", errors, warnings)
    record(opened=doc is not None, errors=errors.value, warnings=warnings.value)
    require(doc is not None and errors.value == warnings.value == 0, "opening failed")
    receipt = dict(action="private.mixed-pattern", mutation=dict.fromkeys(radial.FLAGS, False), cleanup_errors=[])
    try:
        result = _experiment(app, doc, path, reading, receipt, record)
    finally:
        record(pattern_attempt=receipt)
    require(_digest(path) == original, "disk input changed")
    if not reading:
        errors, warnings = status_pair()
        state = simple._guard(app, doc, write=False)
        _match(app, get(app, "ActiveDoc"), doc, "mixed save target")
        require(not state["read_only"] and state["modified"] and state["update_stamp"] == result["update_stamp"]
                and Path(state["path"]) == path, "save target changed")
        record(save_attempted=True)
        ok = doc.Save3(1, errors, warnings)
        record(api_saved=ok, errors=errors.value, warnings=warnings.value)
        require(ok is True and errors.value == warnings.value == 0, "save failed")
    state = simple._guard(app, doc, write=False)
    saved = _digest(path)
    require(not state["modified"] and state["read_only"] is reading and Path(state["path"]) == path
            and (saved == original) is reading, "saved or read-only state mismatch")
    _match(app, get(app, "ActiveDoc"), doc, "mixed close target")
    app.CloseDoc(get(doc, "GetTitle"))
    require(get(app, "GetDocumentCount") == 0 and _digest(path) == saved, "close or file drift")
    record(proof=dict(result, sha256=saved, private_only=True, read_only=reading))
