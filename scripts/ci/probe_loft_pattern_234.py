"""Private downstream pattern check on an isolated four-guide loft cut copy.

The caller authenticates each handoff and owns the empty hidden CAD process.
Only seed creates a feature. A separate public SDK writer changes the guides.
"""
import hashlib
import math
from pathlib import Path

from swcli.hosts import windows_radial_pattern as radial
from swcli.hosts import windows_simple_holes as simple
from swcli.hosts.windows import _com_value as get
from swcli.hosts.windows_entity_geometry import _numbers
from swcli.hosts.windows_feature_inspection import _state, _types
from swcli.hosts.windows_full_circle import _count, _match
from swcli.hosts.windows_loft_scope import objects
from swcli.hosts.windows_quartic_guide import _nearest
from swcli.radial_pattern import require

FOUR_GUIDE_PART = "8c8d77bf7a621479afdf2bc0e5546c94f0312906c10941b2fb49c83e2fbb9b3e"


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _features(app, doc, repeated):
    features = [(f, _types(f)[1]) for f in radial._list_features(app, doc)]
    cut, = [f for f, kind in features if kind == "BlendCut"]
    patterns = [f for f, kind in features if kind == "CirPattern"]
    require(len(patterns) == int(repeated), "unexpected circular pattern count")
    for item in [cut, *patterns]:
        flags = radial._controls(app, doc, item)
        require(not any(flags[k] for k in ("suppressed", "frozen", "rolled_back", "equation_count",
                                           "has_design_table", "view_only")), "protected input feature")
    return cut, patterns[0] if repeated else None


def _samples(faces, instances):
    # All four wall midpoints in the known middle section. Also probe
    # the centre of each expected opening as a negative control.
    rows, indices = [], set()
    for i in range(instances):
        def point(x, z):
            for _ in range(i):
                x, z = -z, x
            return (x/1000, .015, z/1000)
        clearance = _nearest(faces, point(2.2, 0))[0]*1000
        require(clearance > .3, "expected opening is obstructed")
        for x, z in ((1.5, 0), (2.9, 0), (2.2, -.45), (2.2, .45)):
            expected = point(x, z)
            error, index, actual = _nearest(faces, expected)
            require(error*1000 < .01 and index not in indices, "missing, shifted or duplicated instance wall")
            indices.add(index)
            rows.append(dict(instance=i, expected_m=expected, nearest_m=actual, error_mm=error*1000,
                             face=index, opening_distance_mm=clearance))
    return rows


def _geometry(app, doc, instances):
    require(not radial._sequence(doc.GetBodies2(1, False), "sheets")
            and len(radial._sequence(doc.GetBodies2(-1, False), "all bodies")) == 2, "foreign bodies")
    solids = objects(doc.GetBodies2(0, False), "solids", 2)
    require(not radial._pair(app, *solids), "duplicated body")
    parts = {}
    for body in solids:
        count = get(body, "GetFaceCount")
        require(type(count) is int and count in (3, 3+4*instances), "unexpected body face count")
        faces = objects(get(body, "GetFaces"), "body faces", count)
        for i, face in enumerate(faces):
            _match(app, get(face, "GetBody"), body, "face owner")
            require(not any(radial._pair(app, face, prior) for prior in faces[:i]), "duplicate face")
        mass = _numbers(body.GetMassProperties(1.), 12, "mass properties")
        require(count not in parts, "ambiguous body census")
        parts[count] = (faces, mass)
    _, control = parts[3]
    faces, target = parts[3+4*instances]
    require(abs(target[3]*1e9-(750*math.pi-instances*37.8)) < .01, "unexpected target volume")
    require(abs(control[3]*1e9-60*math.pi) < 1e-5 and abs(control[4]*1e6-68*math.pi) < 1e-5
            and math.dist(control[:3], (.03, .0075, 0)) < 1e-8, "control solid changed")
    cylinders = []
    for face in faces:
        surface = get(face, "GetSurface")
        if get(surface, "IsCylinder") is True:
            x, _, z, dx, dy, dz, radius = _numbers(get(surface, "CylinderParams"), 7, "axis")
            require(max(abs(x), abs(z), abs(dx), abs(abs(dy)-1), abs(dz), abs(radius-.005)) < 1e-8,
                    "wrong outer cylinder")
            cylinders.append(face)
    axis, = cylinders
    return axis, dict(target_mm3=target[3]*1e9, control_mm3=control[3]*1e9,
                      control_mm2=control[4]*1e6, samples=_samples(faces, instances))


def _experiment(app, doc, path, reading, receipt, record):
    initial = simple._guard(app, doc, write=False)
    selection = get(doc, "SelectionManager")
    require(not initial["modified"] and initial["read_only"] is reading and Path(initial["path"]) == path,
            "wrong opening state")
    record(initial=initial, diagnostic=radial._healthy(doc))
    cut, pattern = _features(app, doc, reading)
    stable = _state(app, doc)[0]

    def guard(strict):
        state, edit, active = _state(app, doc)
        _match(app, active, doc, "loft target")
        require(edit is None and get(app, "GetDocumentCount") == 1 and get(app, "Visible") is False
                and Path(get(doc, "GetPathName")) == path and state["configuration"] == initial["configuration"]
                and get(doc, "IsOpenedReadOnly") is reading and get(doc, "IsOpenedViewOnly") is False
                and radial._running_command(app)["ui_active"] is False, "loft target changed")
        require(not strict or state == stable, "stamp or save state changed")
        require(not reading or not state["modified"], "read-only copy dirtied")
        return state

    axis, before = _geometry(app, doc, 4 if reading else 1)
    reference = radial.capture_verified_reference(app, get(doc, "Extension"), axis)
    settings = dict(radial._settings(False, 360, 4), EqualSpacing=True, GeometryPattern=True)
    record(before=before, settings=settings)
    guard(True)
    require(_count(selection) == 0, "selection appeared")
    if not reading:
        pattern = radial._create(app, doc, selection, axis, True, [cut], settings, receipt, guard)
    guard(reading)
    require(_count(selection) == 0, "pattern selection was not restored")
    radial._definition(app, doc, pattern, reference, [cut], settings, receipt, True)
    record(pattern_definition_verified=True, settings=settings)
    current = guard(False)
    require(_count(selection) == 0 and not receipt["cleanup_errors"], "definition cleanup failed")
    if not reading:
        require(current["modified"] and current["update_stamp"] != stable["update_stamp"], "write not observed")
    last, repeated = _features(app, doc, True)
    _match(app, last, cut, "loft seed")
    _match(app, repeated, pattern, "loft pattern")
    axis, after = _geometry(app, doc, 4)
    _match(app, radial.resolve_verified_reference(get(doc, "Extension"), reference), axis, "outer face")
    record(after=after, diagnostic=radial._healthy(doc))
    require(guard(False) == current and _count(selection) == 0, "state changed during final checks")
    return dict(update_stamp=current["update_stamp"], pattern_name=get(pattern, "Name"), seed_name=get(cut, "Name"))


def run(mode, app, folder, record):
    """Caller must authenticate the private input copy and own the hidden CAD process."""
    import pythoncom
    from win32com.client import VARIANT

    def status_pair():
        return [VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, -1) for _ in range(2)]

    path = Path(folder) / "cut.SLDPRT"
    require(mode in ("seed", "read") and path.is_absolute() and path.is_file()
            and path.resolve() == path and not path.is_symlink() and path.suffix.lower() == ".sldprt"
            and path.stat().st_nlink == 1, "isolated part copy required")
    require(get(app, "Visible") is False and get(app, "GetDocumentCount") == 0
            and get(app, "RevisionNumber") == "33.5.0", "empty hidden SW 33.5.0 required")
    original = _digest(path)
    reading = mode == "read"
    require(reading or original == FOUR_GUIDE_PART, "unexpected source digest")
    record(input_sha256=original, read_only=reading)
    errors, warnings = status_pair()
    doc = app.OpenDoc6(str(path), 1, 3 if reading else 1, "", errors, warnings)
    record(opened=doc is not None, errors=errors.value, warnings=warnings.value)
    require(doc is not None and errors.value == warnings.value == 0, "opening failed")
    receipt = dict(action="private.loft-pattern", mutation=dict.fromkeys(radial.FLAGS, False), cleanup_errors=[])
    try:
        result = _experiment(app, doc, path, reading, receipt, record)
    finally:
        record(pattern_attempt=receipt)
    require(_digest(path) == original, "disk input changed")
    if not reading:
        errors, warnings = status_pair()
        state = simple._guard(app, doc, write=False)
        _match(app, get(app, "ActiveDoc"), doc, "loft save target")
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
    _match(app, get(app, "ActiveDoc"), doc, "loft close target")
    app.CloseDoc(get(doc, "GetTitle"))
    require(get(app, "GetDocumentCount") == 0 and _digest(path) == saved, "close or file drift")
    record(proof=dict(result, sha256=saved, private_only=True, read_only=reading))
    return saved
