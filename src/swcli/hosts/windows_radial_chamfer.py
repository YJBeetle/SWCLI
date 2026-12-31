"""Through Cuts with chamfered and rounded upper rims."""
import math

from ..radial_pattern import PARAMETERS, area, compare, plan, require, rim_plan, volume
from .native_trace import native_call
from .windows import _com_value as get
from .windows_cylinder_chamfer import _circle, _parallel
from .windows_edge_geometry import observe_edge_geometry
from .windows_entity_geometry import _numbers
from .windows_entity_observation import observe_part_faces_with_handles
from .windows_face_circle import _members
from .windows_feature_depth import _controls
from .windows_feature_inspection import _types
from .windows_fillets import _null_dispatch
from .windows_full_circle import _count, _match
from .windows_radial_pattern import _unique
from .windows_sketch_inspection import _list_features

_Z = (0., 0., 1.)


def _edge(edge):
    circle = _circle(observe_edge_geometry(edge))
    require(_parallel(circle["axis_direction"], _Z), "tilted rim")
    return circle


def _rim(circle, center, radius):
    require(math.dist(circle["center_mm"], center) < 1e-6 and abs(circle["radius_mm"]-radius) < 1e-6,
            "wrong circular rim")


def _boundary(app, face, edges):
    members = _members(face, "GetEdges", "GetEdgeCount", len(edges))
    require(len(members) == len(edges) == len({_unique(app, e, members) for e in edges}),
            "wrong trimmed boundary")


def _owned(feature):
    face, = _members(feature, "GetFaces", "GetFaceCount", 1)
    return face


def _check_features(app, doc, cuts, rims, complete):
    tree = [(feature, _types(feature)[1]) for feature in _list_features(app, doc)]
    for kind, (_, feature) in rims.items():
        family = kind.capitalize()
        candidates = [feature for feature, native in tree if native == family]
        require(len(candidates) == 1 and _types(feature)[0] == family, "expected one native "+family)
        _match(app, feature, candidates[0], family)
        flags = _controls(app, doc, feature)
        require(not any(flags[k] for k in ("suppressed", "frozen", "rolled_back", "equation_count",
                                           "has_design_table", "view_only")), "protected "+family)
    if not complete:
        _unique(app, tree[-1][0], [*cuts, *(feature for _, feature in rims.values())])


def _torus(face):
    surface = get(face, "GetSurface")
    require(get(surface, "IsTorus") is True, "expected a toroidal fillet")
    raw = _numbers(get(surface, "TorusParams"), 8, "torus")
    return dict(axis_point_mm=[x*1000 for x in raw[:3]], axis_direction=raw[3:6],
                major=raw[6]*1000, minor=raw[7]*1000)


def disk(app, doc, values, cuts, fixed, rims, axis, binding, measured, *, complete, original):
    _check_features(app, doc, [*cuts, *fixed], rims, complete)
    observed, handles = observe_part_faces_with_handles(app, doc)
    require(observed["ok"], str(observed.get("error", "incomplete faces")))
    rows = observed["faces"]
    n = values["total_instances"] if complete else 1
    require(len(rows) == len(handles) == 3+(len(cuts)+len(rims))*n+len(fixed), "unexpected rim face count")
    ends, walls = [], []
    rim_faces = {kind: [] for kind in rims}
    for row, handle in zip(rows, handles):
        surface = row["surface_kind"]
        actual = row["area_mm2"]
        if surface in ("plane", "cylinder"):
            group = ends if surface == "plane" else walls
            group.append((row["surface_geometry"][surface], handle, actual))
        elif surface == "cone" and "chamfer" in rims:
            rim_faces["chamfer"].append((row["surface_geometry"]["cone"], handle, actual))
        elif surface == "unclassified" and "fillet" in rims:
            rim_faces["fillet"].append((_torus(handle.face), handle, actual))
        else:
            raise ValueError("unsupported rim face")
    require(len(ends) == 2 and len(walls) == 1+len(cuts)*n+len(fixed)
            and all(len(faces) == n for faces in rim_faces.values()), "expected one rim per modified bore")
    ends.sort(key=lambda item: item[0]["point_mm"][2])
    lo, hi = (e[0]["point_mm"][2] for e in ends)
    depth = hi-lo
    for (plane, _, _), sign in zip(ends, (-1, 1)):
        require(math.dist(plane["outward_normal"], (0, 0, sign)) < 1e-8, "expected Z disk")
    walls.sort(key=lambda w: w[0]["radius_mm"], reverse=True)
    outer, handle, _ = walls[0]
    _match(app, handle.face, axis, "outer cylinder")
    if original:
        _match(app, handle.body, binding.body, "registered body")
    indices = [_unique(app, _owned(f), [h.face for _, h, _ in walls[1:]])+1 for f in [*cuts, *fixed]]
    require(len(set(indices)) == len(indices), "duplicate cut wall")
    moving, retained = indices[:len(cuts)], indices[len(cuts):]
    holes = [dict(center_mm=[*c["axis_point_mm"][:2], lo], radius_mm=c["radius_mm"]) for c, _, _ in walls]
    center = holes[0]["center_mm"]
    mobile = [i for i in range(1, len(walls)) if i not in retained]
    proof = dict(axis_mm=center, disk_mm=center, normal=list(_Z), depth_mm=depth, radius_mm=outer["radius_mm"],
                 seeds=[holes[i] for i in moving], holes=[holes[i] for i in mobile], **{k: values[k] for k in PARAMETERS})
    if fixed:
        proof.update(stationary_ids=values["stationary_ids"], stationary_holes=[holes[i] for i in retained])
    expected = plan(proof)
    compare(proof["holes"], expected if complete else proof["seeds"])
    # Bind each rotated group to its exact Cut, independent of face order.
    wall_indices = {}
    for kind, (owner, _) in rims.items():
        start = values["total_instances"]*owner
        group = []
        for copy in expected[start:start+n]:
            k, = [k for k in mobile if math.dist(holes[k]["center_mm"], copy["center_mm"]) < 1e-5]
            group.append(k)
        require(group[0] == moving[owner], "wrong seed rim wall")
        wall_indices[kind] = group
    require(len({k for group in wall_indices.values() for k in group}) == len(rims)*n, "overlapping rim groups")
    low, high, wall_tops = [], [], []
    for i, (cyl, h, _) in enumerate(walls):
        require(_parallel(cyl["axis_direction"], _Z), "nonparallel bore")
        r, p = holes[i]["radius_mm"], holes[i]["center_mm"]
        edges = _members(h.face, "GetEdges", "GetEdgeCount", 2)
        (bottom, a), (top, b) = sorted([(_edge(e), e) for e in edges], key=lambda x: x[0]["center_mm"][2])
        _boundary(app, h.face, [a, b])
        _rim(bottom, p, r)
        low.append(a)
        high.append(b)
        wall_tops.append(top)
    size_by_kind = {kind: hi-wall_tops[group[0]]["center_mm"][2] for kind, group in wall_indices.items()}
    expected_setbacks = {k: size_by_kind[kind] for kind, group in wall_indices.items() for k in group}
    for k, (_, _, area_mm2) in enumerate(walls):
        setback = expected_setbacks.get(k, 0.)
        r = holes[k]["radius_mm"]
        _rim(wall_tops[k], [*holes[k]["center_mm"][:2], hi-setback], r)
        require(abs(area_mm2-math.tau*r*(depth-setback)) < 1e-4, "incomplete bore wall")
    predicted = rim_plan(proof, {owner: (size_by_kind[kind], kind == "fillet") for kind, (owner, _) in rims.items()})
    for kind, (owner, feature) in rims.items():
        faces = rim_faces[kind]
        seed_face = _unique(app, _owned(feature), [h.face for _, h, _ in faces])
        distance = size_by_kind[kind]
        evidence = _observe_rims(app, faces, wall_indices[kind], seed_face, predicted[owner][:n],
                                 high, holes, distance, hi, rounded=kind == "fillet")
        rim = dict(feature_id=values[kind+"_id"], cut_id=values["seed_ids"][owner])
        if kind == "fillet":
            rim.update(radius_mm=distance, rounds=evidence)
        else:
            rim.update(distance_mm=distance, cones=evidence)
        proof[kind] = rim
    _boundary(app, ends[0][1].face, low)
    _boundary(app, ends[1][1].face, high)
    top_holes = [dict(holes[k], radius_mm=holes[k]["radius_mm"]+expected_setbacks.get(k, 0.)) for k in mobile]
    require(abs(ends[0][2]-area(proof, proof["holes"])) < 1e-4
            and abs(ends[1][2]-area(proof, top_holes)) < 1e-4
            and abs(measured-volume(proof, proof["holes"])) < 1e-4, "wrong end area or volume")
    return proof


def _observe_rims(app, faces, wall_indices, seed_face, predicted, high, holes, distance, hi, *, rounded):
    remaining = set(range(len(faces)))
    evidence = []
    for i, (item, k) in enumerate(zip(predicted, wall_indices)):
        p = item["center_mm"]
        matches = [j for j in remaining if math.dist(faces[j][0]["axis_point_mm"][:2], p[:2]) < 1e-6]
        require(len(matches) == 1, "missing or ambiguous rim cone/torus")
        j, = matches
        remaining.remove(j)
        surface, h, actual = faces[j]
        radius = holes[k]["radius_mm"]
        require((i != 0 or j == seed_face) and _parallel(surface["axis_direction"], _Z)
                and abs(actual-item["area_mm2"]) < 1e-4, "wrong rim cone/torus or seed ownership")
        if rounded:
            require(abs(surface["major"]-radius-distance) < 1e-6
                    and abs(surface["minor"]-distance) < 1e-6
                    and abs(surface["axis_point_mm"][2]-hi+distance) < 1e-6, "wrong fillet torus")
        else:
            require(abs(abs(surface["half_angle_rad"])-math.pi/4) < 1e-8, "wrong cone angle")
        edges = _members(h.face, "GetEdges", "GetEdgeCount", 2)
        rim = edges[1-_unique(app, high[k], edges)]
        _boundary(app, h.face, [high[k], rim])
        circle = _edge(rim)
        _rim(circle, p, radius+distance)
        high[k] = rim
        evidence.append(dict(center_mm=circle["center_mm"], area_mm2=actual))
    require(not remaining, "unexpected rim cone/torus")
    return evidence


def _fillet(data, radius):
    for key in ("Type", "ConicTypeForCrossSectionProfile", "GetLoopCount", "GetFeatureCount",
                "GetHoldLineCount", "GetSetbackVerticesCount", "GetEdgeCount", "GetFaceCount"):
        value = data.GetFaceCount(0) if key == "GetFaceCount" else get(data, key)
        require(type(value) is int and value == int(key == "GetEdgeCount"), "unsupported fillet "+key)
    for key in ("PropagateToTangentFaces", "AsymmetricFillet", "IsMultipleRadius", "ConstantWidth",
                "CurvatureContinuous", "EnablePartialEdgeParameters"):
        require(get(data, key) is False, "unsupported fillet "+key)
    value = get(data, "DefaultRadius")
    require(type(value) is float and abs(value*1000-radius) < 1e-6, "wrong fillet radius")


def definition(app, doc, bevel, cut, kind, proof, result, guard, current):
    data = get(bevel, "GetDefinition")
    selection = get(doc, "SelectionManager")
    null = _null_dispatch()
    require(guard(False) == current and _count(selection) == 0, "state changed before rim access")
    result["mutation"].update(selection_access_attempted=True, may_have_changed=True)
    require(native_call("radial-"+kind, "AccessSelections", lambda: data.AccessSelections(doc, null)) is True,
            "rim access failed")
    released = False
    try:
        if kind == "fillet":
            _fillet(data, proof["fillet"]["radius_mm"])
        else:
            for key, expected in (("Type", 2), ("GetEdgeCount", 1), ("GetFaceCount", 0), ("LoopCount", 0)):
                value = get(data, key)
                require(type(value) is int and value == expected, "unsupported chamfer type or targets")
            # The measured distance-distance mode reports EqualDistance=False
            # even when the two independently reported distances are identical.
            require(get(data, "TangentPropagation") is False and get(data, "EqualDistance") is False,
                    "unsupported tangent propagation or equal distance flag")
            for side in (0, 1):
                d = data.GetEdgeChamferDistance(side)
                require(type(d) in (int, float) and abs(d*1000-proof["chamfer"]["distance_mm"]) < 1e-6,
                        "chamfer distance differs from hole geometry")
        targets = get(data, "Edges")
        require(isinstance(targets, (tuple, list)) and len(targets) == 1, "expected one target edge")
        target = targets[0]
        seed = proof["seeds"][proof["seed_ids"].index(proof[kind]["cut_id"])]
        _rim(_edge(target), [*seed["center_mm"][:2], seed["center_mm"][2]+proof["depth_mm"]], seed["radius_mm"])
        _unique(app, target, _members(_owned(cut), "GetEdges", "GetEdgeCount", 2))
    finally:
        try:
            native_call("radial-"+kind, "ReleaseSelectionAccess", lambda: get(data, "ReleaseSelectionAccess"))
            released = True
        except Exception as exc:
            result["cleanup_errors"].append(dict(stage="release-"+kind, error=str(exc)))
    require(released and _count(selection) == 0, "rim selection not restored")
    restored = guard(False)
    require(dict(restored, update_stamp=current["update_stamp"]) == current, "rim access changed document")
    return restored
