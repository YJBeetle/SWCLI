"""Passive by default. Only leased verification and editing may enter rollback.

Native feature references are checked live, not promoted to a general feature
reference API. Unknown COM shapes/statuses fail; no names or coordinates rebind.
"""
import base64
import math

from ..linear_pattern_edit import OBSERVABLE_PITCHES_MM, ROLES, check_snapshot, decode_references, near, require
from .native_trace import native_call
from .windows import _com_value as get
from .windows_edge_observation import observe_part_edges_with_handles
from .windows_entity_observation import observe_part_faces_with_handles
from .windows_entity_references import capture_verified_reference, resolve_verified_reference
from .windows_feature_depth import _controls
from .windows_feature_inspection import _state, _types
from .windows_feature_selections import _healthy, _measurement
from .windows_fillets import _chamfer_line, _null_dispatch, _supported_chamfer_host
from .windows_linear_patterns import _DIRECTION, _BOX_LINES, _check_settings, _settings

STAGE = "linear-pattern-edit"


def call(name, function):
    return native_call(STAGE, name, function)


def same(app, a, b, role="object"):
    require(a is not None and b is not None, f"missing native identity: {role} ({'first' if a is None else 'second'})")
    results = [call("ISldWorks.IsSame", lambda: app.IsSame(a, b)),
               call("ISldWorks.IsSame", lambda: app.IsSame(b, a))]
    require(all(type(v) is int and v == 1 for v in results), f"native identity differs or is unknown: {role}")
    return results


def ready(app, document, pattern, *, writing=False):
    require(_supported_chamfer_host(app), "A12 requires native SOLIDWORKS 33.5.0")
    require(type(get(document, "GetType")) is int and get(document, "GetType") == 1, "part required")
    state, _, foreground = _state(app, document)
    same(app, document, foreground, "active document")
    require(not state["editing"], "active edit is unsupported")
    controls = _controls(app, document, pattern)
    require(controls["configurations"] == [state["configuration"]]
            and controls["equation_count"] == 0 and controls["has_design_table"] is False
            and controls["suppressed"] is False and controls["frozen"] is False
            and controls["rolled_back"] is False and controls["view_only"] is False
            and controls["command"]["ui_active"] is False
            and (not writing or controls["read_only"] is False), "unsupported native controls or access")
    count = get(document, "SelectionManager").GetSelectedObjectCount2(-1)
    require(type(count) is int and count == 0, "selection must be empty")
    _healthy(document)
    return state


def census(app, document, pattern, original=None):
    feature = get(document, "FirstFeature")
    rows, handles = [], []
    while feature is not None:
        require(len(handles) < 200, "feature tree incomplete or cyclic")
        # Do not coerce unknown IsSame statuses through truthiness.
        for old in handles:
            value = app.IsSame(old, feature)
            require(type(value) is int and value == 0, "ambiguous/cyclic feature tree")
        native_type = _types(feature)[1]
        name = get(feature, "Name")
        require(type(name) is str and bool(name) and type(native_type) is str and bool(native_type),
                "unreadable feature tree")
        rows.append(dict(name=name, native_type=native_type))
        handles.append(feature)
        feature = get(feature, "GetNextFeature")
    patterns = [h for h, row in zip(handles, rows) if row["native_type"] == "LPattern"]
    seeds = [h for h, row in zip(handles, rows) if row["native_type"] == "Cut"]
    require(len(patterns) == len(seeds) == 1, "expected sole LPattern and sole Cut")
    same(app, pattern, patterns[0], "pattern census")
    if original is not None:
        require(len(handles) == len(original), "feature tree size changed")
        for a, b in zip(handles, original):
            same(app, a, b, "tree member")
    return rows, handles, seeds[0]


def direction(app, document):
    observed, handles = observe_part_edges_with_handles(app, document)
    require(observed["ok"], "complete edge observation unavailable")
    require(len(observed["edges"]) == len(handles), "edge handle count differs")
    lines = [_chamfer_line(row) for row in observed["edges"]]
    require(_BOX_LINES <= set(lines), "plate boundary edges differ")
    matches = [(row, live) for row, live in zip(observed["edges"], handles) if _chamfer_line(row) == _DIRECTION]
    require(len(matches) == 1, "direction edge is ambiguous")
    row, live = matches[0]
    x, y, z = row["curve_geometry"]["line"]["direction"]
    aligned = row["parameter_data"]["curve_and_edge_same_direction"]
    require(type(aligned) is bool and near(abs(x), 1) and near(y, 0) and near(z, 0), "unknown edge orientation")
    return live.edge, (x < 0) == aligned, observed, handles


def reference_identity(app, document, objects, references=None):
    extension = get(document, "Extension")
    raw = decode_references(references) if references is not None else {
        role: capture_verified_reference(app, extension, objects[role]) for role in ROLES}
    identities = {role: same(app, objects[role], resolve_verified_reference(extension, raw[role]), f"persistent {role}") for role in ROLES}
    return {role: base64.b64encode(raw[role]).decode("ascii") for role in ROLES}, identities


def definition(data, app, document, objects, pitch, reverse, references):
    expected = dict(_settings(pitch, reverse), BodyPattern=False, InstancesToVary=False,
                    IsDirection2Specified=False, GetSkippedItemCount=0, GetPatternFeatureCount=1)
    values = {key: get(data, key) for key in expected}
    _check_settings(data, expected)
    seeds = get(data, "PatternFeatureArray")
    require(type(seeds) in (list, tuple) and len(seeds) == 1, "unsupported seed array")
    same(app, seeds[0], objects["seed"], "PatternFeatureArray[0]")
    same(app, get(data, "D1Axis"), objects["direction"], "D1Axis")
    reference_identity(app, document, objects, references)
    cut = get(objects["seed"], "GetDefinition")
    require(cut is not None and type(cut.GetEndCondition(True)) is int and cut.GetEndCondition(True) == 0
            and get(cut, "BothDirections") is False and near(cut.GetDepth(True), .004, 1e-12),
            "seed is not the fixed forward 4 mm blind cut")
    return values


def release(data, cleanup_errors):
    try:
        call("ILinearPatternFeatureData.ReleaseSelectionAccess", lambda: get(data, "ReleaseSelectionAccess"))
    except Exception as exc:
        cleanup_errors.append(dict(stage="ReleaseSelectionAccess", error=str(exc)))


def geometry(app, document, pitch, edges, edge_handles):
    observed, face_handles = observe_part_faces_with_handles(app, document)
    require(observed["ok"] and observed["body_count"] == 1 and observed["face_count"] == 12,
            "complete single-solid twelve-face observation required")
    faces = observed["faces"]
    require(len(faces) == len(face_handles) == 12, "incomplete faces")
    visible = call("IModelDoc2.GetBodies2(visible-solids)", lambda: document.GetBodies2(0, True))
    require(type(visible) in (list, tuple) and len(visible) == 1, "hidden or unreadable solid scope")
    same(app, visible[0], face_handles[0].body, "solid body")
    planes = [i for i, f in enumerate(faces) if f["surface_kind"] == "plane"]
    walls = [i for i, f in enumerate(faces) if f["surface_kind"] == "cylinder"]
    require(len(planes) == 9 and len(walls) == 3, "wrong face types")
    for axis, sign, offset, area in ((0,-1,-30,300),(0,1,30,300),(1,-1,-15,600),(1,1,15,600),
                                     (2,-1,0,1800-12*math.pi),(2,1,10,1800)):
        normal = [sign if axis == i else 0 for i in range(3)]
        matches = [i for i in planes if near(faces[i]["area_mm2"], area)
                   and near(faces[i]["surface_geometry"]["plane"]["point_mm"][axis], offset)
                   and math.dist(faces[i]["surface_geometry"]["plane"]["outward_normal"], normal) < 1e-7]
        require(len(matches) == 1, "outer plate plane differs")
        planes.remove(matches[0])
    cylinders = []
    for i in walls:
        c = faces[i]["surface_geometry"]["cylinder"]
        x, y, _ = c["axis_point_mm"]
        dx, dy, dz = c["axis_direction"]
        require(near(y, 0) and near(dx, 0) and near(dy, 0) and near(abs(dz), 1)
                and near(c["radius_mm"], 2) and near(faces[i]["area_mm2"], 16*math.pi), "wrong blind cylinder")
        cylinders.append((x, i))
    floors = []
    used = set()
    for x, wall in sorted(cylinders):
        matches = []
        for row, live in zip(edges["edges"], edge_handles):
            if row["curve_kind"] != "circle":
                continue
            circle = row["curve_geometry"]["circle"]
            if not (all(near(a, b) for a, b in zip(circle["center_mm"], (x, 0, 4)))
                    and near(circle["radius_mm"], 2)):
                continue
            adjacent = call("IEdge.GetTwoAdjacentFaces2", lambda: get(live.edge, "GetTwoAdjacentFaces2"))
            require(type(adjacent) in (list, tuple) and len(adjacent) == 2 and all(f is not None for f in adjacent),
                    "unknown floor adjacency")
            indices = []
            for face in adjacent:
                hits = []
                for i, h in enumerate(face_handles):
                    status = app.IsSame(face, h.face)
                    require(type(status) is int and status in (0, 1), "unknown adjacent face identity")
                    if status == 1:
                        same(app, face, h.face, "adjacent face")
                        hits.append(i)
                require(len(hits) == 1, "adjacent face not in exact complete body")
                indices.extend(hits)
            bottom = [i for i in indices if i in planes]
            require(wall in indices and len(bottom) == 1, "floor not adjacent to this hole wall")
            f = faces[bottom[0]]
            p = f["surface_geometry"]["plane"]
            require(near(f["area_mm2"], 4*math.pi) and near(p["point_mm"][2], 4)
                    and math.dist(p["outward_normal"], (0, 0, -1)) < 1e-7, "wrong floor plane")
            matches.append((list(circle["center_mm"]), bottom[0]))
        require(len(matches) == 1 and matches[0][1] not in used, "missing/duplicate floor circular boundary")
        floors.append(matches[0][0])
        used.add(matches[0][1])
    metrics = _measurement(document)
    require(type(metrics["solid_body_count"]) is int and metrics["solid_body_count"] == 1, "wrong mass body scope")
    return dict(hole_centers_x_mm=[x for x, _ in sorted(cylinders)], floor_centers_mm=floors,
                volume_mm3=metrics["volume_mm3"], surface_area_mm2=metrics["surface_area_mm2"],
                centroid_mm=[metrics["centroid_mm"][k] for k in "xyz"], body_count=1, face_count=12)


def _axis_window(app, document, pattern, objects, pitch, reverse, refs, initial, errors, audit, checkpoint, *, editing=False, preparing=False):
    """Verify the actual selected edge in one bounded selection-access window."""
    if editing:
        require(get(document, "IsOpenedReadOnly") is False, "writable edit target required")
    else:
        require(initial["modified"] is False and get(document, "IsOpenedReadOnly") is (not preparing)
                and get(document, "GetPathName").lower().endswith(".sldprt"), "clean saved part with matching access required")
    fresh = call("IFeature.GetDefinition", lambda: get(pattern, "GetDefinition"))
    require(fresh is not None and ready(app, document, pattern) == initial, "axis verification preflight changed")
    start = initial["update_stamp"]
    checkpoint(start)
    audit["may_have_changed" if editing else "modification_may_have_happened"] = True
    require(call("ILinearPatternFeatureData.AccessSelections",
                 lambda: fresh.AccessSelections(document, _null_dispatch())) is True, "axis selection access failed")
    try:
        during, _, active = _state(app, document)
        same(app, document, active, "active document during axis verification")
        require(during == dict(initial, update_stamp=start + 1), "unexpected state during axis verification")
        values = definition(fresh, app, document, objects, pitch, reverse, refs)
        require(_state(app, document)[0] == during, "state changed while reading the selected axis")
    finally:
        release(fresh, errors)
    require(not errors, "axis release failed")
    restored = ready(app, document, pattern)
    require(restored == dict(initial, update_stamp=start + 2) and get(document, "IsOpenedReadOnly") is (not editing and not preparing),
            "axis release did not restore the part")
    checkpoint(restored["update_stamp"])
    if editing:
        return values, restored
    audit["axis_access"] = dict(stamp_before=start, stamp_during=during["update_stamp"],
                                stamp_after=restored["update_stamp"], released=True)
    return values, restored


def snapshot(app, document, pattern, cleanup_errors, *, pitch=None, references=None, bound=None, tree=None,
             axis_check=None, audit=None, edit_state=None, preparing=False):
    initial = ready(app, document, pattern)
    if axis_check is not None and bound is not None:
        require(initial == edit_state, "unexpected state before edit verification")
    rows, handles, seed = census(app, document, pattern, tree)
    axis, reverse, edges, edge_handles = direction(app, document)
    objects = dict(pattern=pattern, seed=seed, direction=axis)
    if bound is not None:
        for role in ROLES:
            same(app, objects[role], bound[role], f"bound {role}")
    refs, identities = reference_identity(app, document, objects, references)
    data = call("IFeature.GetDefinition", lambda: get(pattern, "GetDefinition"))
    require(data is not None, "native pattern definition absent")
    # AccessSelections can change the document stamp even after release.
    # Reject unavailable identities rather than entering rollback on a read.
    require(not cleanup_errors, "prior cleanup failure")
    spacing = get(data, "D1Spacing")
    if pitch is None:
        candidates = [p for p in OBSERVABLE_PITCHES_MM if near(spacing, p/1000, 1e-12)]
        require(len(candidates) == 1, "unsupported native pattern spacing")
        pitch = candidates[0]
    if axis_check is None:
        values = definition(data, app, document, objects, pitch, reverse, refs)
    else:
        require((references is not None or bound is not None) and audit is not None and get(data, "D1Axis") is None,
                "expected original references and unavailable passive axis")
        values, initial = _axis_window(app, document, pattern, objects, pitch, reverse, refs, initial,
                                       cleanup_errors, audit, axis_check, editing=bound is not None, preparing=preparing)
        # Do not measure post-rollback geometry using handles cached before access.
        live_axis, current_reverse, edges, edge_handles = direction(app, document)
        same(app, live_axis, axis, "restored axis")
        require(current_reverse == reverse, "axis direction changed on release")
    require(ready(app, document, pattern) == initial, "definition access changed native state")
    measured = geometry(app, document, pitch, edges, edge_handles)
    reference_identity(app, document, objects, refs)
    final_rows, _, _ = census(app, document, pattern, handles)
    require(final_rows == rows and ready(app, document, pattern) == initial, "observation changed native state")
    result = dict(configuration=initial["configuration"], update_stamp=initial["update_stamp"],
                  modified=initial["modified"], pitch_mm=pitch, definition=values, references=refs,
                  identity=identities, geometry=measured, tree=rows)
    check_snapshot(result, pitch)
    return result, objects, handles
