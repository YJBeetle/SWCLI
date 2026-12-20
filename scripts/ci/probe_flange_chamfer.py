"""Private STA probe for one pinned, disposable, writable flange0541 copy."""
import math
from pathlib import Path

from swcli.hosts.windows import _com_value as read
from swcli.hosts.windows_cylinder_chamfer import _circle, _parallel
from swcli.hosts.windows_documents import _diagnose_features
from swcli.hosts.windows_edge_observation import observe_part_edges_with_handles
from swcli.hosts.windows_entity_observation import _identical, observe_part_faces_with_handles
from swcli.hosts.windows_entity_references import capture_verified_reference
from swcli.hosts.windows_face_circle import _members
from swcli.hosts.windows_feature_depth import _running_command
from swcli.hosts.windows_feature_inspection import _same, _state
from swcli.hosts.windows_fillets import (
    _chamfer_settings, _null_dispatch, _prepare_equal_chamfer, _supported_chamfer_host, _volume,
)

from verify_flanged_hub_sdk import check_faces, expected_volume
from verify_hub_sdk import digest, require

SHA = "40109621ce062f722e427cc04b6d79865b4fa7d615b6bffbf535614a9e95afcd"
LOSS = 4*math.pi*(15-2/3)
Z = (0, 0, 1)


def _files(source, path):
    for f in (source, path):
        require(f.is_absolute() and f.suffix.lower() == ".sldprt" and f.is_file()
                and not f.is_symlink(), "expected absolute regular part path")
    require(not source.samefile(path) and path.stat().st_nlink == 1, "copy aliases another file")
    hashes = dict(source_sha256=digest(source), copy_sha256=digest(path))
    require(set(hashes.values()) == {SHA}, "source or copy differs from flange0541")
    return hashes


def _rims(rows, finished, record):
    rings = []
    for i, row in enumerate(rows):
        if row["curve_kind"] != "circle":
            continue
        c, p = row["curve_geometry"]["circle"], row["parameter_data"]
        if c["radius_mm"] >= 13-1e-6:
            rings.append(dict(index=i, **c, span=p["u_max_native"]-p["u_min_native"]))
    record(probe=dict(event="rim_candidates", finished=finished, candidates=rings))
    expected = [(15, 0), (13, 6), (15, 4)] if finished else [(15, 0), (15, 6)]
    found = {}
    for radius, height in expected:
        hits = [c for c in rings if abs(c["radius_mm"]-radius) < 1e-6
                and math.dist(c["center_mm"], (20, 20, height)) < 1e-6]
        require(len(hits) == 1, f"R{radius} z={height}: expected one rim, got {len(hits)}")
        index = hits[0]["index"]
        require(_parallel(_circle(rows[index])["axis_direction"], Z), "tilted flange edge")
        found[height] = index
    require(len(rings) == len(expected), "unexpected additional large circle")
    return found


def _surfaces(rows, finished):
    cones = [i for i, row in enumerate(rows) if row["surface_kind"] == "cone"]
    require(len(cones) == int(finished), "unexpected cone count")
    if finished:
        row = rows[cones[0]]
        shape = row["surface_geometry"]
        c = shape["cone"]
        x, y, z = c["axis_point_mm"]
        require(math.dist([x, y], [20, 20]) < 1e-6 and abs(c["radius_mm"]+z-19) < 1e-6
                and math.dist(c["axis_direction"], Z) < 1e-9
                and abs(c["half_angle_rad"]-math.pi/4) < 1e-9
                and shape["face_normal_opposes_surface"] is False
                and abs(row["area_mm2"]-56*math.sqrt(2)*math.pi) < 1e-4, "wrong chamfer cone")
    check_faces([row for i, row in enumerate(rows) if i not in cones], 10, 3, chamfered=finished)
    top, = [i for i, row in enumerate(rows) if row["surface_kind"] == "plane"
            and abs(row["surface_geometry"]["plane"]["point_mm"][2]-6) < 1e-6]
    wall, = [i for i, row in enumerate(rows) if row["surface_kind"] == "cylinder"
             and abs(row["surface_geometry"]["cylinder"]["radius_mm"]-15) < 1e-6]
    return top, wall, cones


def _both(app, left, right):
    forward = _identical(app, left, right)
    require(_identical(app, right, left) == forward, "asymmetric native identity")
    return forward


def _boundary(app, face, count, *targets):
    edges = list(_members(face, "GetEdges", "GetEdgeCount", count))
    require(len(edges) == count, "unexpected face edge count")
    for target in targets:
        hits = [i for i, edge in enumerate(edges) if _both(app, target, edge)]
        require(len(hits) == 1, "missing or ambiguous adjacent edge")
        edges.pop(hits[0])


def _geometry(app, doc, finished, record, *, chamfer=None):
    observed, edges = observe_part_edges_with_handles(app, doc)
    require(observed["ok"], f"edge observation failed: {observed.get('error')}")
    rims = _rims(observed["edges"], finished, record)
    observed, faces = observe_part_faces_with_handles(app, doc)
    require(observed["ok"], f"face observation failed: {observed.get('error')}")
    top, wall, cones = _surfaces(observed["faces"], finished)
    target = edges[rims[6]]
    side = edges[rims[4 if finished else 6]]
    _boundary(app, faces[top].face, 6, target.edge)
    _boundary(app, faces[wall].face, 2, side.edge, edges[rims[0]].edge)
    if finished:
        _boundary(app, faces[cones[0]].face, 2, target.edge, side.edge)
    if chamfer is not None:
        created, = _members(chamfer, "GetFaces", "GetFaceCount", 1)
        require(_both(app, created, faces[cones[0]].face), "chamfer does not own the cone")
    volume = _volume(doc, "flange-chamfer")
    require(abs(volume-expected_volume(3)+(LOSS if finished else 0)) < .02, "wrong flange volume")
    return target, volume


def _guard(app, doc, path, count, *, read_only=False):
    state, edit, active = _state(app, doc)
    require(_same(app, active, doc) and _same(app, doc, active) and edit is None
            and not _running_command(app)["ui_active"], "inactive part or active command")
    for owner, name in ((app, "GetDocumentCount"), (doc, "GetType"), (doc, "GetConfigurationCount")):
        value = read(owner, name)
        require(type(value) is int and value == 1, name)
    require(Path(read(doc, "GetPathName")) == path and read(doc, "IsOpenedReadOnly") is read_only
            and read(doc, "IsOpenedViewOnly") is False
            and list(read(doc, "GetConfigurationNames")) == [state["configuration"]], "wrong document mode")
    n = read(doc, "SelectionManager").GetSelectedObjectCount2(-1)
    require(type(n) is int and n == count, "unexpected selection")
    return state


def _healthy(doc):
    diagnostics = _diagnose_features(doc, 200)
    require(diagnostics["healthy"] is True and diagnostics["truncated"] is False, "unhealthy flange")


def _selected(app, selection, binding, extension):
    for value, expected in ((selection.GetSelectedObjectMark(1), 0), (selection.GetSelectedObjectCount2(0), 1)):
        require(type(value) is int and value == expected, "wrong edge mark or count")
    require(_both(app, selection.GetSelectedObject6(1, 0), binding.edge)
            and capture_verified_reference(app, extension, binding.edge) == binding.reference,
            "selected edge identity differs")


def run(app, document, source, path, record):
    """Caller owns the STA, opened copy, shutdown and durable event sink."""
    source, path = Path(source), Path(path)
    result = dict(ok=False, attempted=False, creation_returned=False, released=False,
                  rebuilt=False, cleanup_errors=[])
    owned = False

    def call(name, operation):
        record(probe=dict(event="begin", method=name))
        value = operation()
        record(probe=dict(event="end", method=name))
        return value

    def cleanup(name, operation):
        try:
            operation()
            return True
        except Exception as exc:
            result["cleanup_errors"].append(dict(stage=name, error=str(exc)))
            return False

    try:
        result.update(_files(source, path))
        require(_supported_chamfer_host(app), "requires native Windows SOLIDWORKS 33.5.0")
        before = result["before"] = _guard(app, document, path, 0)
        require(before["modified"] is False, "dirty input")
        _healthy(document)
        target, result["before_volume_mm3"] = _geometry(app, document, False, record)
        extension = read(document, "Extension")
        selection = read(document, "SelectionManager")
        data = read(selection, "CreateSelectData")
        data.Mark = 0
        require(capture_verified_reference(app, extension, target.edge) == target.reference
                and _guard(app, document, path, 0) == before, "input changed before selection")
        owned = True
        require(target.edge.Select4(False, data) is True, "edge selection failed")
        _selected(app, selection, target, extension)
        create = _prepare_equal_chamfer(read(document, "FeatureManager"), .002, call)
        _files(source, path)
        _selected(app, selection, target, extension)
        require(_guard(app, document, path, 1) == before, "input changed before chamfer")
        result["attempted"] = True
        feature = create()
        result["creation_returned"] = feature is not None
        require(feature is not None and read(feature, "GetTypeName2") == "Chamfer", "no chamfer returned")
        document.ClearSelection2(True)
        definition = read(feature, "GetDefinition")
        require(definition is not None, "missing chamfer definition")
        try:
            require(definition.AccessSelections(document, _null_dispatch()) is True, "access refused")
            targets = read(definition, "Edges")
            require(isinstance(targets, (tuple, list)) and len(targets) == 1
                    and capture_verified_reference(app, extension, targets[0]) == target.reference,
                    "definition targets another edge")
            result["settings"] = _chamfer_settings(definition, 2, call)
        finally:
            result["released"] = cleanup("release", lambda: read(definition, "ReleaseSelectionAccess"))
        require(result["released"], "release failed")
        document.ClearSelection2(True)
        require(call("EditRebuild3", lambda: read(document, "EditRebuild3")) is True, "rebuild failed")
        result["rebuilt"] = True
        _healthy(document)
        _, volume = _geometry(app, document, True, record)
        result["after_volume_mm3"] = volume
        require(abs(result["before_volume_mm3"]-volume-LOSS) < 1e-4, "wrong volume loss")
        after = result["after"] = _guard(app, document, path, 0)
        require(after["configuration"] == before["configuration"] and after["modified"] is True
                and after["update_stamp"] != before["update_stamp"], "unexpected post-state")
        owned = False
    except Exception as exc:
        result["error"] = repr(exc)
        raise
    finally:
        if owned:
            cleanup("clear", lambda: document.ClearSelection2(True))
        cleanup("files", lambda: _files(source, path))
        result["ok"] = "error" not in result and not result["cleanup_errors"] and result["rebuilt"]
        record(probe=dict(event="final", **result))
    require(result["ok"], "postcheck failed")
    return result
