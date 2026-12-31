"""Request and receipt checks for a full-turn downstream loft pattern."""
import math

NAME = {"type": "string", "minLength": 1, "maxLength": 255}
INDEX = {"type": "integer", "minimum": 0}
COUNT = {"type": "integer", "minimum": 2, "maximum": 16}
NUMBER = {"type": "number"}
POINT = {"type": "array", "minItems": 3, "maxItems": 3,
         "items": dict(NUMBER, minimum=-1e6, maximum=1e6)}
WALLS = {"type": "array", "minItems": 1, "maxItems": 8}
PHASES = ("peer-before", "primary-before", "peer-after", "primary-restored")
AFTER_WALLS = "after_seed_wall_points_mm"
AFTER_OPENING = "after_seed_opening_point_mm"


def _object(**properties):
    return dict(type="object", properties=properties, required=list(properties), additionalProperties=False)


INPUT = _object(
    feature_name=NAME, feature_index=INDEX, total_instances=COUNT,
    seed_wall_points_mm=dict(WALLS, items=POINT, uniqueItems=True), seed_opening_point_mm=POINT,
    wall_tolerance_mm={"type": "number", "exclusiveMinimum": 0, "maximum": .1},
    minimum_opening_clearance_mm={"type": "number", "exclusiveMinimum": 0, "maximum": 1000},
)
INPUT["properties"].update({AFTER_WALLS: INPUT["properties"]["seed_wall_points_mm"], AFTER_OPENING: POINT})
INPUT["dependentRequired"] = {AFTER_WALLS: [AFTER_OPENING], AFTER_OPENING: [AFTER_WALLS]}
INSTANCE = _object(instance=INDEX, opening_distance_mm=NUMBER, walls=dict(WALLS, items=_object(
    face_index=INDEX, expected_mm=POINT, nearest_mm=POINT, error_mm=NUMBER)))
INSTANCE["properties"].update(opening_expected_mm=POINT,
                              after_wall_distances_mm=dict(WALLS, items=dict(NUMBER, minimum=0)))
OUTPUT = dict(type="array", maxItems=4, items=_object(
    phase={"type": "string", "enum": list(PHASES)}, configuration=NAME,
    feature_name=NAME, feature_index=INDEX, total_instances=COUNT, axis_origin_mm=POINT, axis_direction=POINT,
    axis_radius_mm={"type": "number", "exclusiveMinimum": 0}, stamp_before=INDEX, stamp_after=INDEX,
    instances=dict(type="array", minItems=2, maxItems=16, items=INSTANCE),
))


def validate(plan, loft_names):
    settings = plan["expected_downstream_pattern"]
    name = settings["feature_name"]
    walls = settings["seed_wall_points_mm"]
    points = [*walls, settings["seed_opening_point_mm"]]
    tolerance = settings["wall_tolerance_mm"]
    clearance = settings["minimum_opening_clearance_mm"]
    if ("all_configurations" not in plan or name.strip() != name or "\x00" in name
            or name.casefold() in {n.casefold() for n in loft_names}
            or settings["feature_index"] <= plan["feature_index"]):
        raise ValueError("require one named downstream pattern after the dual-configuration loft")
    if (not 0 < tolerance <= .1 or not tolerance < clearance <= 1000
            or any(math.dist(p, q) <= 2*tolerance for i, p in enumerate(points) for q in points[:i])):
        raise ValueError("invalid or indistinguishable downstream witnesses")
    if (AFTER_WALLS in settings) != (AFTER_OPENING in settings):
        raise ValueError("supply both replacement wall and opening witnesses")
    if AFTER_WALLS in settings:
        after = settings[AFTER_WALLS]
        points = [*after, settings[AFTER_OPENING]]
        if (plan["intent"] != "replace-profiles"
                or any(math.dist(p, q) <= 2*tolerance for i, p in enumerate(points) for q in points[:i])
                or not any(all(math.dist(p, q) > 2*tolerance for q in walls) for p in after)):
            raise ValueError("require distinct replacement profile witnesses")


def witnesses(plan, phase):
    if phase in PHASES[2:] and AFTER_WALLS in plan:
        return plan[AFTER_WALLS], plan[AFTER_OPENING]
    return plan["seed_wall_points_mm"], plan["seed_opening_point_mm"]


def rotate(point, origin, direction, index, total):
    """Rotate a model-space point about a native axis in millimetres."""
    x, y, z = d = [p-o for p, o in zip(point, origin)]
    a, b, c = direction
    cross = (b*z-c*y, c*x-a*z, a*y-b*x)
    axial = sum(p*u for p, u in zip(d, direction))
    angle = math.tau*index/total
    cosine, sine = math.cos(angle), math.sin(angle)
    return [o + p*cosine + q*sine + u*axial*(1-cosine)
            for o, p, q, u in zip(origin, d, cross, direction)]


def opening_positions(point, origin, direction, total, tolerance):
    positions = [rotate(point, origin, direction, i, total) for i in range(total)]
    if any(math.dist(a, b) <= 2*tolerance for i, a in enumerate(positions) for b in positions[:i]):
        raise ValueError("downstream opening witnesses overlap across instances")
    return positions


def check_rows(rows, primary, peer, start, first, checks):
    if ([r["phase"] for r in rows] != list(PHASES)
            or [r["configuration"] for r in rows] != [peer, primary, peer, primary]
            or rows[1]["stamp_before"] != start or rows[1]["stamp_after"] != first["stamp_before"]
            or rows[0]["stamp_after"] >= rows[2]["stamp_before"]
            or any(r["stamp_after"] != c["stamp_after"] for r, c in zip([rows[0], *rows[2:]], checks))):
        raise ValueError("incomplete downstream configuration proof")
    for row in rows:
        direction = row["axis_direction"]
        if (not math.isclose(math.hypot(*direction), 1, abs_tol=1e-9)
                or not all(math.isfinite(v) for v in row["axis_origin_mm"])
                or not math.isfinite(row["axis_radius_mm"])
                or row["stamp_before"] > row["stamp_after"]
                or [r["instance"] for r in row["instances"]] != list(range(row["total_instances"]))):
            raise ValueError("invalid downstream pattern geometry")
        indices = set()
        seed_count = len(row["instances"][0]["walls"])
        for instance in row["instances"]:
            distance = instance["opening_distance_mm"]
            if not math.isfinite(distance) or distance <= 0 or len(instance["walls"]) != seed_count:
                raise ValueError("incomplete downstream instance witnesses")
            if (not all(math.isfinite(coord) for coord in instance.get("opening_expected_mm", ()))
                    or not all(math.isfinite(dist) for dist in instance.get("after_wall_distances_mm", ()))):
                raise ValueError("invalid downstream replacement witness geometry")
            for wall in instance["walls"]:
                index = wall["face_index"]
                difference = math.dist(wall["expected_mm"], wall["nearest_mm"])
                if (index in indices or not math.isfinite(difference)
                        or not math.isclose(wall["error_mm"], difference, abs_tol=1e-9)):
                    raise ValueError("invalid or duplicated downstream wall witness")
                indices.add(index)
    for a, b in ((rows[1], rows[3]), (rows[0], rows[2])):
        if (any(a[key] != b[key] for key in ("feature_name", "feature_index", "total_instances"))
                or any(math.dist(a[key], b[key]) > 1e-6 for key in ("axis_origin_mm", "axis_direction"))
                or abs(a["axis_radius_mm"]-b["axis_radius_mm"]) > 1e-6):
            raise ValueError("downstream pattern or axis changed")


def check_reply(plan, rows, frame):
    if bool(plan) != bool(rows):
        raise ValueError("wrong downstream proof scope")
    if plan is None:
        return
    matches = [f for f in frame["features"] if f["name"] == plan["feature_name"]]
    if (len(matches) != 1 or matches[0]["index"] != plan["feature_index"] or matches[0]["kind"] != "CirPattern"
            or matches[0]["suppressed"] or matches[0]["rolled_back"]):
        raise ValueError("wrong downstream pattern in restored configuration")
    for row in rows:
        if any(plan[k] != row[k] for k in ("feature_name", "feature_index", "total_instances")):
            raise ValueError("wrong downstream pattern")
        walls, opening = witnesses(plan, row["phase"])
        changed = AFTER_WALLS in plan
        cross_check = changed and row["phase"] in PHASES[:2]
        openings = opening_positions(opening, row["axis_origin_mm"], row["axis_direction"],
                                     row["total_instances"], plan["wall_tolerance_mm"])
        for instance in row["instances"]:
            def expected(point):
                return rotate(point, row["axis_origin_mm"], row["axis_direction"],
                              instance["instance"], row["total_instances"])

            if (instance["opening_distance_mm"] < plan["minimum_opening_clearance_mm"]
                    or len(instance["walls"]) != len(walls)):
                raise ValueError("downstream opening or wall count differs from plan")
            if (changed != ("opening_expected_mm" in instance)
                    or changed and math.dist(openings[instance["instance"]], instance["opening_expected_mm"]) > 1e-9):
                raise ValueError("downstream opening point differs from plan")
            if cross_check != ("after_wall_distances_mm" in instance):
                raise ValueError("wrong downstream replacement wall proof scope")
            if cross_check:
                distances = instance["after_wall_distances_mm"]
                if len(distances) != len(plan[AFTER_WALLS]) or max(distances) <= plan["wall_tolerance_mm"]:
                    raise ValueError("downstream replacement wall was already present before editing")
            for seed, wall in zip(walls, instance["walls"]):
                if (math.dist(expected(seed), wall["expected_mm"]) > 1e-9
                        or wall["error_mm"] > plan["wall_tolerance_mm"]):
                    raise ValueError("downstream wall differs from plan")
