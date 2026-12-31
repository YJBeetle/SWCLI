"""Bounded wall evidence for a loft cut and a through cut, in model millimetres."""
import math

from .loft_downstream import rotate
from .multibody_reference_contracts import MAX_MEMBERS


def _array(item, low, high=None):
    return dict(type="array", items=item, minItems=low, maxItems=low if high is None else high)


def _record(**properties):
    return dict(type="object", properties=properties, required=list(properties), additionalProperties=False)


NUM = {"type": "number"}
POS = dict(NUM, exclusiveMinimum=0)
INDEX = dict(type="integer", minimum=0, maximum=MAX_MEMBERS-1)
POINT = _array(NUM, 3)
YES = {"type": "boolean", "const": True}
AXIS = dict(axis_origin_mm=POINT, axis_direction=POINT, axis_radius_mm=POS)
LOFT_WALLS = 4
CUT_MIN_WALLS, CUT_MAX_WALLS = 3, 6
MIN_WALLS, MAX_WALLS = LOFT_WALLS+CUT_MIN_WALLS, LOFT_WALLS+CUT_MAX_WALLS
_MAX_COPY_WALLS = max((min(7, (MAX_MEMBERS-3)//walls)-1)*walls for walls in range(MIN_WALLS, MAX_WALLS+1))
INPUT = _record(**AXIS, seed_wall_points_mm=_array(_array(_array(POINT, 2), CUT_MIN_WALLS, CUT_MAX_WALLS), 2),
                opening_points_mm=_array(POINT, 2), wall_tolerance_mm=dict(POS, maximum=.1),
                expected_after_volume_mm3=POS)
SAMPLE = _record(input_mm=POINT, point_mm=POINT, uv_native=_array(NUM, 2), distance_mm=NUM,
                 face_index=INDEX, body_index={"type": "integer", "const": 0},
                 tied_faces={"type": "integer", "const": 1}, outward_normal=POINT, normal_projection_mm=NUM)
WALL = _record(face_index=INDEX, area_mm2=POS, samples=_array(SAMPLE, 2))
INSTANCE = _record(instance=INDEX, walls=_array(WALL, MIN_WALLS, MAX_WALLS),
                   openings=_array(_record(input_mm=POINT, distance_mm=POS), 2))
CONTROL = _record(volume_mm3=POS, area_mm2=POS, centroid_mm=POINT, face_count={"type": "integer", "minimum": 1})
CLEARANCE = _record(method={"type": "string", "const": "native-trimmed-face-extrema"},
                    checked_pairs={"type": "integer", "minimum": 1}, minimum_gap_mm=POS)
PROOF = _record(**AXIS, seed_kinds=_array({"type": "string", "enum": ["BlendCut", "Cut"]}, 2),
                unwitnessed_pattern_face_indices=_array(INDEX, 0),
                target_face_count={"type": "integer", "minimum": 1, "maximum": MAX_MEMBERS},
                seed_face_indices=_array(_array(INDEX, CUT_MIN_WALLS, CUT_MAX_WALLS), 2),
                pattern_face_indices=_array(INDEX, MIN_WALLS, _MAX_COPY_WALLS),
                copied_face_indices=_array(INDEX, MIN_WALLS, _MAX_COPY_WALLS), update_stamp={"type": "integer", "minimum": 0},
                instances=_array(INSTANCE, 2, 7), control_bodies=_array(CONTROL, 0, 3),
                scope=_record(loft_explicit=YES, loft_released=YES, cut_through_all=YES), clearance=CLEARANCE)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def _number(v):
    return type(v) in (float, int) and -1e12 <= v <= 1e12


def _point(p):
    return type(p) is list and len(p) == 3 and all(_number(x) and abs(x) <= 1e6 for x in p)


def supported_wall_counts(counts):
    return len(counts) == 2 and counts[0] == LOFT_WALLS and CUT_MIN_WALLS <= counts[1] <= CUT_MAX_WALLS


def check_capacity(walls, instances, other_faces):
    total = 3 + walls*instances + other_faces
    require(total <= MAX_MEMBERS, f"combo face census exceeds limit (expected={total}, limit={MAX_MEMBERS})")


def check_request(values):
    plan = values["combo"]
    require(values["axis_id"] == "outer-cylinder" and values["geometry_pattern"] is True
            and len(values["seed_ids"]) == 2 and 2 <= values["total_instances"] <= 7
            and not set(values).intersection(("simple_hole_id", "chamfer_id", "fillet_id",
                                              "chamfer_cut_id", "fillet_cut_id", "stationary_ids")),
            "combo requires two moving cuts, the target cylinder and geometry pattern on")
    tol = plan["wall_tolerance_mm"]
    require(all(_number(plan[k]) and plan[k] > 0 for k in (
        "axis_radius_mm", "expected_after_volume_mm3", "wall_tolerance_mm")) and tol <= .1
        and _point(plan["axis_origin_mm"]) and _point(plan["axis_direction"])
        and abs(math.hypot(*plan["axis_direction"])-1) <= 1e-9, "invalid combo axis, volume or tolerance")
    groups = plan["seed_wall_points_mm"]
    counts = [len(group) for group in groups]
    require(supported_wall_counts(counts), "expected four loft walls and three to six through-cut walls")
    require(3 + sum(counts)*values["total_instances"] <= MAX_MEMBERS, "combo target exceeds the 64-face bound")
    walls = [wall for group in groups for wall in group]
    points = [p for wall in walls for p in wall] + plan["opening_points_mm"]
    require(all(_point(p) and all(math.dist(p, q) > 2*tol for q in points[:i]) for i, p in enumerate(points)),
            "expected distinct, finite wall and opening samples")


def validate_result(result, creating):
    """Reconcile per-instance evidence against the request, not just array lengths."""
    proof, combo = result["verification"], result["combo"]
    change, doc = result["mutation"], result["document"]
    n = result["total_instances"]
    require("instances" in proof and proof["update_stamp"] == doc["update_stamp"]
            and doc["type"] == 1 and doc["active"] and doc["modified"] is creating
            and not result["cleanup_errors"] and result["rebuilt"] is creating
            and change["attempted"] is creating and change["creation_returned"] is creating
            and change["selection_access_attempted"] and change["may_have_changed"]
            and result["feature_id"] not in result["seed_ids"], "invalid combo state or mutation")
    diagnostics = result["diagnostics"]
    require(diagnostics["healthy"] and not diagnostics["truncated"]
            and not diagnostics["issues"] and diagnostics["issue_count"] == 0, "unhealthy combo pattern")
    before, after = result["before_volume_mm3"], result["after_volume_mm3"]
    require(_number(before) and _number(after) and min(before, after) > 0
            and abs(after-combo["expected_after_volume_mm3"]) <= 1e-4
            and (after < before if creating else abs(before-after) <= 1e-4), "combo target volume differs")
    clearance = proof["clearance"]
    counts = [len(group) for group in combo["seed_wall_points_mm"]]
    total_walls = sum(counts)
    check_capacity(total_walls, n, sum(b["face_count"] for b in proof["control_bodies"]))
    require(all(proof[k] == combo[k] for k in AXIS)
            and proof["seed_kinds"] == ["BlendCut", "Cut"] and len(proof["instances"]) == n
            and proof["target_face_count"] == 3 + total_walls*n
            and clearance["checked_pairs"] == n*(2*n-1)
            and _number(clearance["minimum_gap_mm"]) and clearance["minimum_gap_mm"] > 0,
            "inconsistent axis, face count or separation evidence")
    require([len(group) for group in proof["seed_face_indices"]] == counts, "combo seed wall count differs")
    origin, direction = combo["axis_origin_mm"], combo["axis_direction"]
    tol = combo["wall_tolerance_mm"]
    walls = [w for group in combo["seed_wall_points_mm"] for w in group]
    seen, copies = set(), set()
    for i, instance in enumerate(proof["instances"]):
        require(type(instance["instance"]) is int and instance["instance"] == i and len(instance["walls"]) == total_walls,
                "missing or unordered combo instance or walls")
        for j, wall in enumerate(instance["walls"]):
            face = wall["face_index"]
            seed = proof["instances"][0]["walls"][j]
            require(type(face) is int and face not in seen and 0 <= face < proof["target_face_count"]
                    and (i or face in proof["seed_face_indices"][int(j >= counts[0])])
                    and _number(wall["area_mm2"]) and wall["area_mm2"] > 0
                    and math.isclose(seed["area_mm2"], wall["area_mm2"], rel_tol=1e-7, abs_tol=1e-5),
                    "duplicate, misbound or changed wall")
            seen.add(face)
            if i:
                copies.add(face)
            for k, sample in enumerate(wall["samples"]):
                base = seed["samples"][k]
                expected = rotate(base["point_mm"], origin, direction, i, n) if i else walls[j][k]
                normal = rotate(base["outward_normal"], (0, 0, 0), direction, i, n)
                require(sample["face_index"] == face and sample["tied_faces"] == 1
                        and math.dist(expected, sample["input_mm"]) <= 1e-7
                        and 0 <= sample["distance_mm"] <= tol
                        and abs(sample["distance_mm"]-math.dist(sample["point_mm"], sample["input_mm"])) <= 1e-7
                        and abs(math.hypot(*sample["outward_normal"])-1) <= 1e-5
                        and math.dist(normal, sample["outward_normal"]) <= 1e-5, "combo wall sample differs")
        for point, opening in zip(combo["opening_points_mm"], instance["openings"]):
            require(math.dist(rotate(point, origin, direction, i, n), opening["input_mm"]) <= 1e-7
                    and _number(opening["distance_mm"]) and opening["distance_mm"] > tol,
                    "invalid combo opening")
    require(proof["copied_face_indices"] == proof["pattern_face_indices"] == sorted(copies)
            and not proof["unwitnessed_pattern_face_indices"], "unverified native pattern walls")
