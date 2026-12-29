"""One or two through Cuts and one dependent equal-distance upper rim."""
import math

from ..radial_pattern import PARAMETERS, area, compare, cone_plan, plan, require, volume
from .native_trace import native_call
from .windows import _com_value as get
from .windows_cylinder_chamfer import _circle, _parallel
from .windows_edge_geometry import observe_edge_geometry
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
            "wrong chamfer rim")


def _boundary(app, face, edges):
    members = _members(face, "GetEdges", "GetEdgeCount", len(edges))
    require(len(members) == len(edges) == len({_unique(app, e, members) for e in edges}),
            "wrong trimmed boundary")


def _owned(feature):
    face, = _members(feature, "GetFaces", "GetFaceCount", 1)
    return face


def _check_feature(app, doc, bevel, complete):
    tree = list(_list_features(app, doc))
    candidates = [f for f in tree if _types(f)[1] == "Chamfer"]
    require(len(candidates) == 1 and _types(bevel)[0] == "Chamfer", "expected one native chamfer")
    _match(app, bevel, candidates[0], "chamfer")
    if not complete:
        _match(app, bevel, tree[-1], "last chamfer")
    flags = _controls(app, doc, bevel)
    require(not any(flags[k] for k in ("suppressed", "frozen", "rolled_back", "equation_count",
                                       "has_design_table", "view_only")), "protected chamfer")


def disk(app, doc, values, cuts, owner, fixed, bevel, axis, binding, measured, *, complete, original):
    _check_feature(app, doc, bevel, complete)
    observed, handles = observe_part_faces_with_handles(app, doc)
    require(observed["ok"], str(observed.get("error", "incomplete faces")))
    rows = observed["faces"]
    n = values["total_instances"] if complete else 1
    require(len(rows) == len(handles) == 3+(len(cuts)+1)*n+len(fixed), "unexpected chamfer face count")
    ends, walls, cones = [], [], []
    for row, handle in zip(rows, handles):
        kind = row["surface_kind"]
        require(kind in ("plane", "cylinder", "cone"), "unsupported chamfer face")
        group = {"plane": ends, "cylinder": walls, "cone": cones}[kind]
        group.append((row["surface_geometry"][kind], handle, row["area_mm2"]))
    require(len(ends) == 2 and len(walls) == 1+len(cuts)*n+len(fixed) and len(cones) == n,
            "expected a cone per patterned bore")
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
    seed_cone = _unique(app, _owned(bevel), [h.face for _, h, _ in cones])
    holes = [dict(center_mm=[*c["axis_point_mm"][:2], lo], radius_mm=c["radius_mm"]) for c, _, _ in walls]
    center = holes[0]["center_mm"]
    mobile = [i for i in range(1, len(walls)) if i not in retained]
    proof = dict(axis_mm=center, disk_mm=center, normal=list(_Z), depth_mm=depth, radius_mm=outer["radius_mm"],
                 seeds=[holes[i] for i in moving], holes=[holes[i] for i in mobile], **{k: values[k] for k in PARAMETERS})
    if fixed:
        proof.update(stationary_ids=values["stationary_ids"], stationary_holes=[holes[i] for i in retained])
    expected = plan(proof)
    compare(proof["holes"], expected if complete else proof["seeds"])
    # Bind the full group to its named seed, even if the two bores have equal radii.
    start = values["total_instances"]*owner
    beveled = set()
    for hole in expected[start:start+n]:
        k, = [k for k in mobile if math.dist(holes[k]["center_mm"], hole["center_mm"]) < 1e-5]
        beveled.add(k)
    require(len(beveled) == n and moving[owner] in beveled, "ambiguous chamfer group")
    low, high = [], []
    # The intact bore wall stops below the top by the setback distance.
    distance = None
    for i, (cyl, h, actual) in enumerate(walls):
        require(_parallel(cyl["axis_direction"], _Z), "nonparallel bore")
        r, p = holes[i]["radius_mm"], holes[i]["center_mm"]
        edges = _members(h.face, "GetEdges", "GetEdgeCount", 2)
        (bottom, a), (top, b) = sorted([(_edge(e), e) for e in edges], key=lambda x: x[0]["center_mm"][2])
        _boundary(app, h.face, [a, b])
        _rim(bottom, p, r)
        if i in beveled and distance is None:
            distance = hi-top["center_mm"][2]
        setback = distance if i in beveled else 0.
        _rim(top, [*p[:2], hi-setback], r)
        require(abs(actual-math.tau*r*(depth-setback)) < 1e-4, "incomplete bore wall")
        low.append(a)
        high.append(b)
    predicted = cone_plan(proof, distance, owner)
    remaining = set(range(n))
    evidence = []
    for i, item in enumerate(predicted[:n]):
        p = item["center_mm"]
        j, = [j for j in remaining if math.dist(cones[j][0]["axis_point_mm"][:2], p[:2]) < 1e-6]
        remaining.remove(j)
        cone, h, actual = cones[j]
        require((i != 0 or j == seed_cone) and _parallel(cone["axis_direction"], _Z)
                and abs(abs(cone["half_angle_rad"])-math.pi/4) < 1e-8
                and abs(actual-item["area_mm2"]) < 1e-4, "wrong chamfer cone or seed ownership")
        k, = [k for k in beveled if math.dist(holes[k]["center_mm"][:2], p[:2]) < 1e-6]
        edges = _members(h.face, "GetEdges", "GetEdgeCount", 2)
        rim = edges[1-_unique(app, high[k], edges)]
        _boundary(app, h.face, [high[k], rim])
        circle = _edge(rim)
        _rim(circle, p, holes[k]["radius_mm"]+distance)
        high[k] = rim
        evidence.append(dict(center_mm=circle["center_mm"], area_mm2=actual))
    _boundary(app, ends[0][1].face, low)
    _boundary(app, ends[1][1].face, high)
    top_holes = [dict(holes[k], radius_mm=holes[k]["radius_mm"]+distance) if k in beveled else holes[k]
                 for k in mobile]
    proof["chamfer"] = dict(feature_id=values["chamfer_id"], cut_id=values["seed_ids"][owner],
                            distance_mm=distance, cones=evidence)
    require(abs(ends[0][2]-area(proof, proof["holes"])) < 1e-4
            and abs(ends[1][2]-area(proof, top_holes)) < 1e-4
            and abs(measured-volume(proof, proof["holes"])) < 1e-4, "wrong end area or volume")
    return proof


def definition(app, doc, bevel, cut, proof, result, guard, current):
    data = get(bevel, "GetDefinition")
    selection = get(doc, "SelectionManager")
    null = _null_dispatch()
    require(guard(False) == current and _count(selection) == 0, "state changed before chamfer access")
    result["mutation"].update(selection_access_attempted=True, may_have_changed=True)
    require(native_call("radial-chamfer", "AccessSelections", lambda: data.AccessSelections(doc, null)) is True,
            "chamfer access failed")
    released = False
    try:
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
        seed = proof["seeds"][proof["seed_ids"].index(proof["chamfer"]["cut_id"])]
        _rim(_edge(target), [*seed["center_mm"][:2], seed["center_mm"][2]+proof["depth_mm"]], seed["radius_mm"])
        _unique(app, target, _members(_owned(cut), "GetEdges", "GetEdgeCount", 2))
    finally:
        try:
            native_call("radial-chamfer", "ReleaseSelectionAccess", lambda: get(data, "ReleaseSelectionAccess"))
            released = True
        except Exception as exc:
            result["cleanup_errors"].append(dict(stage="release-chamfer", error=str(exc)))
    require(released and _count(selection) == 0, "chamfer selection not restored")
    restored = guard(False)
    require(dict(restored, update_stamp=current["update_stamp"]) == current, "chamfer access changed document")
    return restored
