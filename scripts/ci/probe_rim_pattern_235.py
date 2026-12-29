"""Private, supervised Cut + dependent Chamfer experiment on a pinned disk copy."""
import hashlib
import math
from pathlib import Path

from swcli.hosts import windows_radial_pattern as radial
from swcli.hosts import windows_simple_holes as simple
from swcli.hosts.windows import _com_value as get
from swcli.hosts.windows_cylinder_chamfer import _circle, _parallel
from swcli.hosts.windows_edge_geometry import observe_edge_geometry
from swcli.hosts.windows_face_circle import _members
from swcli.hosts.windows_feature_inspection import _state, _types
from swcli.hosts.windows_fillets import _prepare_equal_chamfer
from swcli.hosts.windows_full_circle import _count, _match
from swcli.radial_pattern import require

STOCK = "36256457c40a8c031258b757e92f3f51a548fbaa35085092b22dff1f4ebb0e9d"
Z = (0, 0, 1)


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _center(i):
    angle = i*math.tau/7
    c, s = math.cos(angle), math.sin(angle)
    return 2-4*c-20*s, 1-4*s+20*c


def _rim(edge, center, radius):
    circle = _circle(observe_edge_geometry(edge))
    return (_parallel(circle["axis_direction"], Z) and abs(circle["radius_mm"]-radius) < 1e-6
            and math.dist(circle["center_mm"], center) < 1e-6)


def _boundary(app, face, *edges):
    members = _members(face, "GetEdges", "GetEdgeCount", len(edges))
    require(len(members) == len(edges) == len({radial._unique(app, e, members) for e in edges}),
            "wrong trimmed boundary")


def _census(app, doc, chamfered, repeated):
    tree = [(f, _types(f)[1]) for f in radial._list_features(app, doc)]
    cuts = [f for f, k in tree if k == "Cut"]
    bevels = [f for f, k in tree if k == "Chamfer"]
    patterns = [f for f, k in tree if k == "CirPattern"]
    require(len(cuts) == 2 and len(bevels) == int(chamfered) and len(patterns) == int(repeated),
            "unexpected seed tree")
    pattern = patterns[0] if repeated else None
    radial._sources(app, doc, cuts, None, pattern)
    if not chamfered:
        return cuts, None, pattern
    bevel, = bevels
    require(_types(bevel)[0] == "Chamfer", "native chamfer required")
    if not repeated:
        _match(app, bevel, tree[-1][0], "last chamfer")
    flags = radial._controls(app, doc, bevel)
    require(not any(flags[k] for k in ("suppressed", "frozen", "rolled_back", "equation_count",
                                        "has_design_table", "view_only")), "protected chamfer")
    return cuts, bevel, pattern


def _owned(feature):
    face, = _members(feature, "GetFaces", "GetFaceCount", 1)
    return face


def _geometry(app, doc, cuts, bevel, n):
    observed, handles = radial.observe_part_faces_with_handles(app, doc)
    require(observed["ok"], str(observed.get("error", "incomplete faces")))
    rows = observed["faces"]
    require(len(rows) == len(handles) == 4+n*(1+int(bevel is not None)), "unexpected face count")
    remaining = set(range(len(rows)))

    def take(kind, predicate, area):
        hits = [i for i in remaining if rows[i]["surface_kind"] == kind
                and predicate(rows[i]["surface_geometry"][kind])]
        require(len(hits) == 1, "missing or ambiguous "+kind)
        i, = hits
        remaining.remove(i)
        require(abs(rows[i]["area_mm2"]-area) < 1e-4, "partial or wrong "+kind)
        return handles[i], rows[i]["area_mm2"]

    def end(z, radius):
        return take("plane", lambda p: abs(p["point_mm"][2]-z) < 1e-6
                    and math.dist(p["outward_normal"], (0, 0, 1 if z else -1)) < 1e-8,
                    math.pi*(899-n*radius**2))[0].face

    def cylinder(xy, radius, height):
        handle, _ = take("cylinder", lambda c: math.dist(c["axis_point_mm"][:2], xy) < 1e-6
                         and abs(c["radius_mm"]-radius) < 1e-6 and _parallel(c["axis_direction"], Z),
                         math.tau*radius*height)
        edges = _members(handle.face, "GetEdges", "GetEdgeCount", 2)
        low, = [e for e in edges if _rim(e, (*xy, 0), radius)]
        high, = [e for e in edges if _rim(e, (*xy, height), radius)]
        _boundary(app, handle.face, low, high)
        return handle, low, high

    outer, a, b = cylinder((2, 1), 30, 6)
    fixed, c, d = cylinder((13, 4), 1, 6)
    bottom, top = [a, c], [b, d]
    owners = [_owned(cut) for cut in cuts]
    fixed_index = radial._unique(app, fixed.face, owners)
    cut = cuts[1-fixed_index]
    cones = []
    for i in range(n):
        xy = _center(i)
        wall, low, high = cylinder(xy, 1.5, 5.5 if bevel is not None else 6)
        if i == 0:
            _match(app, wall.face, owners[1-fixed_index], "seed bore")
            entry = high
        bottom.append(low)
        if bevel is not None:
            cone, area = take("cone", lambda k: math.dist(k["axis_point_mm"][:2], xy) < 1e-6
                              and _parallel(k["axis_direction"], Z)
                              and abs(abs(k["half_angle_rad"])-math.pi/4) < 1e-8,
                              math.pi*3.5*math.sqrt(.5))
            if i == 0:
                _match(app, cone.face, _owned(bevel), "seed cone")
            rim, = [e for e in _members(cone.face, "GetEdges", "GetEdgeCount", 2)
                    if _rim(e, (*xy, 6), 2.)]
            _boundary(app, cone.face, high, rim)
            high = rim
            cones.append(dict(center_mm=[*xy, 6], area_mm2=area))
        top.append(high)
    _boundary(app, end(0, 1.5), *bottom)
    _boundary(app, end(6, 2 if bevel is not None else 1.5), *top)
    volume = radial._volume(doc)
    expected = math.pi*(6*(899-2.25*n)-5*len(cones)/12)
    require(not remaining and abs(volume-expected) < 1e-4, "wrong disk volume or extra face")
    return outer, entry, cut, dict(instances=n, cones=cones, stationary_mm=[13, 4, 0],
                                   face_count=len(rows), volume_mm3=volume)


def _seed(app, doc, edge, guard, receipt, record):
    selection = get(doc, "SelectionManager")
    mark = get(selection, "CreateSelectData")
    mark.Mark = 0
    extension = get(doc, "Extension")
    reference = radial.capture_verified_reference(app, extension, edge)

    def selected():
        require(_count(selection) == _count(selection, 0) == 1, "single unmarked edge required")
        _match(app, selection.GetSelectedObject6(1, 0), edge, "selected rim")
        _match(app, radial.resolve_verified_reference(extension, reference), edge, "bound rim")

    feature = None

    def cleanup():
        guard(False)
        if not _count(selection):
            return
        require(_count(selection) == _count(selection, 0) == 1, "foreign selection")
        item = selection.GetSelectedObject6(1, 0)
        if feature is not None and selection.GetSelectedObjectType3(1, -1) == 22:
            _match(app, item, feature, "returned chamfer")
        else:
            _match(app, item, edge, "original rim")
        doc.ClearSelection2(True)
        require(_count(selection) == 0, "selection remained")

    with radial._restore(receipt, "ClearSelection2", cleanup):
        guard(True)
        require(_count(selection) == 0 and edge.Select4(True, mark) is True, "edge selection failed")
        selected()
        insert = _prepare_equal_chamfer(get(doc, "FeatureManager"), .0005,
                                        lambda name, call: radial.native_call(receipt["action"], name, call))
        selected()
        guard(True)
        record(chamfer_entered=True)
        receipt["mutation"].update(attempted=True, may_have_changed=True)
        feature = insert()
        receipt["mutation"]["creation_returned"] = feature is not None
        require(feature is not None and _types(feature)[0] == "Chamfer", "no chamfer returned")
        record(chamfer_returned=True)
    guard(False)
    require(get(doc, "EditRebuild3") is True, "rebuild failed")
    receipt["rebuilt"] = True
    return feature


def _definition(app, doc, bevel, cut, receipt, record):
    data = get(bevel, "GetDefinition")
    receipt["mutation"].update(selection_access_attempted=True, may_have_changed=True)
    require(data.AccessSelections(doc, radial._null_dispatch()) is True, "chamfer access failed")
    with radial._restore(receipt, "ReleaseChamfer", lambda: get(data, "ReleaseSelectionAccess")):
        settings = {k: get(data, k) for k in ("Type", "EqualDistance", "TangentPropagation",
                                             "GetEdgeCount", "GetFaceCount", "LoopCount")}
        distances = [data.GetEdgeChamferDistance(i) for i in (0, 1)]
        record(chamfer_settings=settings, distances_m=distances)
        require(all(type(settings[k]) is int and settings[k] == v for k, v in
                    (("Type", 2), ("GetEdgeCount", 1), ("GetFaceCount", 0), ("LoopCount", 0)))
                and settings["TangentPropagation"] is False and type(settings["EqualDistance"]) is bool
                and all(type(v) in (float, int) and abs(v-.0005) < 1e-12 for v in distances),
                "unexpected chamfer definition")
        target, = radial._sequence(get(data, "Edges"), "definition edges")
        require(_rim(target, (-2, 21, 6), 1.5), "wrong chamfer edge")
        radial._unique(app, target, _members(_owned(cut), "GetEdges", "GetEdgeCount", 2))
    require(_count(get(doc, "SelectionManager")) == 0, "chamfer selection not restored")
    record(chamfer_definition_verified=True)


def _experiment(app, doc, path, mode, receipt, record):
    reading = mode == "read"
    initial = simple._guard(app, doc, write=False)
    require(not initial["modified"] and initial["read_only"] is reading and Path(initial["path"]) == path,
            "wrong opening state")
    record(initial=initial, diagnostic=radial._healthy(doc))
    selection = get(doc, "SelectionManager")
    stable = _state(app, doc)[0]

    def guard(strict):
        state, edit, active = _state(app, doc)
        _match(app, active, doc, "rim target")
        require(edit is None and get(app, "GetDocumentCount") == 1 and get(app, "Visible") is False
                and Path(get(doc, "GetPathName")) == path and state["configuration"] == initial["configuration"]
                and get(doc, "IsOpenedReadOnly") is reading and get(doc, "IsOpenedViewOnly") is False
                and radial._running_command(app)["ui_active"] is False, "rim target changed")
        require(not strict or state == stable, "stamp or save state changed")
        require(not reading or not state["modified"], "read-only copy dirtied")
        return state

    cuts, bevel, pattern = _census(app, doc, mode != "seed", reading)
    axis, edge, cut, before = _geometry(app, doc, cuts, bevel, 7 if reading else 1)
    record(before=before, cut_name=get(cut, "Name"))
    guard(True)
    require(_count(selection) == 0, "selection appeared")
    if mode == "seed":
        bevel = _seed(app, doc, edge, guard, receipt, record)
    else:
        settings = dict(radial._settings(False, 360, 7), EqualSpacing=True, GeometryPattern=True)
        if not reading:
            _definition(app, doc, bevel, cut, receipt, record)
            stable = guard(False)
            require(not stable["modified"], "chamfer access dirtied input")
            live, current, _ = _census(app, doc, True, False)
            _match(app, current, bevel, "rebound chamfer")
            axis, _, rebound, _ = _geometry(app, doc, live, current, 1)
            _match(app, rebound, cut, "rebound cut")
            guard(True)
            record(create_entered=True, settings=settings)
            pattern = radial._create(app, doc, selection, axis.face, True, [cut, bevel], settings, receipt, guard)
            record(create_returned=True, feature=get(pattern, "Name"))
        guard(reading)
        require(_count(selection) == 0, "pattern selection not restored")
        radial._definition(app, doc, pattern, axis.reference, [cut, bevel], settings, receipt, True)
        record(pattern_definition_verified=True, settings=settings)
    current = guard(False)
    require(_count(selection) == 0 and not receipt["cleanup_errors"], "selection not restored")
    require(reading or current["modified"] and current["update_stamp"] != stable["update_stamp"],
            "write not observed")
    if mode != "write":
        _definition(app, doc, bevel, cut, receipt, record)
    current = guard(False)
    live, last, actual = _census(app, doc, True, mode != "seed")
    _match(app, bevel, last, "chamfer")
    if pattern is not None:
        _match(app, pattern, actual, "pattern")
    _, _, target, after = _geometry(app, doc, live, last, 1 if mode == "seed" else 7)
    _match(app, cut, target, "seed cut")
    for original in cuts:
        radial._unique(app, original, live)
    record(after=after, diagnostic=radial._healthy(doc))
    require(guard(False) == current and _count(selection) == 0 and not receipt["cleanup_errors"],
            "state changed during final checks")
    return dict(after=after, volume_mm3=after["volume_mm3"], update_stamp=current["update_stamp"],
                seed_types=[_types(f)[1] for f in (cut, bevel)])


def run(app, mode, path, record):
    """Caller must authenticate the private input copy and own the hidden CAD process."""
    import pythoncom
    from win32com.client import VARIANT

    def status_pair():
        return [VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, -1) for _ in range(2)]

    path = Path(path)
    require(mode in ("seed", "write", "read") and path.is_absolute() and path.is_file()
            and path.resolve() == path and not path.is_symlink() and path.suffix.lower() == ".sldprt"
            and path.stat().st_nlink == 1, "isolated part copy required")
    require(get(app, "Visible") is False and get(app, "GetDocumentCount") == 0
            and get(app, "RevisionNumber") == "33.5.0", "empty hidden SW 33.5.0 required")
    original = _digest(path)
    require(mode != "seed" or original == STOCK, "wrong disk input")
    reading = mode == "read"
    record(input_sha256=original, read_only=reading)
    errors, warnings = status_pair()
    doc = app.OpenDoc6(str(path), 1, 3 if reading else 1, "", errors, warnings)
    record(opened=doc is not None, errors=errors.value, warnings=warnings.value)
    require(doc is not None and errors.value == warnings.value == 0, "opening failed")
    receipt = dict(action="private.rim-pattern", mutation=dict.fromkeys(radial.FLAGS, False), cleanup_errors=[])
    try:
        result = _experiment(app, doc, path, mode, receipt, record)
    finally:
        record(pattern_attempt=receipt)
    require(_digest(path) == original, "disk input changed")
    if not reading:
        errors, warnings = status_pair()
        state = simple._guard(app, doc, write=False)
        _match(app, get(app, "ActiveDoc"), doc, "rim save target")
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
    _match(app, get(app, "ActiveDoc"), doc, "rim close target")
    app.CloseDoc(get(doc, "GetTitle"))
    require(get(app, "GetDocumentCount") == 0 and _digest(path) == saved, "close or file drift")
    record(proof=dict(result, sha256=saved, private_only=True, read_only=reading))
