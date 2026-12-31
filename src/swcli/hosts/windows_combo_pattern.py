"""A scoped full-turn pattern of one through loft and one through extrusion cut."""
import math

from ..combo_pattern import CUT_MAX_WALLS, CUT_MIN_WALLS, LOFT_WALLS, check_capacity, supported_wall_counts
from ..cut_end import THROUGH_ALL
from ..loft_downstream import rotate
from ..radial_pattern import CREATE, delta, dot, require
from . import windows_radial_pattern as radial
from .native_trace import native_call
from .windows import _com_value as read
from .windows_closest_points import sample_faces
from .windows_combo_clearance import prove_clearance
from .windows_cylinder_chamfer import _circle, _parallel
from .windows_edge_geometry import observe_edge_geometry
from .windows_entity_geometry import _numbers
from .windows_entity_observation import _geometry, _sequence
from .windows_entity_references import resolve_verified_reference
from .windows_feature_inspection import _types
from .windows_loft_scope import _read_scope, _verify_body
from .windows_multibody_references import capture_census, compare_census, confirm_census, observe_census
from .windows_pattern_witness import _feature_faces, _observations

_FAMILIES = ("BlendCut", "Cut")
_MASS_TOLERANCE = 1e-4
_LENGTH_TOLERANCE = 1e-6


def _sources(app, doc, seeds, pattern):
    require(tuple(_types(seed)[1] for seed in seeds) == _FAMILIES, "expected loft cut then extrusion cut")
    tree = [(feature, _types(feature)[1]) for feature in radial._list_features(app, doc)]
    seed_positions = []
    for feature, kind in zip(seeds, _FAMILIES):
        candidates = [(position, candidate) for position, (candidate, family) in enumerate(tree) if family == kind]
        require(len(candidates) == 1, "expected one native " + kind)
        position, candidate = candidates[0]
        radial._match(app, feature, candidate, kind)
        seed_positions.append(position)
    patterns = [(position, feature) for position, (feature, kind) in enumerate(tree) if kind == "CirPattern"]
    require(len(patterns) == int(pattern is not None), "unexpected circular pattern count")
    if pattern is not None:
        position, candidate = patterns[0]
        radial._match(app, pattern, candidate, "circular pattern")
        require(position > max(seed_positions), "circular pattern must follow both cuts")
    for feature in seeds if pattern is None else [*seeds, pattern]:
        flags = radial._controls(app, doc, feature)
        require(not any(flags[name] for name in ("suppressed", "rolled_back", "frozen", "equation_count",
                                                "has_design_table", "view_only")), "protected combo feature")
    definition = read(seeds[1], "GetDefinition")
    end = definition.GetEndCondition(True)
    start = read(definition, "FromType")
    require(type(end) is int and end == THROUGH_ALL and type(start) is int and start == 0
            and all(read(definition, key) is False for key in ("BothDirections", "FeatureScope", "IsThinFeature"))
            and definition.GetDraftWhileExtruding(True) is False, "expected a through-all extrusion cut")


def _loft_scope(app, doc, loft, census, body, selection, result, guard, baseline):
    require(guard(False) == baseline and radial._count(selection) == 0, "state changed before loft scope access")
    data = read(loft, "GetDefinition")
    bodies = [row.body for row in census]
    scope = {"target_body_index": radial._unique(app, body, bodies)}
    result["mutation"].update(selection_access_attempted=True, may_have_changed=True)
    require(native_call("combo-loft", "AccessSelections", lambda: data.AccessSelections(doc, radial._null_dispatch()))
            is True, "loft scope access failed")
    with radial._restore(result, "ReleaseComboLoftScope", lambda: read(data, "ReleaseSelectionAccess")):
        _read_scope(data, scope)
        _verify_body(app, doc, data, bodies, scope, [])
    restored = guard(False)
    require(dict(restored, update_stamp=baseline["update_stamp"]) == baseline and radial._count(selection) == 0,
            "loft selection access did not restore the document")
    return restored


def _mass(row):
    raw = _numbers(row.body.GetMassProperties(1.), 12, "combo body mass properties")
    measured = dict(face_count=len(row.faces), centroid_mm=[v*1000 for v in raw[:3]],
                    volume_mm3=raw[3]*1e9, area_mm2=raw[4]*1e6)
    require(all(math.isfinite(v) for v in [*measured["centroid_mm"], measured["volume_mm3"], measured["area_mm2"]])
            and measured["volume_mm3"] > 0 and measured["area_mm2"] > 0, "invalid combo body mass properties")
    return measured


def _side(app, cap, edge, faces):
    adjacent = _sequence(read(edge, "GetTwoAdjacentFaces2"), "cap edge adjacent faces")
    require(len(adjacent) == 2, "cap edge must have two adjacent faces")
    return radial._unique(app, adjacent[1-radial._unique(app, cap, adjacent)], faces)


def _cap(app, cap, faces, outer, expected, center, direction, radius):
    loops = _sequence(read(cap, "GetLoops"), "combo cap loops")
    count = read(cap, "GetLoopCount")
    require(type(count) is int and count == len(loops) == 1+len(expected), "unexpected combo cap loop count")
    appeared = set()
    perimeter = 0
    cap_edges = []
    for loop in loops:
        outer_loop = read(loop, "IsOuter")
        edges = _sequence(read(loop, "GetEdges"), "combo cap loop edges")
        number = read(loop, "GetEdgeCount")
        require(type(outer_loop) is bool and type(number) is int and number == len(edges)
                and (number == 1 if outer_loop else CUT_MIN_WALLS <= number <= CUT_MAX_WALLS),
                "unexpected combo cap loop boundary")
        require(all(not radial._pair(app, edge, prior) for edge in edges for prior in cap_edges)
                and all(not radial._pair(app, edge, prior) for i, edge in enumerate(edges) for prior in edges[:i]),
                "duplicate cap boundary edge")
        cap_edges.extend(edges)
        sides = [_side(app, cap, edge, faces) for edge in edges]
        if outer_loop:
            require(sides == [outer], "cap perimeter does not join the outer cylinder")
            circle = _circle(observe_edge_geometry(edges[0]))
            require(_parallel(circle["axis_direction"], direction) and math.dist(circle["center_mm"], center)
                    <= _LENGTH_TOLERANCE and abs(circle["radius_mm"]-radius) <= _LENGTH_TOLERANCE,
                    "incorrect cylindrical perimeter")
            perimeter += 1
        else:
            key = frozenset(sides)
            require(len(key) == number and key in expected and key not in appeared, "cap opening does not bind its walls")
            if number != LOFT_WALLS:
                require(all(read(read(edge, "GetCurve"), "IsLine") is True for edge in edges),
                        "variable-wall through cut requires a polygonal cap opening")
            appeared.add(key)
    require(perimeter == 1 and appeared == expected, "incomplete combo cap openings")


def _cylinder(app, target, axis, groups, origin, direction, radius):
    faces = target.faces
    outer = radial._unique(app, axis, faces)
    all_walls = set().union(*groups)
    require(len(all_walls) == sum(map(len, groups)) and outer not in all_walls and len(faces) == len(all_walls)+3,
            "combo target is not one cylindrical stock with proven openings")
    axis_row = _geometry(axis)
    cylinder = axis_row["surface_geometry"].get("cylinder")
    require(cylinder is not None and _parallel(cylinder["axis_direction"], direction)
            and abs(cylinder["radius_mm"]-radius) <= _LENGTH_TOLERANCE, "combo axis is not the expected cylinder")
    offset = delta(cylinder["axis_point_mm"], origin)
    require(math.dist(offset, [dot(offset, direction)*v for v in direction]) <= _LENGTH_TOLERANCE,
            "combo axis line changed")
    caps = []
    for i, face in enumerate(faces):
        if i == outer or i in all_walls:
            continue
        plane = _geometry(face)["surface_geometry"].get("plane")
        require(plane is not None, "expected a planar end cap")
        level = dot(delta(plane["point_mm"], origin), direction)
        caps.append((level, face, plane["outward_normal"]))
    caps.sort(key=lambda row: row[0])
    depth = caps[1][0]-caps[0][0]
    require(depth > _LENGTH_TOLERANCE and abs(axis_row["area_mm2"]-math.tau*radius*depth) <= _MASS_TOLERANCE,
            "incomplete outer cylinder")
    expected = {frozenset(group) for group in groups}
    for (level, face, normal), sign in zip(caps, (-1, 1)):
        require(math.dist(normal, [sign*v for v in direction]) <= 1e-8, "end cap is not perpendicular to the axis")
        center = [p+level*v for p, v in zip(origin, direction)]
        _cap(app, face, faces, outer, expected, center, direction, radius)
    return caps[0][0], caps[1][0]


def _openings(target, instance, combo, bands, count):
    origin, direction, radius = (combo[f"axis_{key}"] for key in ("origin_mm", "direction", "radius_mm"))
    points = [rotate(point, origin, direction, instance["instance"], count) for point in combo["opening_points_mm"]]
    tolerance = combo["wall_tolerance_mm"]
    for point in points:
        offset = delta(point, origin)
        level = dot(offset, direction)
        require(bands[0]+tolerance < level < bands[1]-tolerance
                and math.dist(offset, [level*v for v in direction]) < radius-tolerance,
                "opening witness is outside the cylindrical stock")
    samples = sample_faces([target], points, normals=True)
    rows = []
    groups = instance["walls"][:LOFT_WALLS], instance["walls"][LOFT_WALLS:]
    for group, row in zip(groups, samples):
        walls = {item["face_index"] for item in group}
        distance = row["distance_mm"]
        require(row["face_index"] in walls and distance > tolerance
                and row["normal_projection_mm"] >= distance*(1-1e-5), "opening witness is obstructed or incorrectly bound")
        rows.append(dict(input_mm=row["input_mm"], distance_mm=distance))
    return rows


def _inspect(app, doc, seeds, pattern, axis, values):
    census = observe_census(app, doc, faces_only=True)
    body = read(axis, "GetBody")
    target = census[radial._unique(app, body, [row.body for row in census])]
    controls = [row for row in census if row is not target]
    combo, count = values["combo"], values["total_instances"]
    origin, direction, radius = (combo[f"axis_{key}"] for key in ("origin_mm", "direction", "radius_mm"))
    seed_faces = [_feature_faces(app, seed, target) for seed in seeds]
    counts = [len(group) for group in seed_faces]
    require(supported_wall_counts(counts) and counts == [len(group) for group in combo["seed_wall_points_mm"]],
            "native wall count differs from combo witnesses")
    pattern_faces = _feature_faces(app, pattern, target) if pattern is not None else None
    instances, copies = _observations(target, seed_faces, pattern_faces, origin, direction, count,
                                     combo["seed_wall_points_mm"], combo["wall_tolerance_mm"])
    require(pattern_faces is None or copies == pattern_faces, "native pattern has unwitnessed faces")
    wall_groups = [{row["face_index"] for row in group} for item in instances
                   for group in (item["walls"][:LOFT_WALLS], item["walls"][LOFT_WALLS:])]
    bands = _cylinder(app, target, axis, wall_groups, origin, direction, radius)
    owners = {index: seed for seed, group in zip(seeds, seed_faces) for index in group}
    owners.update({index: pattern for index in copies})
    for index, feature in owners.items():
        radial._match(app, read(target.faces[index], "GetFeature"), feature, "native wall owner")
    for item in instances:
        item["openings"] = _openings(target, item, combo, bands, count)
    stock = math.pi*radius**2*(bands[1]-bands[0])
    control_mass = [_mass(row) for row in controls]
    proof = dict(axis_origin_mm=origin, axis_direction=direction, axis_radius_mm=radius,
                 target_face_count=len(target.faces), seed_kinds=list(_FAMILIES),
                 seed_face_indices=[sorted(group) for group in seed_faces],
                 pattern_face_indices=sorted(pattern_faces or ()), copied_face_indices=sorted(copies),
                 unwitnessed_pattern_face_indices=[], instances=instances, control_bodies=control_mass)
    confirm_census(app, census, observe_census(app, doc, faces_only=True))
    return proof, target, controls, census, [[target.faces[i] for i in sorted(group)] for group in seed_faces], stock


def _same_controls(app, before, after, prior_rows, current_rows):
    confirm_census(app, before, after)
    for row, old in zip(before, prior_rows):
        new = current_rows[radial._unique(app, row.body, [current.body for current in after])]
        require(new["face_count"] == old["face_count"]
                and math.dist(new["centroid_mm"], old["centroid_mm"]) <= _LENGTH_TOLERANCE
                and all(abs(new[key]-old[key]) <= _MASS_TOLERANCE for key in ("volume_mm3", "area_mm2")),
                "control body geometry changed")


def _same_seed_walls(before, after):
    before, after = (proof["instances"][0]["walls"] for proof in (before, after))
    for old, new in zip(before, after):
        require(abs(old["area_mm2"]-new["area_mm2"]) <= _MASS_TOLERANCE
                and all(math.dist(a["point_mm"], b["point_mm"]) <= _LENGTH_TOLERANCE
                        and math.dist(a["outward_normal"], b["outward_normal"]) <= 1e-5
                        for a, b in zip(old["samples"], new["samples"])), "original seed wall changed")


def run(ctx, values, result, guard, selection, seeds, feature, axis, reference):
    """Use a bound document/axis from radial and retain its normal failure surface."""
    app, doc = ctx.app, ctx.entry.document
    create = ctx.operation == CREATE
    combo, count = values["combo"], values["total_instances"]
    origin, direction, radius = (combo[f"axis_{key}"] for key in ("origin_mm", "direction", "radius_mm"))
    stable = guard(True)

    def guarded(strict):
        current = guard(False)
        require(not strict or current == stable, "combo model changed before operation")
        return current

    extension = read(doc, "Extension")
    require(radial._count(selection) == 0, "empty combo selection required")
    radial._healthy(doc)
    _sources(app, doc, seeds, feature)
    before, target, controls, census, faces, stock = _inspect(app, doc, seeds, feature, axis, values)
    check_capacity(sum(map(len, faces)), count, sum(len(row.faces) for row in controls))
    control_refs = capture_census(app, extension, controls) if create else None
    volume = result["before_volume_mm3"] = _mass(target)["volume_mm3"]
    expected = combo["expected_after_volume_mm3"]
    forecast = stock-count*(stock-volume) if create else volume
    require(0 < expected < stock and (not create or expected < volume)
            and abs(forecast-expected) <= _MASS_TOLERANCE, "expected combo target volume differs")
    clearance = prove_clearance(app, doc, target.body, faces, origin, direction, count, radius_mm=radius)
    guarded(True)
    settings = dict(radial._settings(False, 360, count), EqualSpacing=True, GeometryPattern=True)
    if create:
        stable = _loft_scope(app, doc, seeds[0], census, target.body, selection, result, guard, stable)
        axis = resolve_verified_reference(extension, reference)
        refreshed, live_target, live_controls, live_census, live_faces, live_stock = _inspect(
            app, doc, seeds, None, axis, values)
        confirm_census(app, census, live_census)
        _same_controls(app, controls, live_controls, before["control_bodies"], refreshed["control_bodies"])
        _same_seed_walls(before, refreshed)
        require(abs(live_stock-stock) <= _MASS_TOLERANCE
                and abs(_mass(live_target)["volume_mm3"]-volume) <= _MASS_TOLERANCE,
                "combo stock or volume changed after loft access")
        clearance = prove_clearance(app, doc, live_target.body, live_faces, origin, direction, count, radius_mm=radius)
        guarded(True)
        require(radial._count(selection) == 0, "selection changed before combo creation")
        feature = radial._create(app, doc, selection, axis, True, seeds, settings, result, guarded)
        result["feature_id"] = ctx.documents.register_feature(ctx.entry, feature)
    else:
        result["rebuilt"] = False
    current = guarded(not create)
    require(not create or (current["modified"] and current["update_stamp"] != stable["update_stamp"]),
            "combo creation did not dirty and advance the model")
    require(radial._count(selection) == 0, "selection changed before combo definition")
    radial._definition(app, doc, feature, reference, seeds, settings, result, True)
    current = guard(False)
    require(radial._count(selection) == 0, "combo definition did not restore selection")
    axis = resolve_verified_reference(extension, reference)
    live = observe_census(app, doc, faces_only=True)
    # Creating the copies changes the body topology. Bind its successor through
    # the original persistent cylinder, then require stable identity across scope access.
    owner = read(axis, "GetBody")
    successor = live[radial._unique(app, owner, [row.body for row in live])]
    if not create:
        radial._match(app, successor.body, target.body, "unchanged combo target")
    current = _loft_scope(app, doc, seeds[0], live, successor.body, selection, result, guard, current)
    axis = resolve_verified_reference(extension, reference)
    radial._match(app, read(axis, "GetBody"), successor.body, "combo target body")
    _sources(app, doc, seeds, feature)
    proof, final, remaining, _, _, final_stock = _inspect(app, doc, seeds, feature, axis, values)
    if create:
        # Body handles may be replaced even for unaffected solids. Resolve every
        # original body and face, then compare mass data in original order.
        mapping = compare_census(app, extension, control_refs, remaining, bidirectional=True)
        controls = [remaining[item["body"]] for item in mapping]
    _same_controls(app, controls, remaining, before["control_bodies"], proof["control_bodies"])
    _same_seed_walls(before, proof)
    require(abs(final_stock-stock) <= _MASS_TOLERANCE, "combo stock changed")
    final_volume = result["after_volume_mm3"] = _mass(final)["volume_mm3"]
    require(abs(final_volume-expected) <= _MASS_TOLERANCE, "combo target volume differs after pattern")
    result["diagnostics"] = radial._healthy(doc)
    require(guard(False) == current and radial._count(selection) == 0 and not result["cleanup_errors"],
            "document changed during combo readback")
    result["verification"] = dict(proof, update_stamp=current["update_stamp"], clearance=clearance,
                                  scope=dict(loft_explicit=True, loft_released=True, cut_through_all=True))
    return current
