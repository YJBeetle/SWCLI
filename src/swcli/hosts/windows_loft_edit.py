"""Edit one existing cut, preserving native feature and ordered sketch identities."""
import math
import sys

from .. import loft_edit
from ..parametric_edits import loft_target
from ..topology_references import _b64
from .native_trace import native_call
from .windows import _com_value as read
from .windows_entity_observation import _sequence
from .windows_entity_references import capture_and_resolve
from .windows_feature_selections import _null_dispatch
from .windows_guided_bodies import _matrix, bind_after_cut
from .windows_loft_scope import (
    _body_order, _matches, _read_scope, _sources, _tree_bodies, objects, require, same,
)
from .windows_loft_selection import before_access, finish_commit, sample
from .windows_loft_sections import _native_guide, _intersect
from .windows_multibody_references import compare_census, observe_census
from .windows_parametric import _numbers, state
from .windows_sketch_inspection import inspect_sketch_windows

TOL = 1e-6  # millimetres


def call(label, invoke):
    return native_call("loft-edit", label, invoke)


def _array(values):
    import pythoncom
    from win32com.client import VARIANT
    return VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH, tuple(values))


def _dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def _section(app, doc, feature, stamp):
    row = inspect_sketch_windows(app=app, document=doc, sketch_feature=feature, max_segments=256,
                                 reference_scope=["loft-edit", stamp])
    require(row["ok"] and row["geometry_complete"] and not row["editing"]
            and len({s["references"]["contour"] for s in row["segments"]}) == 1,
            "require one closed section contour")
    geometry = [s["geometry"] for s in row["segments"]]
    require((len(geometry) == 1 and geometry[0].get("complete_circle"))
            or (len(geometry) >= 3 and all(g["kind"] == "line" for g in geometry)),
            "require one circle or closed polygon")
    matrix = row["model_to_sketch_transform"]
    axes = [matrix[i:9:3] for i in range(3)]
    require(abs(matrix[12] - 1.) < 1e-10 and all(
        abs(_dot(u, v) - int(i == j)) < 1e-10
        for i, u in enumerate(axes) for j, v in enumerate(axes)), "nonrigid section frame")
    origin = [-matrix[11]*v for v in axes[2]]
    return (origin, axes[2], axes[0]), axes, matrix[9:12], geometry


def _on_member(p, g):
    def xy(key):
        q = g[key]
        require(abs(q["z"]) < TOL, "nonplanar section")
        return q["x"], q["y"]
    if g["kind"] == "arc":
        return abs(math.dist(p, xy("center_mm")) - g["radius_mm"]) <= TOL
    a, b = xy("start_mm"), xy("end_mm")
    direction = [y-x for x, y in zip(a, b)]
    length2 = _dot(direction, direction)
    require(length2 > TOL*TOL, "degenerate section edge")
    t = min(1., max(0., _dot([x-y for x, y in zip(p, a)], direction) / length2))
    return math.dist(p, [x + t*d for x, d in zip(a, direction)]) <= TOL


def _pierce(app, feature, equation, sections):
    modeler, curve, lo, hi = _native_guide(app, feature, equation)
    start, end = equation["endpoints_m"]
    hits, parameters = [], []
    for frame, axes, trans, members in sections:
        point, u = _intersect(modeler, curve, [*start, *end], None, plane_frame=frame)
        require(lo <= u <= hi and math.dist(point, _numbers(curve.Evaluate2(u, 0)[:3], 3))*1000 <= TOL,
                "unverified native guide intersection")
        local = [1000*(_dot(point, axis) + shift) for axis, shift in zip(axes, trans)]
        require(abs(local[2]) <= TOL and any(_on_member(local[:2], g) for g in members),
                "guide does not pierce the section")
        hits.append([1000*v for v in point])
        parameters.append(u)
    steps = [b-a for a, b in zip(parameters, parameters[1:])]
    require(all(t > 0 for t in steps) or all(t < 0 for t in steps), "unordered loft intersections")
    return hits


def _resolve(app, doc, frame, name, kind):
    row, = [f for f in frame["features"] if f["name"] == name]
    require(row["kind"] == kind and not row["rolled_back"] and not row["suppressed"],
            "inactive or wrong loft input: " + name)
    handle = doc.FeatureByName(name)
    require(handle is not None and read(handle, "Name") == name and read(handle, "GetTypeName2") == kind,
            "wrong feature lookup: " + name)
    return handle, row


def _bind(app, doc, frame, profiles, guides, registry):
    sections, hits = [], []
    for name in profiles + guides:
        profile = name in profiles
        feat, row = _resolve(app, doc, frame, name, "ProfileFeature" if profile else "3DProfileFeature")
        if name in registry:
            require(same(app, registry[name], feat), "loft sketch identity changed")
        else:
            require(not any(same(app, old, feat) for old in registry.values()), "duplicate loft sketch")
            registry[name] = feat
        if profile:
            sections.append(_section(app, doc, feat, frame["update_stamp"]))
        else:
            equation, = row["equation_curves"]
            points = _pierce(app, feat, equation, sections)
            require(all(math.dist(a, b) > 2*TOL for prior in hits for a, b in zip(prior, points)),
                    "coincident loft guides on a section")
            hits.append(points)
    return hits


def _inventory(app, doc, originals, target, snapshot):
    require(not _sequence(doc.GetBodies2(1, False), "sheet bodies"), "unexpected sheet bodies")
    current = objects(doc.GetBodies2(0, False), "tree end solids", len(originals))
    order = _body_order(app, originals, current)
    if snapshot:
        census = observe_census(app, doc)
        controls = [i for i in range(len(originals)) if i != target]
        items = [row for row in census if not same(app, originals[target], row.body)]
        require(len(items) == len(controls), "missing or duplicate control body")
        mapping = compare_census(app, read(doc, "Extension"), [snapshot["bodies"][i] for i in controls],
                                 items, bidirectional=True)
        require(all(same(app, originals[i], items[m["body"]].body) for i, m in zip(controls, mapping)),
                "control body reference changed")
    masses = []
    for index in order:
        raw = current[index].GetMassProperties(1.)
        require(isinstance(raw, (tuple, list)) and len(raw) >= 5 and all(
            type(v) in (float, int) and math.isfinite(v) for v in raw) and raw[3] > 0, "invalid solid mass")
        masses.append(raw)
    return masses


def _observe(app, doc, data, originals, target, expected, registry, row):
    raw = {}
    _read_scope(data, raw)
    row["accessed"] = raw
    scope = row["scope"] = loft_edit.classify(raw)
    profiles, guides, wanted = expected
    require(scope == wanted, f"unexpected accessed loft scope: expected {wanted}, got {scope} "
            f"(FeatureScope={raw['explicit']}, AutoSelect={raw['auto_select']}, count={raw['body_count']})")
    live = objects(doc.GetBodies2(0, False), "rollback solids", len(originals))
    require(not _sequence(doc.GetBodies2(1, False), "rollback sheets"), "unexpected rollback sheets")
    # AccessSelections rolls back the cut. Compare only with handles bound
    # immediately before this access, never pre-edit bodies after a rebuild.
    order = row["rollback_order"] = _matrix(app, originals, live, "loft edit rollback")
    require(sorted(order) == list(range(len(live))),
            f"loft edit rollback body mismatch: order={order}, target={target}")
    if scope == "automatic":
        require(len(live) == 1, "automatic selection requires a sole solid")
    if raw["body_count"]:
        body, = objects(read(data, "FeatureScopeBodies"), "scope array", 1)
        rollback_matches = _matches(app, body, live)
        tree_matches = _matches(app, body, originals)
        require(rollback_matches == [order[target]] and tree_matches == [target],
                f"unexpected scoped body: rollback={rollback_matches}, tree={tree_matches}, "
                f"target={target}, order={order}")
    row["target_verified"] = scope in ("explicit", "automatic")
    for name in profiles + guides:
        require(read(registry[name], "Name") == name and same(app, registry[name], doc.FeatureByName(name)),
                "source changed during rollback")
    p, g = _sources(app, data, [registry[n] for n in profiles], [registry[n] for n in guides])
    row.update(profiles=[profiles[i] for i in p], guides=[guides[i] for i in g])
    require(row["profiles"] == profiles and row["guides"] == guides, "native loft source order differs")
    return live[order[target]]


def _stage(app, doc, data, plan, registry, body, guard, proof):
    intent = plan["intent"]
    if intent.startswith("replace-"):
        names = plan["replacement"]
        for name in names:
            require(read(registry[name], "Name") == name and same(app, registry[name], doc.FeatureByName(name)),
                    "replacement unavailable at rollback")
        changes = [("Profiles" if intent == "replace-profiles" else "GuideCurves",
                    _array([registry[n] for n in names]))]
    else:
        require(intent == "repair-explicit", "only explicit scope repair is enabled")
        changes = [("FeatureScope", True), ("AutoSelect", False), ("FeatureScopeBodies", _array([body]))]
    for key, value in changes:
        guard()
        proof["setter_attempted"] = True
        call("put." + key, lambda: setattr(data, key, value))


def _access(app, doc, cut, plan, expected, originals, registry, stamp, guard, result, *, commit, phase):
    proof = result["loft_edit"]
    passive = {}
    _read_scope(read(cut, "GetDefinition"), passive)
    row = proof[phase] = dict(passive=passive, stamp_before=stamp)
    data = read(cut, "GetDefinition")
    require(data is not None, "loft definition unavailable")
    guard(stamp)
    isolated = before_access(app, doc, proof) if commit else False
    result.update(attempted=True, may_have_changed=True)
    proof["released"] = False
    acquired = issued = False
    try:
        acquired = call("AccessSelections", lambda: data.AccessSelections(doc, _null_dispatch())) is True
        require(acquired, "selection access uncertain")
        result["completed"].append("AccessSelections")
        during = state(doc)[1]
        require(type(during) is int and during >= stamp, "invalid rollback stamp")

        def locked():
            guard(during, idle=False)
            require(same(app, cut, doc.FeatureByName(plan["feature_name"])), "loft identity changed")

        def write_guard():
            locked()
            # Selection access owns a rollback, never a sketch edit. Internal
            # rollback selections need not be empty and must not be cleared.
            require(read(read(doc, "SketchManager"), "ActiveSketch") is None,
                    "active sketch during loft selection access")

        row["stamp_during"] = during
        locked()
        if commit:
            sample(doc, proof, "after-access")
        body = _observe(app, doc, data, originals, proof["target_body_index"], expected, registry, row)
        locked()
        if commit:
            _stage(app, doc, data, plan, registry, body, write_guard, proof)
            sample(doc, proof, "after-setter")
            write_guard()
            issued = proof["commit_attempted"] = True
            proof["committed"] = call("ModifyDefinition",
                                      lambda: cut.ModifyDefinition(data, doc, _null_dispatch())) is True
            require(proof["committed"], "uncertain ModifyDefinition result; do not retry")
            result["completed"].append("ModifyDefinition")
            committed_stamp = state(doc)[1]
            require(type(committed_stamp) is int and committed_stamp >= during, "invalid loft commit stamp")
            try:
                finish_commit(app, doc, cut, plan["feature_name"],
                              guard, committed_stamp, proof, isolated)
                guard(committed_stamp)
            except Exception as exc:
                result["cleanup_errors"].append("post-commit selection: " + str(exc))
                raise
            return committed_stamp
    finally:
        # ModifyDefinition consumes access. Once issued, even a failed COM call
        # does not prove we still own a rollback that could safely be released.
        if acquired and not issued:
            primary = sys.exc_info()[1]
            try:
                call("ReleaseSelectionAccess", lambda: read(data, "ReleaseSelectionAccess"))
                proof["released"] = True
                result["completed"].append("ReleaseSelectionAccess")
            except Exception as error:
                result["cleanup_errors"].append("release: " + str(error))
                if primary is None:
                    raise


def _check_new_sources(plan, frame, registry, entry):
    for name in plan.get("replacement", ()):
        if name not in plan["profiles"] + plan["guides"]:
            require(read(registry[name], "GetOwnerFeature") is None, "replacement already consumed: " + name)
            source, = [f for f in frame["features"] if f["name"] == name]
            require(source["index"] < entry["index"], "replacement must precede the loft: " + name)


def execute(app, doc, prior, plan, guard, inspect, result):
    if "all_configurations" in plan:
        from .windows_loft_configurations import edit_all
        return edit_all(app, doc, prior, plan, guard, inspect, result)
    _active(app, doc, prior, plan, guard, inspect, result)


def _active(app, doc, prior, plan, guard, inspect, result, *, binding_pair=None):
    proof = result["loft_edit"]
    frame = prior["parametric"]
    result["diagnostics_before"] = prior["diagnostics"]
    proof["needs_rebuild_before"] = prior["needs_rebuild"]
    config, stamp, dirty = state(doc)
    if binding_pair is None:
        snapshot = loft_target(plan, stamp)
        loft_edit.validate(plan, snapshot)
    else:
        snapshot, originals = binding_pair
    write = plan["intent"] != "check"
    count = read(doc, "GetConfigurationCount")
    require(type(count) is int and count == (1 if binding_pair is None else 2) and frame["scope"] == "tree_end"
            and frame["update_stamp"] == stamp and config == plan["configuration"],
            "require one configuration at tree end")
    path = read(doc, "GetPathName")
    require(isinstance(path, str), "unknown part path")

    def bound(current, idle=True):
        guard(current, idle=idle)
        require(read(doc, "GetPathName") == path, "loft document path changed")

    if not plan["intent"].startswith("repair-"):
        require(prior["diagnostics"]["healthy"] and prior["needs_rebuild"] == 0, "unhealthy input")
    cut, entry = _resolve(app, doc, frame, plan["feature_name"], "BlendCut")
    require(entry["index"] == plan["feature_index"], "stale cut index")
    if binding_pair is None:
        originals = _tree_bodies(app, doc, snapshot, "initial")
    target = plan.get("target_body_index", 0)
    proof.update(solid_count=len(originals), target_body_index=target)
    masses = _inventory(app, doc, originals, target, snapshot)
    proof["target_volume_before_mm3"] = masses[target][3]*1e9
    # A write without a caller-supplied snapshot must have exactly one body.
    # Bind only the sole solid for this request, before any rollback or write.
    binding = snapshot
    single_write = write and snapshot is None
    if single_write:
        require(len(originals) == 1 and target == 0, "require sole loft target")
        bound(stamp)
        token, resolved = capture_and_resolve(app, read(doc, "Extension"), originals[0])
        require(_matrix(app, [resolved], originals, "initial resolved") == [0],
                "unverified original loft target")
        binding = {"bodies": [{"body": _b64(token)}]}
        proof["sole_reference_phases"] = ["initial"]
        bound(stamp)

    def rebind(feature, phase):
        if single_write:
            require(not _sequence(doc.GetBodies2(1, False), "sheet bodies"), "unexpected sheet bodies")
        bodies = bind_after_cut(app, doc, feature, originals, target, binding, phase, proof)
        if single_write:
            proof["sole_reference_phases"].append(phase)
        return bodies

    registry = {}
    expected = plan["profiles"], plan["guides"], plan["expected_scope"]
    desired = loft_edit.desired(plan)
    proof["intersections_before_mm"] = _bind(app, doc, frame, *expected[:2], registry)
    hits = _bind(app, doc, frame, *desired[:2], registry) if desired[:2] != expected[:2] else None
    resize = len(expected[1]) != len(desired[1])
    if resize:
        loft_edit.verify_retained(expected[1], desired[1], proof["intersections_before_mm"], hits)
    if binding_pair is not None and plan["intent"] == "replace-profiles":
        loft_edit.verify_unchanged_sections(expected[0], desired[0], proof["intersections_before_mm"], hits)
    _check_new_sources(plan, frame, registry, entry)
    require(state(doc) == (config, stamp, dirty), "state changed during preflight")
    current = _access(app, doc, cut, plan, expected, originals, registry, stamp, bound, result,
                      commit=write, phase="before")
    if write:
        bound(current)
        require(call("ForceRebuild3", lambda: doc.ForceRebuild3(False)) is True, "loft rebuild failed")
        result["completed"].append("ForceRebuild3")
        rebuilt = state(doc)
        require(rebuilt[2] and rebuilt[1] > proof["before"]["stamp_during"], "no verified dirty rebuild")
        sample(doc, proof, "after-rebuild")
        bound(rebuilt[1])
        require(same(app, cut, doc.FeatureByName(plan["feature_name"])), "cut changed after rebuild")
        # Re-resolve the bound references at the tree end. The target may
        # legitimately have new faces, while every control reference must survive.
        rebuilt_bodies = rebind(cut, "rebuilt")
        bound(rebuilt[1])
        _access(app, doc, cut, plan, desired, rebuilt_bodies, registry, rebuilt[1], bound, result,
                commit=False, phase="after")
    else:
        proof["after"] = proof["before"]
    final = state(doc)
    proof["stamp_after"] = final[1]
    bound(final[1])
    require(final[1] > stamp and final[1] >= proof["after"]["stamp_during"] and final[2] == (write or dirty),
            "loft access did not restore document state")
    observed = inspect()
    result.update({k: observed[k] for k in ("diagnostics", "needs_rebuild", "parametric")})
    end = observed["parametric"]
    require(observed["diagnostics"]["healthy"] and observed["needs_rebuild"] == 0 and end["scope"] == "tree_end"
            and end["equations"] == frame["equations"] and end["update_stamp"] == final[1],
            "unhealthy or changed parametric state")
    live, item = _resolve(app, doc, end, plan["feature_name"], "BlendCut")
    require(item["index"] == entry["index"] and same(app, cut, live), "loft changed at tree end")
    final_bodies = originals
    if write:
        final_bodies = rebind(live, "released")
        require(_matrix(app, rebuilt_bodies, final_bodies, "loft edit release") == list(range(len(originals))),
                "rebuilt body identity changed across selection release")
    actual = proof["intersections_after_mm"] = _bind(app, doc, end, *desired[:2], registry)
    if resize:
        loft_edit.verify_retained(expected[1], desired[1], proof["intersections_before_mm"], actual)
        # Detach only the reference. Never silently accept deletion, suppression
        # or identity replacement of the source sketch.
        for name in expected[1]:
            if name not in desired[1]:
                detached, _ = _resolve(app, doc, end, name, "3DProfileFeature")
                require(same(app, registry[name], detached), "detached guide identity changed")
    wanted = hits if hits is not None else proof["intersections_before_mm"]
    require(all(math.dist(a, b) <= TOL for row, row2 in zip(actual, wanted)
                for a, b in zip(row, row2)), "loft intersections changed")
    count = read(live, "GetFaceCount")
    require(type(count) is int and 1 <= count <= 10000, "missing or excessive cut faces")
    faces = objects(read(live, "GetFaces"), "loft faces", count)
    require(all(_matches(app, read(face, "GetBody"), final_bodies) == [target] for face in faces),
            "cut face outside requested body")
    proof["cut_face_count"] = count
    if write:
        require(count == proof["target_identity"][-1]["cut_faces"], "cut face count changed after release")
    after = _inventory(app, doc, final_bodies, target, snapshot)
    proof["target_volume_after_mm3"] = after[target][3]*1e9
    for i, (a, b) in enumerate(zip(masses, after)):
        if i != target or not write:
            require(len(a) == len(b) and all(math.isclose(x, y, abs_tol=1e-12, rel_tol=1e-9)
                                              for x, y in zip(a, b)), "protected solid changed")
    bound(final[1])
    require(state(doc) == final, "state changed during postflight")
    proof["controls_verified"] = True
    result["ok"] = True
