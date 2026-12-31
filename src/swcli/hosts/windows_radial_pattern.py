"""One-shot full turns and leased verification of existing full turns."""
import math
from contextlib import contextmanager

from ..cut_end import THROUGH_ALL
from ..radial_pattern import CREATE, FLAGS, PARAMETERS, area, check_request, compare, delta, dot, plan, project, require, rim_owners
from . import windows_simple_holes as simple
from .native_trace import native_call
from .windows import _com_value as get, _error
from .windows_circular_patterns import _CIRCULAR_PATTERN, _settings
from .windows_entity_observation import _identical, _integer, _sequence, observe_part_faces_with_handles
from .windows_entity_references import capture_verified_reference, resolve_verified_reference
from .windows_feature_depth import _controls, _running_command
from .windows_feature_inspection import _state, _types
from .windows_feature_selections import _healthy
from .windows_fillets import _null_dispatch, _supported_chamfer_host, _volume
from .windows_full_circle import _count, _match
from .windows_linear_patterns import _check_settings
from .windows_sketch_inspection import _list_features


def _pair(app, a, b):
    same = _identical(app, a, b)
    require(same == _identical(app, b, a), "asymmetric object identity")
    return same


def _unique(app, target, candidates):
    hits = [i for i, item in enumerate(candidates) if _pair(app, target, item)]
    require(len(hits) == 1, "expected one exact native match")
    return hits[0]


def _line(axis):
    raw = get(get(axis, "GetSpecificFeature2"), "GetRefAxisParams")
    require(isinstance(raw, (list, tuple)) and len(raw) == 6
            and all(type(v) in (float, int) and math.isfinite(v) for v in raw), "invalid reference axis")
    p = [v*1000 for v in raw[:3]]
    d = delta([v*1000 for v in raw[3:]], p)
    length = math.hypot(*d)
    require(math.isfinite(length) and length > 1e-6, "degenerate reference axis")
    return p, [v/length for v in d]


def _parallel(a, b):
    require(min(math.dist(a, b), math.dist(a, [-v for v in b])) <= 1e-8, "nonparallel cylinder or axis")


def _disk(app, doc, values, seeds, stationary, axis, binding, volume, *, complete, original=False):
    observed, handles = observe_part_faces_with_handles(app, doc)
    require(observed["ok"], observed.get("error", {}).get("message", "face census failed"))
    rows = observed["faces"]
    walls, ends = [], []
    for row, handle in zip(rows, handles):
        kind = row["surface_kind"]
        require(kind in ("cylinder", "plane"), "unsupported disk face")
        group = walls if kind == "cylinder" else ends
        group.append((row["surface_geometry"][kind], handle, row["area_mm2"]))
    n = len(stationary) + len(seeds)*(values["total_instances"] if complete else 1)
    require(len(ends) == 2 and len(walls) == n+1 and len(rows) == len(handles) == n+3,
            "expected one cylindrical disk and only the requested holes")
    walls.sort(key=lambda w: w[0]["radius_mm"], reverse=True)
    outer, handle, _ = walls[0]
    normal = list(outer["axis_direction"])
    require(abs(math.hypot(*normal)-1) < 1e-8, "invalid cylinder direction")
    if normal[max(range(3), key=lambda i: abs(normal[i]))] < 0:
        normal = [-v for v in normal]
    ends.sort(key=lambda end: dot(normal, end[0]["point_mm"]))
    for (end, _, _), sign in zip(ends, (-1, 1)):
        require(math.dist(end["outward_normal"], [sign*t for t in normal]) <= 1e-8, "invalid end normals")
    low, high = (dot(normal, end["point_mm"]) for end, _, _ in ends)
    depth = high-low
    for wall, _, actual in walls:
        _parallel(wall["axis_direction"], normal)
        require(abs(actual-math.tau*wall["radius_mm"]*depth) <= 1e-4, "incomplete cylindrical wall")
    disk = project(outer["axis_point_mm"], normal, low)
    if binding is not None:
        _match(app, handle.face, axis, "outer face")
        if original:
            _match(app, handle.body, binding.body, "registered body")
        center = disk
    else:
        origin, direction = _line(axis)
        _parallel(direction, normal)
        center = project(origin, normal, low)
    holes = [dict(center_mm=project(c["axis_point_mm"], normal, low), radius_mm=c["radius_mm"])
             for c, _, _ in walls[1:]]
    indices = []
    for cut in (*seeds, *stationary):
        require(_integer(get(cut, "GetFaceCount"), "cut face count") == 1, "one wall per cut required")
        wall, = _sequence(get(cut, "GetFaces"), "cut faces")
        indices.append(_unique(app, wall, [h.face for _, h, _ in walls[1:]]))
    require(len(set(indices)) == len(indices), "duplicate cut wall")
    # Partition by exact native ownership, never by dimensions or face order.
    fixed = indices[len(seeds):]
    pattern_holes = [hole for i, hole in enumerate(holes) if i not in fixed]
    proof = dict(axis_mm=center, disk_mm=disk, normal=normal, depth_mm=depth, radius_mm=outer["radius_mm"],
                 seeds=[holes[i] for i in indices[:len(seeds)]], holes=pattern_holes,
                 **{k: values[k] for k in PARAMETERS})
    if stationary:
        proof.update(stationary_ids=values["stationary_ids"], stationary_holes=[holes[i] for i in fixed])
    expected = plan(proof)
    compare(pattern_holes, expected if complete else proof["seeds"])
    planar = area(proof, pattern_holes)
    require(abs(volume-planar*depth) <= 1e-4 and all(abs(a-planar) <= 1e-4 for _, _, a in ends),
            "volume or planar area differs")
    return proof


def _unchanged(before, after, *, complete=True):
    for key in ("normal", "axis_mm", "disk_mm"):
        require(math.dist(before[key], after[key]) <= 1e-6, "disk or axis moved")
    for key in ("depth_mm", "radius_mm"):
        require(abs(before[key]-after[key]) <= 1e-6, "disk dimensions changed")
    for key in ("seeds", "stationary_holes"):
        old, new = before.get(key, []), after.get(key, [])
        require(len(old) == len(new), "cut membership changed")
        for previous, current in zip(old, new):
            compare([current], [previous])
    compare(after["holes"], plan(before) if complete else before["holes"])
    if "fillet" in before:
        require(abs(before["fillet"]["radius_mm"]-after["fillet"]["radius_mm"]) < 1e-6,
                "fillet radius changed")
    if "chamfer" in before:
        require(abs(before["chamfer"]["distance_mm"]-after["chamfer"]["distance_mm"]) < 1e-6,
                "chamfer size changed")


def _sources(app, doc, sources, axis_feature, pattern, *, hole=None):
    tree = [(item, _types(item)[1]) for item in _list_features(app, doc)]
    cuts = [item for item, kind in tree if kind == "Cut"]
    patterns = [item for item, kind in tree if kind == "CirPattern"]
    require(len(cuts) == len(sources) and len(patterns) == int(pattern is not None), "unexpected cuts or patterns")
    require(len({_unique(app, s, cuts) for s in sources}) == len(sources), "duplicate native cuts")
    if axis_feature is not None:
        _unique(app, axis_feature, [item for item, kind in tree if kind == "RefAxis"])
    if pattern is not None:
        _match(app, pattern, patterns[0], "pattern")
        _match(app, pattern, tree[-1][0], "last feature")
    if hole is not None:
        holes = [item for item, kind in tree if kind == "SketchHole"]
        require(len(holes) == 1 and _types(holes[0])[0] == "SketchHole", "expected one genuine simple hole")
        _match(app, hole, holes[0], "simple hole")
    for item in (*sources, axis_feature, pattern, hole):
        if item is None:
            continue
        controls = _controls(app, doc, item)
        require(not any(controls[k] for k in ("suppressed", "frozen", "rolled_back", "equation_count",
                                               "has_design_table", "view_only")), "unsupported feature state")
    for item in sources:
        cut = get(item, "GetDefinition")
        require(_integer(cut.GetEndCondition(True), "cut end") == THROUGH_ALL and get(cut, "BothDirections") is False,
                "single-direction through-all Cut required")


def _hole_scope(app, doc, hole, diameter, guard, current, result):
    # Scope rollback can advance the stamp even before CreateFeature.
    receipt = dict(native_evidence={}, cleanup_errors=result["cleanup_errors"], mutation={})

    def checkpoint(state):
        require(guard(False) == current and state["update_stamp"] == current["update_stamp"],
                "part changed before hole scope access")
        result["mutation"].update(selection_access_attempted=True, may_have_changed=True)

    state = simple._access_scope(app, doc, hole, simple.single_body(doc), receipt, checkpoint=checkpoint)
    require(state is not None, "expected explicit single-body scope access")
    data = simple.read_definition(app, doc, hole, receipt["native_evidence"],
                                  verified_scope=True, expected_diameter_mm=diameter)
    restored = guard(False)
    require(data["scope_mode"] == "explicit-single-body" and data["scope_body_count"] == 1
            and receipt["native_evidence"]["scope_access"]["released"] is True
            and simple._guard(app, doc, write=False) == state
            and restored["update_stamp"] == state["update_stamp"], "simple hole scope check expired")
    return restored, data


@contextmanager
def _restore(result, stage, release):
    failed = True
    try:
        yield
        failed = False
    finally:
        try:
            native_call(result["action"], stage, release)
        except Exception as exc:
            result["cleanup_errors"].append(dict(stage=stage, error=str(exc)))
            if not failed:
                raise


def _axis_match(app, selected, expected, face):
    # Reference-axis selections may return the specific IRefAxis interface.
    # Compare like interfaces and reject unsupported native comparisons.
    if not face and hasattr(selected, "GetRefAxisParams"):
        expected = get(expected, "GetSpecificFeature2")
    _match(app, selected, expected, "pattern axis")


def _selected(app, selection, objects, face):
    require(_count(selection) == len(objects) and _count(selection, 1) == 1
            and _count(selection, 4) == len(objects)-1, "unexpected marked selection counts")
    for i, item in enumerate(objects, 1):
        require(_integer(selection.GetSelectedObjectMark(i), "selection mark") == (1 if i == 1 else 4),
                "unexpected selection mark")
        selected = selection.GetSelectedObject6(i, -1)
        if i == 1:
            _axis_match(app, selected, item, face)
        else:
            _match(app, selected, item, "selected seed")


def _create(app, doc, selection, axis, face, seeds, settings, result, guard):
    acquired = []
    feature = None

    def cleanup():
        guard(False)
        count = _count(selection)
        if not count:
            return
        if count == 1 and feature is not None and _integer(selection.GetSelectedObjectMark(1), "mark") == 0:
            _match(app, selection.GetSelectedObject6(1, 0), feature, "new pattern selection")
        else:
            require(count <= len(acquired), "unowned selection")
            _selected(app, selection, acquired[:count], face)
        require(_count(selection) == count, "selection changed before cleanup")
        doc.ClearSelection2(True)
        require(_count(selection) == 0, "selection not cleared")

    manager = get(doc, "FeatureManager")
    with _restore(result, "ClearSelection2", cleanup):
        for i, item in enumerate([axis, *seeds]):
            guard(True)
            if acquired:
                _selected(app, selection, acquired, face)
            else:
                require(_count(selection) == 0, "empty selection required")
            if i == 0 and face:
                mark = get(selection, "CreateSelectData")
                mark.Mark = 1
                ok = item.Select4(True, mark)
            else:
                ok = item.Select2(True, 4 if i else 1)
            require(ok is True, "selection failed")
            acquired.append(item)
            _selected(app, selection, acquired, face)
        definition = native_call(CREATE, "CreateDefinition", lambda: manager.CreateDefinition(_CIRCULAR_PATTERN))
        require(definition is not None, "no circular pattern definition")
        for key, value in settings.items():
            setattr(definition, key, value)
        _selected(app, selection, acquired, face)
        guard(True)
        result["mutation"].update(attempted=True, may_have_changed=True)
        feature = native_call(CREATE, "CreateFeature", lambda: manager.CreateFeature(definition))
        result["mutation"]["creation_returned"] = feature is not None
        require(feature is not None and _types(feature)[0] == "CirPattern", "pattern creation failed")
    guard(False)
    result["rebuilt"] = native_call(CREATE, "ForceRebuild3", lambda: doc.ForceRebuild3(False)) is True
    require(result["rebuilt"], "forced rebuild failed")
    return feature


def _definition(app, doc, feature, reference, seeds, settings, result, face):
    data = get(feature, "GetDefinition")
    require(data is not None, "missing pattern definition")
    null = _null_dispatch()
    result["mutation"].update(selection_access_attempted=True, may_have_changed=True)
    require(native_call(result["action"], "AccessSelections", lambda: data.AccessSelections(doc, null)) is True,
            "selection access failed")
    with _restore(result, "ReleaseSelectionAccess", lambda: data.ReleaseSelectionAccess()):
        _check_settings(data, settings)
        counts = [_integer(get(data, key), key) for key in (
            "GetPatternFeatureCount", "GetPatternFaceCount", "GetPatternBodyCount", "GetSkippedItemCount")]
        require(counts == [len(seeds), 0, 0, 0], "unexpected pattern scope")
        array = _sequence(get(data, "PatternFeatureArray"), "pattern seed array")
        require(len(array) == len(seeds) and len({_unique(app, s, seeds) for s in array}) == len(seeds),
                "pattern seed membership differs")
        axis = resolve_verified_reference(get(doc, "Extension"), reference)
        _axis_match(app, get(data, "Axis"), axis, face)


def _run(ctx, values, result):
    check_request(values)
    app, entry, registry = ctx.app, ctx.entry, ctx.documents
    doc = entry.document
    create = ctx.operation == CREATE
    initial = _state(app, doc)[0]
    require(initial["update_stamp"] == ctx.expected_update_stamp and _supported_chamfer_host(app)
            and _integer(get(doc, "GetType"), "document type") == 1, "expected current 33.5.0 part")
    selection = get(doc, "SelectionManager")
    read_only = get(doc, "IsOpenedReadOnly")
    require(type(read_only) is bool and not (create and read_only), "creation requires writable part")

    mixed_path = None
    stable = initial

    def guard(strict):
        require(registry.resolve(ctx.document_id, session_id=ctx.session_id) is entry
                and registry.require_lease(entry, session_id=ctx.session_id, lease_id=ctx.lease_id) is not None,
                "document or lease changed")
        current, _, active = _state(app, doc)
        _match(app, active, doc, "active document")
        require(not current["editing"] and current["configuration"] == initial["configuration"]
                and _integer(get(doc, "GetConfigurationCount"), "configuration count") == 1
                and get(doc, "IsOpenedReadOnly") is read_only and get(doc, "IsOpenedViewOnly") is False
                and not _running_command(app)["ui_active"], "expected an idle bound part")
        if mixed_path is not None:
            require(get(doc, "GetPathName") == mixed_path and get(app, "Visible") is False
                    and _integer(get(app, "GetDocumentCount"), "documents") == 1, "mixed document changed")
        require(not strict or stable == current, "part changed before operation")
        require(create or current["modified"] == initial["modified"], "verification changed modified state")
        return current

    guard(True)
    require(_count(selection) == 0, "empty selection required")
    _healthy(doc)
    seeds = [registry.resolve_feature(entry, key) for key in values["seed_ids"]]
    stationary = [registry.resolve_feature(entry, key) for key in values.get("stationary_ids", [])]
    sources = [*seeds, *stationary]
    feature = None if create else registry.resolve_feature(entry, values["feature_id"])
    binding = None
    key = values["axis_id"]
    extension = get(doc, "Extension")
    if "combo" in values:
        from . import windows_combo_axis, windows_combo_pattern

        mixed_path = get(doc, "GetPathName")
        require(type(mixed_path) is str and mixed_path.strip() and not initial["modified"]
                and read_only is (not create), "expected saved clean combo part with matching access")
        guard(True)
        axis = windows_combo_axis.resolve(app, doc, seeds, values["combo"])
        reference = capture_verified_reference(app, extension, axis)
        _match(app, axis, resolve_verified_reference(extension, reference), "combo cylinder")
        guard(True)
        return windows_combo_pattern.run(ctx, values, result, guard, selection, seeds, feature, axis, reference)
    if key.startswith("e-"):
        binding = entry.entities.resolve(key, kind="face", configuration=initial["configuration"],
                                         update_stamp=initial["update_stamp"]).binding
        axis, reference = binding.face, binding.reference
        _match(app, axis, resolve_verified_reference(extension, reference), "registered face")
    else:
        axis = registry.resolve_feature(entry, key)
        reference = capture_verified_reference(app, extension, axis)
    axis_feature = axis if binding is None else None
    hole = None
    rims = {}
    owners = rim_owners(values)
    if owners:
        from . import windows_radial_chamfer as rim

        mixed_path = get(doc, "GetPathName")
        require(binding is not None and values["geometry_pattern"] is True
                and "simple_hole_id" not in values and read_only is (not create) and not initial["modified"]
                and type(mixed_path) is str and mixed_path.strip(), "unsupported rim pattern context")
        for kind, owner in owners.items():
            bevel = registry.resolve_feature(entry, values[kind+"_id"])
            require(bevel is not None, "missing "+kind+" feature")
            rims[kind] = (owner, bevel)
        guard(True)
        simple._guard(app, doc, write=False)
    elif not create or "simple_hole_id" in values:
        indices = [i for i, seed in enumerate(seeds) if _types(seed)[1] == "SketchHole"]
        if create:
            require(len(indices) == 1 and values["seed_ids"][indices[0]] == values["simple_hole_id"],
                    "explicit simple hole must match the sole SketchHole seed")
        if indices:
            mixed_path = get(doc, "GetPathName")
            require(len(indices) == 1 and len(seeds) >= 2 and not stationary and binding is not None
                    and values["geometry_pattern"] is True and read_only is (not create) and not initial["modified"]
                    and type(mixed_path) is str and mixed_path.strip(), "unsupported mixed pattern context")
            index = indices[0]
            hole = sources.pop(index)
            require(_types(hole)[0] == "SketchHole", "expected genuine simple hole")
            guard(True)
            simple._guard(app, doc, write=False)

    def observe(face, measured, *, complete, original=False):
        if rims:
            return rim.disk(app, doc, values, seeds, stationary, rims, face, binding, measured,
                            complete=complete, original=original)
        return _disk(app, doc, values, seeds, stationary, face, binding, measured,
                     complete=complete, original=original)

    def observe_rim_definitions(proof, current):
        for kind, (owner, bevel) in rims.items():
            current = rim.definition(app, doc, bevel, seeds[owner], kind, proof, result, guard, current)
        return current

    native_seeds = [*seeds, *(bevel for _, bevel in rims.values())]
    _sources(app, doc, sources, axis_feature, feature, hole=hole)
    result["before_volume_mm3"] = _volume(doc, ctx.operation)
    before = observe(axis, result["before_volume_mm3"], complete=not create, original=True)
    if create and mixed_path is not None:
        if rims:
            stable = observe_rim_definitions(before, initial)
        else:
            stable, previous = _hole_scope(app, doc, hole, 2*before["seeds"][index]["radius_mm"],
                                           guard, initial, result)
        require(dict(stable, update_stamp=initial["update_stamp"]) == initial, "seed access changed input")
        # Selection rollback invalidates the public face ID. Resolve its verified
        # persistent reference again and prove the entire disk before selecting.
        axis = resolve_verified_reference(extension, reference)
        _healthy(doc)
        _sources(app, doc, sources, None, None, hole=hole)
        refreshed = observe(axis, _volume(doc, ctx.operation), complete=False, original=True)
        _unchanged(before, refreshed, complete=False)
    settings = dict(_settings(False, 360, values["total_instances"]), EqualSpacing=True,
                    GeometryPattern=values["geometry_pattern"])
    guard(True)
    require(_count(selection) == 0, "selection changed")
    if create:
        feature = _create(app, doc, selection, axis, binding is not None, native_seeds, settings, result, guard)
        result["feature_id"] = registry.register_feature(entry, feature)
    else:
        result["rebuilt"] = False
    written = guard(not create)
    if create and mixed_path is not None:
        require(written["modified"] and written["update_stamp"] != stable["update_stamp"],
                "mixed pattern did not advance after scope preflight")
    require(_count(selection) == 0, "selection changed before access")
    _definition(app, doc, feature, reference, native_seeds, settings, result, binding is not None)
    current = guard(False)
    require(_count(selection) == 0, "selection not restored")
    require(not create or current["modified"] and current["update_stamp"] != stable["update_stamp"],
            "pattern creation did not dirty and advance the model")
    if hole is not None:
        current, evidence = _hole_scope(app, doc, hole, 2*before["seeds"][index]["radius_mm"],
                                        guard, current, result)
        require(not create or evidence == previous, "simple hole definition changed during creation")
    elif rims and not create:
        current = observe_rim_definitions(before, current)
    result["diagnostics"] = _healthy(doc)
    _sources(app, doc, sources, axis_feature, feature, hole=hole)
    resolved = resolve_verified_reference(extension, reference)
    if axis_feature is not None:
        _match(app, axis_feature, resolved, "reference axis")
    result["after_volume_mm3"] = _volume(doc, ctx.operation)
    after = observe(resolved, result["after_volume_mm3"], complete=True)
    for kind in rims:
        after[kind]["released"] = True
    _unchanged(before, after)
    require(guard(False) == current and _count(selection) == 0, "state changed during readback")
    result["verification"] = dict(after, released=True, equal_spacing=True)
    if hole is not None:
        result["verification"]["simple_hole"] = dict(
            feature_id=values["seed_ids"][index], diameter_mm=evidence["diameter_mm"],
            scope_body_count=evidence["scope_body_count"], released=True)
    return current


def execute(ctx, values, finish):
    mutation = dict.fromkeys(FLAGS, False)
    result = dict(ok=False, action=ctx.operation, mutation=mutation, cleanup_errors=[], **values)
    try:
        current = _run(ctx, values, result)
        result["ok"] = True
    except Exception as exc:
        result["error"] = _error(exc)
    if mutation["may_have_changed"]:
        try:
            ctx.entry.entities.retire_scope()
        except Exception as exc:
            result["ok"] = False
            result.setdefault("error", _error(exc))
            result["cleanup_errors"].append(dict(stage="retire-entities", error=str(exc)))
    result = finish(result, ctx)
    if result["ok"]:
        doc = result["document"]
        if (doc["document_id"] != ctx.document_id or not doc["active"]
                or doc["update_stamp"] != current["update_stamp"] or doc["modified"] != current["modified"]):
            result.update(ok=False, error=dict(type="DocumentUpdateConflict", message="pattern state changed on return"))
    return result
