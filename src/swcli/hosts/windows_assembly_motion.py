"""Read-only assembly overlap scan. Rotate detached solids in assembly coordinates."""
import math
from pathlib import Path

from ..assembly_motion import scan
from ..scan_preflight import MAX_FACES as _SOLID_SCAN_MAX_FACES
from ..assembly_motion_contract import (
    MAX_FACE_OBSERVATIONS, SCHEDULE, TRANSLATIONS, valid_instance_body_info, valid_instance_configurations,
    valid_translation, valid_translations, validate_schedule,
)
from ..gear_motion import gear_motion
from ..cylinder_gap import TOL_MM, check_gap, follower_transform, sample_transforms, unplace
from . import windows_assembly_pose as pose
from . import windows_volume_diff as volume
from . import windows_motion_peer
from .windows_interference_trace import SourceTrace
from .windows_motion_selection import SelectionGuard
from . import windows_gear_gap
from .native_trace import native_call
from .windows import _com_value
from .windows_entity_geometry import _numbers
from .windows_simple_hole_dispatch import bind_closest_point
from .windows_assembly_target_observation import instance_identity, require, require_clean_readonly, require_snapshot_document
from .windows_multibody_references import BodyCensus, confirm_census, confirm_enumerated_solid_faces, observe_census


# Keep the same cutoff for proving the chains and reusing that proof.
PAIRWISE_FACE_LIMIT = 16


def _solid_faces(app, body, faces):
    if len(faces) > PAIRWISE_FACE_LIMIT:
        # _component_inputs already verified both native chains.
        return [BodyCensus(body, faces, ())]
    return confirm_enumerated_solid_faces(app, body, faces)


def _confirm_faces(app, census, after):
    if len(census[0].faces) > PAIRWISE_FACE_LIMIT:
        old, new = census[0], after[0]
        same = pose.mates.same
        require(len(old.faces) == len(new.faces) and same(app, old.body, new.body),
                "source body or face count changed")
        for position, (prior, current) in enumerate(zip(old.faces, new.faces)):
            require(same(app, prior, current),
                    f"source face identity changed at index {position}")
    else:
        confirm_census(app, census, after)


def _placed(census, mass, component):
    matrix = component.facts["pose"]
    transform = _com_value(component.native, "Transform2")
    pose._match(_com_value(transform, "ArrayData"), matrix)
    bodies, _ = volume._copies(census, [mass], None, None)
    body, = bodies
    body._FlagAsMethod("ApplyTransform")
    require(native_call("assembly-motion", "ApplyTransform",
                        lambda: body.ApplyTransform(transform)) is True, "temporary placement failed")
    center = [1000*matrix[9+k] + sum(matrix[3*j+k]*mass["centroid_mm"][j] for j in range(3))
              for k in range(3)]
    observed = volume._mass(body, True)
    volume._verify(observed, dict(mass, centroid_mm=center))
    return body, observed


def _gap(document, fixed, moving, angle, overlap):
    if overlap:
        return dict(angle_deg=angle, gap_mm=0., points_mm=[])
    a, b, _ = volume._outputs()
    document._FlagAsMethod("ClosestDistance")
    distance = native_call("assembly-motion", "ClosestDistance",
                           lambda: document.ClosestDistance(fixed, moving, a, b))
    require(type(distance) is float, "missing native gap")
    points = []
    for value in (a.value, b.value):
        require(isinstance(value, (list, tuple)) and len(value) == 3
                and all(type(v) in (int, float) for v in value), "missing native witness")
        points.append([v*1000 for v in value])
    return dict(angle_deg=angle, gap_mm=distance*1000, points_mm=points)


def _contact_diagnostic(verify, measure, validate):
    """An independent witness can explain a kernel contradiction, never resolve it."""
    stage, evidence = "operands_before", ""
    try:
        verify()
        stage = "ClosestDistance"
        row = measure()
        distance, points = row["gap_mm"], row["points_mm"]
        evidence = f", distance_mm={distance}, points_mm={points}"
        stage = "operands_after"
        verify()
        stage = "witness_geometry"
        validate(row)
        # check_gap also accepts separated cylinders. A contact witness must
        # specifically pass its common-support branch and report zero distance.
        if distance <= TOL_MM and math.dist(*points) <= TOL_MM:
            return "; overlap=unknown, contact_witness=verified" + evidence
        stage = "nonzero_distance"
    except Exception as exc:
        # Preserve the original interference failure even for COM exceptions.
        stage += f", error={type(exc).__name__}"
    return f"; overlap=unknown, contact_witness=unknown, stage={stage}" + evidence


def _rotate(app, body, initial, params):
    rotation = volume._transform(app, params)
    body._FlagAsMethod("ApplyTransform")
    require(native_call("assembly-motion", "ApplyTransform",
                        lambda: body.ApplyTransform(rotation)) is True, "temporary rotation failed")
    volume._verify(volume._mass(body, True), initial, params)


def _face_observation(face, matrix, motion):
    # The box midpoint is only the query seed. It may be outside the trimmed face.
    box = _numbers(_com_value(face, "GetBox"), 6, "interfering face box")
    area = _com_value(face, "GetArea")
    require(type(area) is float and math.isfinite(area) and area > 0, "invalid interfering face area")
    seed = [(box[k] + box[k+3]) / 2 for k in range(3)]
    native = bind_closest_point(face, {}, "assembly-motion")
    raw = native_call("assembly-motion", "IFace2.GetClosestPointOn", lambda: native.GetClosestPointOn(*seed))
    point = [1000*x for x in _numbers(raw, 5, "interfering face XYZ/UV")[:3]]
    return dict(area_mm2=area*1e6, assembly_point_mm=point,
                part_point_mm=unplace(point, matrix, motion))


def _sample(app, modeler, census, mass, pair, angle, *, rotation_axis=(1., 0., 0.),
            pivot_mm=(0., 2., 17.), phase_deg=0., document=None, gaps=None, follower=None, moving_source=None,
            observations=None, follower_offset_mm=0., moving_translation_mm=None, sample_index=None, interference=None,
            interference_faces=False, witness_bindings=None):
    fixed, anchor = _placed(census, mass, pair[0])
    moving, initial = _placed(*(moving_source or (census, mass)), pair[1])
    secondary, params = sample_transforms(
        angle, rotation_axis=rotation_axis, pivot_mm=pivot_mm, phase_deg=phase_deg,
        follower=follower, sample_index=sample_index, follower_offset_mm=follower_offset_mm,
        moving_translation_mm=moving_translation_mm)
    if secondary:
        _rotate(app, fixed, anchor, secondary)
    _rotate(app, moving, initial, params)

    def verify_operands():
        volume._verify(volume._mass(fixed, True), anchor, secondary)
        volume._verify(volume._mass(moving, True), initial, params)

    def validate_gap(row, overlap=False):
        check_gap(row, overlap, follower=follower, poses=[c.facts["pose"] for c in pair],
                  rotation_axis=rotation_axis, pivot_mm=pivot_mm, phase_deg=phase_deg)

    try:
        if gaps is not None and document is not None and interference is None:
            pieces = volume._intersections(
                modeler, fixed, moving, diagnose_empty_hit=lambda: _contact_diagnostic(
                    verify_operands, lambda: _gap(document, fixed, moving, angle, False), validate_gap))
        elif interference is None:
            pieces = volume._intersections(modeler, fixed, moving)
        else:
            details = {}

            def observe_face(i, face):
                return _face_observation(face, pair[i].facts["pose"], (secondary, params)[i])

            pieces = volume._intersections(modeler, fixed, moving, details=details,
                                           observe_face=observe_face if interference_faces else None)
            interference[sample_index if sample_index is not None else angle] = details
    except ValueError as exc:
        pose = f"travel_deg={angle}, driver_deg={params['angle_deg']}"
        if secondary:
            pose += f", follower_deg={secondary['angle_deg']}"
        raise ValueError(f"{exc} ({pose})") from exc
    if observations is not None:
        observations[sample_index if sample_index is not None else angle] = windows_gear_gap.observe(
            angle, bool(pieces), lambda: _gap(document, fixed, moving, angle, False),
            ((census, pair[0].facts["pose"], secondary), (moving_source[0], pair[1].facts["pose"], params)),
            bindings=witness_bindings)
    if gaps is not None:
        row = _gap(document, fixed, moving, angle, bool(pieces))
        validate_gap(row, bool(pieces))
        gaps[angle] = row
    verify_operands()
    return [piece["volume_mm3"] for piece in pieces]


def scan_solids(app, document, part, angles_deg, **options):
    return _scan(app, document, part, angles_deg, cylinders=False, **options)


def scan_gear_pair(app, document, part, angles_deg, *, stamp, part_stamp, moving_part, moving_stamp,
                   fixed_component, moving_component, driver, follower, transition_divisions=1,
                   observe_gap=False, follower_offset_mm=0., adaptive_depth=0, observe_distance=False,
                   interference_details=False, interference_faces=False, trace_interference_faces=False, peer_component=None, selected_pair_only=False,
                   snapshot_pose=False, instance_configurations=None, instance_body_info=None):
    """Internal host entry. Driver is the moving component, follower the fixed one."""
    return _scan(app, document, part, angles_deg, cylinders=False, stamp=stamp, part_stamp=part_stamp,
                 moving_part=moving_part, moving_stamp=moving_stamp, fixed_component=fixed_component,
                 moving_component=moving_component, transition_divisions=transition_divisions,
                 gears=(driver, follower), observe_gap=observe_gap, observe_distance=observe_distance, follower_offset_mm=follower_offset_mm,
                 adaptive_depth=adaptive_depth, interference_details=interference_details,
                 interference_faces=interference_faces, trace_interference_faces=trace_interference_faces,
                 peer_component=peer_component,
                 selected_pair_only=selected_pair_only, snapshot_pose=snapshot_pose, instance_configurations=instance_configurations,
                 instance_body_info=instance_body_info)


def scan_cylinders(app, document, part, angles_deg, **options):
    return _scan(app, document, part, angles_deg, cylinders=True, **options)


def _scan(app, document, part, angles_deg, **options):
    guard = SelectionGuard(app) if options.get("snapshot_pose") is True else None
    try:
        return _scan_checked(app, document, part, angles_deg, selection_guard=guard, **options)
    except Exception as first:
        # Setup or the final topology check can fail before the last state().
        if guard is not None and guard.original is not None:
            try:
                pose.require_active_assembly(app, document)
                pose.mates._require_idle_edit(app, document, selection_guard=guard)
            except Exception as check:
                raise RuntimeError(f"{type(first).__name__}: {first} (selection recheck failed: {check})") from first
        raise


def _scan_checked(app, document, part, angles_deg, *, selection_guard, cylinders, stamp, part_stamp, transition_divisions=1,
          rotation_axis=(1., 0., 0.), pivot_mm=(0., 2., 17.), phase_deg=0., measure_gap=False,
          fixed_component=None, moving_component=None, follower=None, moving_part=None, moving_stamp=None,
          gears=None, observe_gap=False, follower_offset_mm=0., adaptive_depth=0, moving_translation_mm=None,
          observe_distance=False, moving_translation_schedule_mm=None, interference_details=False,
          interference_faces=False, trace_interference_faces=False, peer_component=None, selected_pair_only=False,
                   snapshot_pose=False, instance_configurations=None, instance_body_info=None):
    """Sample a named pair of copies without driving the mate solver."""
    require(type(trace_interference_faces) is bool and (not trace_interference_faces or interference_faces),
            "source traces require interference faces")
    require(type(interference_faces) is bool and (not interference_faces or interference_details),
            "face observations require interference details")
    require(type(interference_details) is bool and not (interference_details and cylinders),
            "invalid interference detail mode")
    require(type(observe_distance) is bool and not (observe_distance and (cylinders or observe_gap)),
            "invalid distance observation mode")
    if moving_translation_mm is not None:
        require(not cylinders and gears is None and valid_translation(moving_translation_mm),
                "invalid moving solid translation")
        moving_translation_mm = tuple(moving_translation_mm)
    shifts = None
    if moving_translation_schedule_mm is not None:
        require(not cylinders and gears is None and moving_translation_mm is None
                and not adaptive_depth and transition_divisions == 1
                and valid_translations(moving_translation_schedule_mm, angles_deg),
                "invalid moving translation schedule")
        shifts = tuple(map(tuple, moving_translation_schedule_mm))
    require(not cylinders or adaptive_depth == 0, "adaptive sampling requires scan-solids")
    if follower and SCHEDULE in follower:
        require(not cylinders and gears is None and not adaptive_depth and transition_divisions == 1
                and set(follower) == {SCHEDULE, "follower_axis", "follower_pivot_mm"},
                "invalid explicit follower mode")
        validate_schedule(follower[SCHEDULE], angles_deg)
    indexed = shifts is not None or bool(follower and SCHEDULE in follower)
    coupled = gears is not None or bool(follower)
    require(type(observe_gap) is bool and (not observe_gap or gears is not None)
            and type(follower_offset_mm) in (float, int) and -1000 <= follower_offset_mm <= 1000
            and (not follower_offset_mm or (not cylinders and coupled)), "invalid gear gap mode or axial offset")
    require(type(snapshot_pose) is bool and (not snapshot_pose or selected_pair_only is True),
            "pose snapshot requires explicit pair scope")
    require(type(selected_pair_only) is bool and (not selected_pair_only or
            (not cylinders and peer_component is None)), "invalid selected pair mode")
    require(peer_component is None or (not cylinders and moving_part is not None
            and type(peer_component) is str and bool(peer_component.strip())), "invalid peer component")
    named = fixed_component is not None or moving_component is not None
    require((moving_part is None) == (moving_stamp is None), "incomplete moving source")
    if not cylinders:
        require(moving_part is not None and fixed_component and moving_component and not measure_gap,
                "solid overlap requires two named sources and no gap request")
    if moving_part is not None:
        require(named and not pose.mates.same(app, part, moving_part), "expected distinct named sources")

    require(instance_configurations is None or (snapshot_pose and valid_instance_configurations(instance_configurations)),
            "two explicit instance configurations require a pose snapshot")
    require(instance_body_info is None or (snapshot_pose and valid_instance_body_info(instance_body_info)),
            "two explicit integer body flags require a pose snapshot")
    body_flags = tuple(instance_body_info) if instance_body_info is not None else None
    pins = tuple(instance_configurations) if instance_configurations is not None else None
    guard = require_snapshot_document if snapshot_pose else require_clean_readonly

    def state():
        pose.require_active_assembly(app, document)
        pose.mates._require_idle_edit(app, document, selection_guard=selection_guard)
        assembly, source = guard(document), guard(part)
        require(assembly["update_stamp"] == stamp and source["update_stamp"] == part_stamp,
                "motion input changed")
        if moving_part is not None:
            other = guard(moving_part)
            require(other["update_stamp"] == moving_stamp and Path(other["path"]) != Path(source["path"]),
                    "moving source changed or aliases fixed source")
            return assembly, source, other
        return assembly, source

    before = state()

    def instances():
        args = (app, document, part, Path(before[1]["path"]), part_stamp)
        if peer_component is not None:
            all_items = windows_motion_peer.observe(app, document, part, moving_part,
                [fixed_component, moving_component, peer_component], before, _SOLID_SCAN_MAX_FACES)
            pair = all_items[:2]
        elif selected_pair_only:
            pair = windows_motion_peer.selected(app, document, part, moving_part,
                [fixed_component, moving_component], before, snapshot_pose=snapshot_pose,
                **({"instance_configurations": pins} if pins else {}))
        elif named:
            binding = (moving_part, Path(before[2]["path"]), moving_stamp) if moving_part is not None else None
            pair = pose._named_pair(*args, [fixed_component, moving_component], moving_source=binding)
        else:
            pair = pose._pair(*args, ["cylinder-1", "cylinder-2"], False)
        censuses, originals = [], []
        for index, item in enumerate(pair):
            if cylinders:
                pose._cylinder(app, item.native, item.facts["name"])
            else:
                options = {"snapshot_pose": True} if snapshot_pose else {}
                options["pairwise_limit"] = PAIRWISE_FACE_LIMIT
                if pins:
                    options["instance_configuration"] = pins[index]
                if body_flags:
                    options["instance_body_info"] = body_flags[index]
                inputs = pose._component_inputs(app, item.native, item.facts["name"], _SOLID_SCAN_MAX_FACES, **options)
                if body_flags:
                    observed = inputs["component_body_info"]
                    require(type(observed) is int and observed == body_flags[index], "component body flag changed")
                if pins:
                    require(inputs["instance_configuration_id"] == item.facts["instance_configuration_id"],
                            "configuration ID changed during census")
                source = (part, moving_part)[index]
                require(inputs["state"] == before[index + 1] and pose.mates.same(app, inputs["source"], source),
                        "component source changed during census")
                # A different active configuration describes unrelated geometry.
                # Its document stays guarded, but only the instance body can be sampled.
                inactive = pins and pins[index] != before[index + 1]["configuration"]
                if selected_pair_only:
                    require(inputs["transform"] == item.facts["pose"], "component pose changed")
                    # An assembly feature can change the mass of a user body.
                    if not inactive and not (body_flags and body_flags[index] == 0):
                        volume._verify(volume._mass(inputs["body"], False),
                                       volume._mass(inputs["source_body"], False))
                original = None if inactive else _solid_faces(app, inputs["source_body"], inputs["source_faces"])
                if snapshot_pose:
                    originals.append(original)
                    censuses.append(_solid_faces(app, inputs["body"], inputs["body_faces"]))
                else:
                    censuses.append(original)
        if snapshot_pose:
            require(not pose.mates.same(app, censuses[0][0].body, censuses[1][0].body),
                    "selected components returned the same instance body")
        return pair, censuses, all_items if peer_component is not None else pair, originals

    pair, censuses, all_items, originals = instances()
    refs = pose._check_refs(app, document, all_items)
    sources = []
    tracer = SourceTrace(app) if trace_interference_faces else None
    witness_bindings = {} if observe_gap or observe_distance else None
    try:
        if gears is not None:
            options = gear_motion(driver=gears[0], follower=gears[1],
                                  moving_pose=pair[1].facts["pose"], fixed_pose=pair[0].facts["pose"])
            rotation_axis, pivot_mm = options["rotation_axis"], options["pivot_mm"]
            phase_deg, follower = options["phase_deg"], options["follower"]
        documents = (part,) if moving_part is None else (part, moving_part)
        for index, doc in enumerate(documents):
            census = observe_census(app, doc, faces_only=True) if cylinders else censuses[index]
            require(len(census) == 1, "expected one solid")
            mass = volume._mass(census[0].body, False)
            if cylinders:
                volume._verify(mass, dict(centroid_mm=[0., 0., 5.], volume_mm3=160*math.pi))
            sources.append((doc, census, mass))
        modeler = _com_value(app, "GetModeler")
        modeler._FlagAsMethod("CheckInterferenceBetweenTwoBodies")

        gaps = {} if measure_gap else None
        interference = {} if interference_details else None
        observations = {} if observe_gap or observe_distance else None

        face_count = 0

        def measure(angle, index=None):
            nonlocal face_count
            require(state() == before, "motion input drift")
            if snapshot_pose:
                for role, item in enumerate(pair):
                    if pins:
                        require(instance_identity(item.source, before[role + 1], item.native, pins[role])
                                == item.facts["instance_configuration_id"], "instance configuration ID changed")
                        continue
                    require(pose.mates.read(item.native, "ReferencedConfiguration") ==
                            item.facts["state"]["configuration"], "instance configuration changed")
            values = _sample(app, modeler, *sources[0][1:], pair, angle, rotation_axis=rotation_axis,
                           sample_index=index, interference=interference, interference_faces=interference_faces,
                           moving_translation_mm=shifts[index] if shifts is not None else moving_translation_mm,
                           moving_source=sources[-1][1:], observations=observations, witness_bindings=witness_bindings,
                           follower_offset_mm=follower_offset_mm,
                           pivot_mm=pivot_mm, phase_deg=phase_deg, document=document, gaps=gaps, follower=follower)

            if interference_faces:
                detail = interference[index if index is not None else angle]
                face_count += detail["fixed_face_count"] + detail["moving_face_count"]
                require(face_count <= MAX_FACE_OBSERVATIONS, "too many face observations, split the scan")
                if tracer is not None:
                    for role, side in enumerate(("fixed_faces", "moving_faces")):
                        census = originals[role] if snapshot_pose else censuses[role]
                        for face in detail[side]:
                            face["source_trace"] = tracer.observe(
                                role, pair[role], census, body_flags is not None and body_flags[role] == 0, face)
            return values

        report = scan(angles_deg, measure, volume_limit_mm3=min(item[2]["volume_mm3"] for item in sources),
                      transition_divisions=transition_divisions, adaptive_depth=adaptive_depth, indexed=indexed)
        if not cylinders:
            report["source_volumes_mm3"] = [item[2]["volume_mm3"] for item in sources]
        if follower:
            report["follower_angles_deg"] = [follower_transform(follower, row["angle_deg"], row.get("sample_index"))["angle_deg"]
                                             for row in report["samples"]]
        if gears is not None:
            report["gear_motion"] = dict(driver_teeth=gears[0].teeth, follower_teeth=gears[1].teeth,
                                         **options)
            report["driver_angles_deg"] = [row["angle_deg"] + phase_deg for row in report["samples"]]
        if moving_translation_mm is not None:
            report["moving_translation_mm"] = list(moving_translation_mm)
        if shifts is not None:
            report[TRANSLATIONS] = [list(shifts[row["sample_index"]]) for row in report["samples"]]
        if follower_offset_mm or observe_gap:
            report["follower_offset_mm"] = follower_offset_mm
        if interference is not None:
            for sample in report["samples"]:
                sample["interference"] = interference[sample["sample_index"] if indexed else sample["angle_deg"]]
        if observe_distance:
            distances = []
            for sample in report["samples"]:
                observed = observations[sample["sample_index"] if indexed else sample["angle_deg"]]
                row = {key: value for key, value in observed.items()
                       if key in ("angle_deg", "state", "distance_mm", "points_mm", "stage", "error")}
                if indexed:
                    row["sample_index"] = sample["sample_index"]
                distances.append(row)
            report["distance_observations"] = distances
        if observe_gap:
            report["gap_observations"] = [observations[row["angle_deg"]] for row in report["samples"]]
        if snapshot_pose:
            report["snapshot_pose"] = True
            if body_flags:
                report["instance_body_info"] = list(body_flags)
            if pins:
                report["instance_configurations"] = list(pins)
        if selected_pair_only:
            report["selected_pair_only"] = True
        if named:
            report["placements"] = [windows_motion_peer.placement(item) for item in pair]
        if peer_component is not None:
            report["peer_placement"] = windows_motion_peer.placement(all_items[2])
        if gaps is not None:
            ordered = [gaps[row["angle_deg"]] for row in report["samples"]]
            report.update(gaps=ordered, min_gap_index=min(range(len(ordered)), key=lambda i: ordered[i]["gap_mm"]))
        return report
    finally:
        if tracer is not None:
            tracer.bindings.clear()
        if witness_bindings is not None:
            witness_bindings.clear()
        _, late_censuses, late_all, late_originals = instances()
        pose._check_refs(app, document, late_all, previous=refs)
        for old, current in zip(all_items, late_all):
            require(old.facts == current.facts and pose.mates.same(app, old.native, current.native),
                    "component changed during motion scan")
        for index, (doc, census, mass) in enumerate(sources):
            after = observe_census(app, doc, faces_only=True) if cylinders else late_censuses[index]
            _confirm_faces(app, census, after)
            if snapshot_pose and originals[index] is not None:
                _confirm_faces(app, originals[index], late_originals[index])
            volume._verify(volume._mass(after[0].body, False), mass)
        require(state() == before, "motion input drift")
