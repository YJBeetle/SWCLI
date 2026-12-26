"""Public contract for sampled overlap on two component instances."""
import math
import re

from .assembly_pose_profiles import rigid
from .assembly_motion import _collect, validate_grid
from .cylinder_gap import check_gap, sample_transforms, unplace, TOL_MM
from .entity_contracts import _object
from .interference_trace import TRACE, TOL_MM as FACE_TOL_MM, validate_trace
from .gear_motion import LocalGear, gear_motion, gear_ratio
from .sample_comparison import DOC, _array

OP = "assembly.scan-cylinders"
SOLIDS = "assembly.scan-solids"
SOLID_PROFILE = "named-solid-pair"
PROFILE = "x24-virtual-x-pivot-0-2-17-mm"
ANGLE = {"type": "number", "minimum": -3600, "maximum": 3600}
CUSTOM = "x24-virtual-assembly-axis"
MOTION = {
    "rotation_axis": _array({"type": "number", "minimum": -1, "maximum": 1}, 3, 3),
    "pivot_mm": _array({"type": "number", "minimum": -1000, "maximum": 1000}, 3, 3),
    "phase_deg": {"type": "number", "minimum": -360, "maximum": 360},
}
STAMP = {"type": "integer", "minimum": 0}
PARAMETERS = {
    "part_document_id": DOC, "part_update_stamp": STAMP,
    "angles_deg": _array(ANGLE, 1, 361),
    "transition_divisions": {"type": "integer", "minimum": 1, "maximum": 32},
}
INDEX = {"type": "integer", "minimum": 0, "maximum": 488}
NAMED = "x24-named-cylinder-pair"
NAME = {"type": "string", "minLength": 1, "maxLength": 255}
ROLES = {"fixed_component": NAME, "moving_component": NAME}
PLACEMENT = _object(dict(name=NAME, transform=_array({"type": "number"}, 16, 16),
                         configuration={"type": "string", "minLength": 1},
                         reference_sha256={"type": "string", "pattern": "^[a-f0-9]{64}$", "maxLength": 64}))
PLACEMENTS = {"placements": _array(PLACEMENT, 2, 2)}
FOLLOWER = {
    "follower_axis": MOTION["rotation_axis"], "follower_pivot_mm": MOTION["pivot_mm"],
    "follower_ratio": {"type": "number", "minimum": -100, "maximum": 100},
    "follower_phase_deg": MOTION["phase_deg"],
}
COUPLED = {"follower_angles_deg": _array({"type": "number"}, 1, 489)}
SECOND_SOURCE = {"moving_part_document_id": DOC, "moving_part_update_stamp": STAMP}
OPTIONS = {**SECOND_SOURCE, **MOTION, **ROLES, **FOLLOWER, "measure_gap": {"type": "boolean"}}
OPERATIONS = (OP, SOLIDS)
GEAR = _object(dict(teeth={"type": "integer", "minimum": 1, "maximum": 1000},
                    axis=MOTION["rotation_axis"], pivot_mm=MOTION["pivot_mm"], phase_deg=MOTION["phase_deg"]))
GEARS = {"driver_gear": GEAR, "follower_gear": GEAR}
SCAN_OPTIONS = {
    "adaptive_depth": {"type": "integer", "minimum": 1, "maximum": 12},
    "follower_offset_mm": {"type": "number", "minimum": -1000, "maximum": 1000},
}
ADAPTIVE_RESULT = {
    "midpoint_probe_count": {"type": "integer", "minimum": 0, "maximum": 128},
    "continuous_clearance_verified": {"type": "boolean", "const": False},
}
DRIVER_ANGLES = {"driver_angles_deg": COUPLED["follower_angles_deg"]}
DISTANCE_ROW = _object({
    "angle_deg": ANGLE,
    "state": {"type": "string", "enum": ["overlap", "unknown", "zero_witness", "positive_witness"]},
    "distance_mm": {"type": ["number", "null"], "minimum": 0},
    "points_mm": _array(_array({"type": "number"}, 3, 3), 0, 2),
})
DISTANCE_ROW["properties"].update(
    sample_index=INDEX,
    stage={"type": "string", "enum": ["ClosestDistance", "fixed", "moving"]},
    error=_object({"type": {"type": "string", "minLength": 1}, "message": {"type": "string"}}))
DISTANCE_RESULT = {"distance_observations": _array(DISTANCE_ROW, 1, 489)}
SCHEDULE = "follower_schedule_deg"
TRANSLATIONS = "moving_translation_schedule_mm"
SOLID_OPTIONS = {"instance_body_info": _array({"type": "integer", "enum": [0, 1]}, 2, 2),
                 "instance_configurations": _array(NAME, 2, 2),
                 "peer_component": NAME, "selected_pair_only": {"type": "boolean", "const": True},
                 "snapshot_pose": {"type": "boolean", "const": True},
                 "trace_interference_faces": {"type": "boolean"},
                 "interference_faces": {"type": "boolean"},
                 "interference_details": {"type": "boolean"},
                 TRANSLATIONS: _array(MOTION["pivot_mm"], 1, 361),
                 SCHEDULE: PARAMETERS["angles_deg"], "observe_distance": {"type": "boolean"}, "moving_translation_mm": MOTION["pivot_mm"],
                 **SECOND_SOURCE, **MOTION, **ROLES, **FOLLOWER, **GEARS, **SCAN_OPTIONS}
SOLID_REQUIRED = ("part_document_id", "part_update_stamp", "angles_deg", *SECOND_SOURCE, *ROLES)
SOLID_MODES = [{"if": {"required": ["instance_body_info"]}, "then": {"required": ["snapshot_pose"]}},
               {"if": {"required": ["instance_configurations"]}, "then": {"required": ["snapshot_pose"]}},
               {"not": {"required": ["selected_pair_only", "peer_component"]}},
               {"if": {"required": ["snapshot_pose"]}, "then": {"required": ["selected_pair_only"]}},
               {"if": {"required": ["trace_interference_faces"], "properties": {"trace_interference_faces": {"const": True}}},
                "then": {"required": ["interference_faces"], "properties": {"interference_faces": {"const": True}}}},
               {"if": {"required": ["interference_faces"], "properties": {"interference_faces": {"const": True}}},
                "then": {"required": ["interference_details"], "properties": {"interference_details": {"const": True}}}},
               {"oneOf": [
    {"required": ["rotation_axis", "pivot_mm"], "not": {"anyOf": [{"required": [k]} for k in GEARS]},
     "if": {"required": ["follower_offset_mm"]},
     "then": {"required": ["follower_axis", "follower_pivot_mm"],
              "oneOf": [{"required": ["follower_ratio"]}, {"required": [SCHEDULE]}]}},
    {"required": list(GEARS), "not": {"anyOf": [{"required": [k]} for k in (*MOTION, *FOLLOWER, SCHEDULE, TRANSLATIONS, "moving_translation_mm")]}},
]}, {"if": {"required": ["adaptive_depth"]},
     "then": {"properties": {"transition_divisions": {"const": 1}}}},
    {"if": {"required": [TRANSLATIONS]},
     "then": {"properties": {"transition_divisions": {"const": 1}},
              "not": {"anyOf": [{"required": [k]} for k in ("moving_translation_mm", "adaptive_depth")]}}},
    {"if": {"required": [SCHEDULE]},
     "then": {"required": ["follower_axis", "follower_pivot_mm"],
              "properties": {"transition_divisions": {"const": 1}},
              "not": {"anyOf": [{"required": [key]} for key in
                                ("follower_ratio", "follower_phase_deg", "adaptive_depth")]}}}]
SOLID_VOLUMES = {"source_volumes_mm3": _array({"type": "number", "exclusiveMinimum": 0}, 2, 2)}
GAP = _object(dict(angle_deg=ANGLE, gap_mm={"type": "number", "minimum": 0},
                   points_mm=_array(_array({"type": "number"}, 3, 3), 0, 2)))
GAP_FIELDS = {"gaps": _array(GAP, 1, 489), "min_gap_index": INDEX}
BRACKET = {**_array(ANGLE, 2, 2), "type": ["array", "null"]}
SAMPLE = _object(dict(angle_deg=ANGLE, overlap_mm3={"type": "number", "minimum": 0},
                      piece_count={"type": "integer", "minimum": 0, "maximum": 256}))
INTERFERENCE = _object({
    "fixed_face_count": {"type": "integer", "minimum": 0},
    "moving_face_count": {"type": "integer", "minimum": 0},
    "pieces": _array(_object({"volume_mm3": {"type": "number", "exclusiveMinimum": 0},
                              "centroid_mm": _array({"type": "number"}, 3, 3)}), 0, 256),
})
MAX_FACE_OBSERVATIONS = 4096
FACE_OBSERVATION = _object({
    "area_mm2": {"type": "number", "exclusiveMinimum": 0},
    "assembly_point_mm": _array({"type": "number"}, 3, 3),
    "part_point_mm": _array({"type": "number"}, 3, 3),
})
FACE_OBSERVATION["properties"]["source_trace"] = TRACE
for side in ("fixed", "moving"):
    INTERFERENCE["properties"][side + "_faces"] = _array(FACE_OBSERVATION, 0, 128)
SOLID_SAMPLE = {**SAMPLE, "properties": {**SAMPLE["properties"], "sample_index": INDEX,
                                        "interference": INTERFERENCE}}
RUN = _object(dict(first_index=INDEX, last_index=INDEX, peak_index=INDEX, entry_deg=BRACKET, exit_deg=BRACKET))
FIELDS = {
    **PARAMETERS, "profile": {"type": "string", "enum": [PROFILE, CUSTOM, NAMED]}, "assembly_update_stamp": STAMP,
    "samples": _array(SAMPLE, 1, 489), "hit_runs": _array(RUN, 0, 245),
    "first_hit_index": {**INDEX, "type": ["integer", "null"]},
    "peak_index": {**INDEX, "type": ["integer", "null"]},
    "added_sample_count": {"type": "integer", "minimum": 0, "maximum": 128},
}


def motion_params(params):
    if not MOTION.keys() & params.keys():
        return {}
    if ("rotation_axis" in params) != ("pivot_mm" in params):
        raise ValueError("rotation_axis and pivot_mm must be supplied together")
    axis = params.get("rotation_axis", [1., 0., 0.])
    pivot = params.get("pivot_mm", [0., 2., 17.])
    phase = params.get("phase_deg", 0.)
    if (not all(math.isfinite(x) for x in [*axis, *pivot, phase])
            or abs(math.hypot(*axis) - 1.) > 1e-10):
        raise ValueError("finite assembly coordinates and a unit rotation axis required")
    return dict(rotation_axis=axis, pivot_mm=pivot, phase_deg=phase)


def selected_roles(params):
    if not ROLES.keys() & params.keys():
        return {}
    keys = (*ROLES, "peer_component") if "peer_component" in params else tuple(ROLES)
    names = [params.get(k) for k in keys]
    if (any(not isinstance(n, str) or len(n) > NAME["maxLength"] or not n.strip() or n.strip() != n or not n.isprintable()
            or "/" in n or "\\" in n for n in names) or len({name.casefold() for name in names}) != len(names)):
        raise ValueError("specify distinct top-level component names for every role")
    return {key: params[key] for key in ROLES}


def validate_schedule(schedule, angles):
    if (not isinstance(schedule, list) or len(schedule) != len(angles)
            or any(type(a) not in (float, int) or not -3600 <= a <= 3600 for a in schedule)):
        raise ValueError("provide one finite follower angle within ±3600 degrees per driver sample")


def follower_params(params):
    if SCHEDULE in params:
        if (not selected_roles(params) or not {"follower_axis", "follower_pivot_mm"} <= params.keys()
                or {"follower_ratio", "follower_phase_deg", "adaptive_depth", *GEARS} & params.keys()
                or params.get("transition_divisions", 1) != 1):
            raise ValueError("explicit follower angles require a follower axis and pivot without ratio, follower phase or refinement")
        validate_schedule(params[SCHEDULE], params["angles_deg"])
        motion_params(dict(rotation_axis=params["follower_axis"], pivot_mm=params["follower_pivot_mm"]))
        return {key: params[key] for key in ("follower_axis", "follower_pivot_mm", SCHEDULE)}
    if not FOLLOWER.keys() & params.keys():
        return {}
    if not selected_roles(params) or not all(k in params for k in ("follower_axis", "follower_pivot_mm", "follower_ratio")):
        raise ValueError("coupled motion requires both component names, follower axis, pivot and signed ratio")
    ratio = params["follower_ratio"]
    if not 0.001 <= abs(ratio) <= 100:
        raise ValueError("expected a nonzero signed follower ratio of magnitude 0.001 to 100")
    phase = params.get("follower_phase_deg", 0.)
    motion_params(dict(rotation_axis=params["follower_axis"], pivot_mm=params["follower_pivot_mm"], phase_deg=phase))
    return dict(follower_axis=params["follower_axis"], follower_pivot_mm=params["follower_pivot_mm"],
                follower_ratio=ratio, follower_phase_deg=phase)


def validate_solid_mode(params):
    if GEARS.keys() & params.keys():
        if any(k in params for k in (*MOTION, *FOLLOWER)):
            raise ValueError("local gears cannot be combined with assembly axes, phases or ratio")
    elif not {"rotation_axis", "pivot_mm"} <= params.keys():
        raise ValueError("provide both assembly rotation_axis and pivot_mm or both local gears")


def gear_params(params):
    if not GEARS.keys() & params.keys():
        return {}
    if not GEARS.keys() <= params.keys():
        raise ValueError("both local gears required")
    driver, follower = (LocalGear(**params[key]) for key in GEARS)
    gear_ratio(driver, follower)
    return dict(driver=driver, follower=follower)


def valid_translation(vector):
    return (isinstance(vector, list) and len(vector) == 3
            and all(type(v) in (int, float) and -1000 <= v <= 1000 for v in vector))


def valid_translations(rows, angles):
    return isinstance(rows, list) and len(rows) == len(angles) and all(valid_translation(row) for row in rows)


def has_schedule(params):
    return SCHEDULE in params or TRANSLATIONS in params


def valid_instance_body_info(values):
    return (isinstance(values, list) and len(values) == 2
            and all(type(value) is int and value in (0, 1) for value in values))


def valid_instance_configurations(names):
    return (isinstance(names, list) and len(names) == 2
            and all(type(n) is str and n.strip() and len(n) <= 255 and "\x00" not in n for n in names))


def validate_request(params, document_id, stamp):
    if "instance_body_info" in params and (
            params.get("snapshot_pose") is not True or not valid_instance_body_info(params["instance_body_info"])):
        raise ValueError("instance_body_info requires a snapshot and two integer body flags (0 or 1)")
    if "instance_configurations" in params and (
            params.get("snapshot_pose") is not True or not valid_instance_configurations(params["instance_configurations"])):
        raise ValueError("instance_configurations requires a snapshot and two explicit configuration names")
    if "selected_pair_only" in params and (
            params["selected_pair_only"] is not True or "peer_component" in params):
        raise ValueError("selected_pair_only requires true and excludes peer_component")
    if "snapshot_pose" in params and (
            params["snapshot_pose"] is not True or params.get("selected_pair_only") is not True):
        raise ValueError("snapshot_pose requires both snapshot_pose and selected_pair_only to be true")
    if params.get("trace_interference_faces") and not params.get("interference_faces"):
        raise ValueError("source traces require interference faces")
    if params.get("interference_faces") and not params.get("interference_details"):
        raise ValueError("face observations require interference details")
    if TRANSLATIONS in params and ({"moving_translation_mm", "adaptive_depth", *GEARS} & params.keys()
            or params.get("transition_divisions", 1) != 1
            or not valid_translations(params[TRANSLATIONS], params["angles_deg"])):
        raise ValueError("provide one XYZ shift per angle without constant translation, local gears or refinement")
    if "moving_translation_mm" in params and (GEARS.keys() & params.keys()
            or not valid_translation(params["moving_translation_mm"])):
        raise ValueError("expected three finite assembly translations in ±1000 mm without local gears")
    if (not isinstance(document_id, str) or not re.fullmatch(DOC["pattern"], document_id)
            or document_id == params["part_document_id"] or type(stamp) is not int or stamp < 0
            or type(params["part_update_stamp"]) is not int):
        raise ValueError("distinct assembly and part IDs with current stamps required")
    roles = selected_roles(params)
    if SECOND_SOURCE.keys() & params.keys():
        if (not roles or not SECOND_SOURCE.keys() <= params.keys()
                or params["moving_part_document_id"] in (document_id, params["part_document_id"])
                or type(params["moving_part_update_stamp"]) is not int):
            raise ValueError("separate moving source requires named roles, distinct document and current stamp")
    if "adaptive_depth" in params and (type(params["adaptive_depth"]) is not int
                                       or params.get("transition_divisions", 1) != 1):
        raise ValueError("integer adaptive depth requires transition_divisions=1")
    if "follower_offset_mm" in params and not math.isfinite(params["follower_offset_mm"]):
        raise ValueError("expected finite axial offset")
    gears = gear_params(params)
    follower = follower_params(params)
    if "follower_offset_mm" in params and not (gears or follower):
        raise ValueError("axial offset requires a coupled follower")
    motion_params(params)
    validate_grid(params["angles_deg"], params.get("transition_divisions", 1), indexed=has_schedule(params))


def _validate_distances(result):
    if not result.get("observe_distance"):
        if "distance_observations" in result:
            raise ValueError("unexpected distance observations")
        return
    rows = result.get("distance_observations", [])
    if len(rows) != len(result["samples"]):
        raise ValueError("missing distance observations")
    for sample, row in zip(result["samples"], rows):
        state, distance, points = row["state"], row["distance_mm"], row["points_mm"]
        if (row.get("sample_index") != sample.get("sample_index")
                or row["angle_deg"] != sample["angle_deg"]
                or bool(sample["piece_count"]) != (state == "overlap")
                or any((k in row) != (state == "unknown") for k in ("stage", "error"))):
            raise ValueError("distance state does not match sample")
        if state in ("unknown", "overlap"):
            if distance is not None or points:
                raise ValueError("unexpected witness for unavailable distance")
        elif (distance is None or not math.isfinite(distance) or (distance == 0) != (state == "zero_witness")
              or len(points) != 2 or not all(math.isfinite(x) for p in points for x in p)
              or abs(math.dist(*points) - distance) > TOL_MM):
            raise ValueError("inconsistent distance witness")


def _validate_interference(row, result, motion, follower):
    requested = result.get("interference_details", False)
    observe_faces = result.get("interference_faces", False)
    if ("interference" in row) != requested:
        raise ValueError("missing or unexpected interference details")
    if not requested:
        return
    detail = row["interference"]
    if observe_faces:
        index = row.get("sample_index")
        shift = result[TRANSLATIONS][index] if TRANSLATIONS in result else result.get("moving_translation_mm")
        transforms = sample_transforms(
            row["angle_deg"], **motion, follower=follower, sample_index=index,
            follower_offset_mm=result.get("follower_offset_mm", 0.), moving_translation_mm=shift)
    for role, side in enumerate(("fixed", "moving")):
        key = side + "_faces"
        if (key in detail) != observe_faces:
            raise ValueError("missing or unexpected face observations")
        if observe_faces:
            if len(detail[key]) != detail[side + "_face_count"]:
                raise ValueError("inconsistent interfering face count")
            for face in detail[key]:
                if not all(math.isfinite(x) for x in (face["area_mm2"], *face["assembly_point_mm"], *face["part_point_mm"])):
                    raise ValueError("invalid face observation")
                local = unplace(face["assembly_point_mm"], result["placements"][role]["transform"], transforms[role])
                if not math.dist(local, face["part_point_mm"]) <= FACE_TOL_MM:
                    raise ValueError(f"{side} face coordinates disagree with sampled component pose")
                validate_trace(result, role, face)
    pieces = detail["pieces"]
    if len(pieces) != row["piece_count"] or (not pieces and (detail["fixed_face_count"] or detail["moving_face_count"])):
        raise ValueError("inconsistent interference counts")
    for piece in pieces:
        if (not 0 < piece["volume_mm3"] <= row["overlap_mm3"]
                or not all(math.isfinite(x) for x in piece["centroid_mm"])):
            raise ValueError("invalid interference mass properties")
    if math.fsum(piece["volume_mm3"] for piece in pieces) != row["overlap_mm3"]:
        raise ValueError("interference volumes do not sum to overlap")


def validate_result(result):
    solids = result["action"] == SOLIDS
    if not result["ok"]:
        if "peer_placement" in result or any(result.keys() & group.keys() for group in (
                SOLID_OPTIONS, DRIVER_ANGLES, SOLID_VOLUMES, FIELDS, OPTIONS, GAP_FIELDS,
                PLACEMENTS, COUPLED, ADAPTIVE_RESULT, DISTANCE_RESULT)):
            raise ValueError("failed scan must not report samples or conclusions")
        return
    doc = result["document"]
    validate_request(result, doc["document_id"], doc["update_stamp"])
    if (doc["type"] != 2 or doc["modified"] or not doc["active"]
            or doc["update_stamp"] != result["assembly_update_stamp"]):
        raise ValueError("inconsistent assembly state")
    motion = motion_params(result)
    roles = selected_roles(result)
    poses = None
    if ("peer_component" in result) != ("peer_placement" in result):
        raise ValueError("incomplete third component observation")
    if "peer_placement" in result:
        peer = result["peer_placement"]
        if (not solids or peer["name"] != result["peer_component"]
                or peer["configuration"] != result["placements"][1]["configuration"]
                or any(peer["reference_sha256"] == item["reference_sha256"] for item in result["placements"])):
            raise ValueError("wrong third component, configuration or identity")
        rigid(peer["transform"])
    if roles:
        placements = result["placements"]
        if "instance_configurations" in result and result["instance_configurations"] != [
                item["configuration"] for item in placements]:
            raise ValueError("instance configurations differ from placements")
        if ([item["name"] for item in placements] != list(roles.values())
                or ("moving_part_document_id" not in result
                    and placements[0]["configuration"] != placements[1]["configuration"])
                or placements[0]["reference_sha256"] == placements[1]["reference_sha256"]):
            raise ValueError("component role, configuration or reference mismatch")
        poses = [item["transform"] for item in placements]
        for matrix in poses:
            rigid(matrix)
    elif "placements" in result:
        raise ValueError("unexpected named component poses")
    profile = NAMED if roles else CUSTOM if motion else PROFILE
    limit = 160*math.pi*(1+2e-9)
    if solids:
        profile = SOLID_PROFILE
        if not all(key in result for key in SOLID_REQUIRED):
            raise ValueError("incomplete solid source or motion binding")
        volumes = result["source_volumes_mm3"]
        if not all(math.isfinite(v) and v > 0 for v in volumes):
            raise ValueError("invalid source volumes")
        limit = min(volumes)
    if (result["profile"] != profile
            or any(key not in result for key in motion)):
        raise ValueError("incomplete or mismatched assembly rotation profile")
    indexed = has_schedule(result)
    if indexed and len(result["samples"]) != len(result["angles_deg"]):
        raise ValueError("missing scheduled samples")
    follower = follower_params(result)
    face_count = 0
    by_angle = {}
    for index, row in enumerate(result["samples"]):
        if indexed:
            if (type(row.get("sample_index")) is not int or row["sample_index"] != index
                    or row["angle_deg"] != result["angles_deg"][index]):
                raise ValueError("scheduled sample order mismatch")
        elif "sample_index" in row:
            raise ValueError("unexpected sample index")
        volume = row["overlap_mm3"]
        if (not math.isfinite(volume) or (volume > limit and not (solids and math.isclose(volume, limit, rel_tol=1e-9)))
                or bool(row["piece_count"]) != (volume > 0)):
            raise ValueError("inconsistent solid intersection")
        _validate_interference(row, result, motion, follower)
        if result.get("interference_faces"):
            detail = row["interference"]
            face_count += detail["fixed_face_count"] + detail["moving_face_count"]
            if face_count > MAX_FACE_OBSERVATIONS:
                raise ValueError("too many face observations")
        if not indexed:
            by_angle[row["angle_deg"]] = row
    if "adaptive_depth" not in result and ADAPTIVE_RESULT.keys() & result.keys():
        raise ValueError("unexpected adaptive observations")
    observe = (lambda angle, i: result["samples"][i]) if indexed else by_angle.__getitem__
    expected = _collect(result["angles_deg"], result["transition_divisions"], observe,
                        adaptive_depth=result.get("adaptive_depth", 0), indexed=indexed)
    if any(result[key] != value for key, value in expected.items()):
        raise ValueError("inconsistent motion grid, brackets or peaks")
    gears = gear_params(result)
    if gears:
        resolved = gear_motion(**gears, fixed_pose=poses[0], moving_pose=poses[1])
        secondary = resolved.pop("follower")
        if (any(result[k] != v for k, v in {**resolved, **secondary}.items())
                or result["driver_angles_deg"] != [row["angle_deg"] + resolved["phase_deg"]
                                                   for row in result["samples"]]):
            raise ValueError("local gear inputs disagree with assembly motion")
    elif "driver_angles_deg" in result:
        raise ValueError("unexpected driver angles")
    if SCHEDULE in follower:
        if result.get("follower_angles_deg") != follower[SCHEDULE]:
            raise ValueError("inconsistent explicit follower angles")
    elif follower:
        angles = [sample["angle_deg"] * follower["follower_ratio"] + follower["follower_phase_deg"]
                  for sample in result["samples"]]
        if "follower_phase_deg" not in result or result["follower_angles_deg"] != angles:
            raise ValueError("inconsistent follower angles")
    elif "follower_angles_deg" in result:
        raise ValueError("unexpected follower angles")
    _validate_distances(result)
    if result.get("measure_gap", False):
        gaps = result["gaps"]
        if len(gaps) != len(result["samples"]):
            raise ValueError("missing gap observations")
        for sample, gap in zip(result["samples"], gaps):
            if gap["angle_deg"] != sample["angle_deg"]:
                raise ValueError("misaligned gap observation")
            check_gap(gap, bool(sample["piece_count"]), poses=poses, follower=follower, **motion)
        if result["min_gap_index"] != min(range(len(gaps)), key=lambda i: gaps[i]["gap_mm"]):
            raise ValueError("wrong sampled minimum gap")
    elif set(result).intersection(GAP_FIELDS):
        raise ValueError("unexpected gap observations")


def validate_reply(name, response, request):
    """Bind the sampled motion, including the mode and defaults, to this call."""
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    if response["request_id"] != request["request_id"]:
        raise ValueError("scan request ID mismatch")
    if "result" not in response:
        return
    result = response["result"]
    validate_operation_result(name, result)
    if result["ok"] is not response["success"] or result.get("session_id") != request["session_id"]:
        raise ValueError("scan status or session mismatch")
    if not result["ok"]:
        error = result["error"]
        if error["type"] != response["error"]["code"] or error["message"] != response["error"]["message"]:
            raise ValueError("scan failure differs from envelope")
        return
    params = request["parameters"]
    expected = dict(params, transition_divisions=params.get("transition_divisions", 1))
    keys = PARAMETERS.keys() | (OPTIONS if name == OP else SOLID_OPTIONS).keys()
    if "driver_gear" in params:
        # These are derived from both placements, checked by validate_result.
        keys.difference_update(MOTION, FOLLOWER)
    else:
        expected.update(motion_params(params), **follower_params(params))
    if (result["document"]["document_id"] != request["document_id"]
            or result["assembly_update_stamp"] != request["expected_update_stamp"]
            or {key: result[key] for key in keys if key in result} != expected):
        raise ValueError("scan differs from requested assembly, sources or motion")
