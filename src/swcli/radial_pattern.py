"""Equal-angle cut patterns in model coordinates. Lengths in millimetres."""
import math

from . import combo_pattern

CREATE = "feature.radial-pattern"
VERIFY = "feature.verify-radial-pattern"
OPERATIONS = CREATE, VERIFY
FEATURE = {"type": "string", "pattern": "^f-[a-z0-9]{6}$"}
PARAMETERS = {
    "axis_id": {"type": "string", "pattern": "^(?:[ef]-[a-z0-9]{6}|outer-cylinder)$"},
    "seed_ids": {"type": "array", "items": FEATURE, "minItems": 1, "maxItems": 8, "uniqueItems": True},
    "geometry_pattern": {"type": "boolean"},
    "total_instances": {"type": "integer", "minimum": 2, "maximum": 60},
}
OPTIONS = {
    "combo": combo_pattern.INPUT,
    "stationary_ids": PARAMETERS["seed_ids"],
    "chamfer_id": FEATURE, "chamfer_cut_id": FEATURE,
    "fillet_id": FEATURE, "fillet_cut_id": FEATURE,
}
DESCRIPTION = ("Full turn on one cylindrical disk. Axis is a registered RefAxis parallel to the holes "
               "or the outer cylindrical face. Supply 1–8 distinct through-all Cut seeds, 2–60 "
               "instances including seeds. Explicitly list up to 8 other through-all Cuts in stationary_ids "
               "to keep their holes fixed. Account for every Cut; maximum 60 holes including fixed holes. "
               "Explicit geometry pattern switch. To repeat an upper rim chamfer or constant-radius "
               "fillet, supply chamfer_id or fillet_id and identify its owning seed with "
               "chamfer_cut_id or fillet_cut_id. Each rim must belong to a different Cut. "
               "A sole Cut can omit its owner ID. With two Cuts and both rim IDs, naming only the "
               "chamfer owner still assigns the fillet to the other Cut. Rim patterns require a "
               "saved clean Z disk alone in a hidden session, outer cylinder, geometry pattern on "
               "and at most 64 faces. "
               "Open writable for creation or read-only for verification. "
               "Alternatively pass combo with axis_id outer-cylinder, ordered BlendCut and Cut IDs, "
               "2–7 instances, geometry pattern on, two samples per wall and an opening per seed. ")
DESCRIPTIONS = {
    CREATE: DESCRIPTION + "Create once on the active writable part. Save separately. To include one "
                          "explicit-scope through SketchHole alongside 1–7 Cuts, supply its ID both in "
                          "seed_ids and as simple_hole_id. Requires a saved clean part alone in a hidden "
                          "session, outer cylinder, geometry pattern on and no stationary cuts. "
                          "Scope access can advance the stamp even before creation.",
    VERIFY: DESCRIPTION + "Verify the supplied existing pattern and expected options. Selection access "
                          "can change the stamp; refresh entity IDs afterwards. A saved clean read-only "
                          "part alone in a hidden session also permits one explicit-scope SketchHole "
                          "alongside 1–7 Cuts. Use feature.list --simple-holes, the outer cylinder, "
                          "geometry pattern on and no stationary cuts.",
}
_VECTOR = {"type": "array", "minItems": 3, "maxItems": 3, "items": {"type": "number"}}
_POS = {"type": "number", "exclusiveMinimum": 0}
_HOLE = {"type": "object", "additionalProperties": False, "required": ["center_mm", "radius_mm"],
         "properties": {"center_mm": _VECTOR, "radius_mm": _POS}}
PROOF = {
    "axis_mm": _VECTOR, "normal": _VECTOR, "disk_mm": _VECTOR,
    "depth_mm": _POS, "radius_mm": _POS,
    "seeds": {"type": "array", "minItems": 1, "maxItems": 8, "items": _HOLE},
    "holes": {"type": "array", "minItems": 2, "maxItems": 60, "items": _HOLE},
    "geometry_pattern": {"type": "boolean"},
    "total_instances": PARAMETERS["total_instances"],
    "seed_ids": PARAMETERS["seed_ids"], "axis_id": PARAMETERS["axis_id"],
    "released": {"const": True}, "equal_spacing": {"const": True},
}
PROOF_OPTIONS = {
    "stationary_ids": OPTIONS["stationary_ids"], "stationary_holes": {"type": "array", "minItems": 1, "maxItems": 8, "items": _HOLE},
}
SIMPLE_HOLE = {
    "type": "object", "additionalProperties": False,
    "required": ["feature_id", "diameter_mm", "scope_body_count", "released"],
    "properties": {"feature_id": FEATURE, "diameter_mm": _POS, "scope_body_count": {"const": 1},
                   "released": {"const": True}},
}
_CONE = {"type": "object", "additionalProperties": False, "required": ["center_mm", "area_mm2"],
         "properties": {"center_mm": _VECTOR, "area_mm2": _POS}}
CHAMFER = {
    "type": "object", "additionalProperties": False,
    "required": ["feature_id", "cut_id", "distance_mm", "released", "cones"],
    "properties": {"feature_id": FEATURE, "cut_id": FEATURE, "distance_mm": _POS,
                   "released": {"const": True},
                   "cones": {"type": "array", "items": _CONE, "minItems": 2, "maxItems": 30}},
}
FILLET = {
    "type": "object", "additionalProperties": False,
    "required": ["feature_id", "cut_id", "radius_mm", "released", "rounds"],
    "properties": {"feature_id": FEATURE, "cut_id": FEATURE, "radius_mm": _POS,
                   "released": {"const": True}, "rounds": CHAMFER["properties"]["cones"]},
}
FLAGS = ("attempted", "creation_returned", "selection_access_attempted", "may_have_changed")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def rim_owners(values):
    """Map each requested upper rim to its index in the Cut seed list."""
    owners = {}
    seeds = values["seed_ids"]
    for kind in ("chamfer", "fillet"):
        owner_key = kind + "_cut_id"
        if kind + "_id" not in values:
            require(owner_key not in values, owner_key + " requires " + kind + "_id")
            continue
        if owner_key in values:
            require(values[owner_key] in seeds, owner_key + " must identify a Cut seed")
            owners[kind] = seeds.index(values[owner_key])
        elif len(seeds) == 1:
            owners[kind] = 0
        elif kind == "fillet" and len(seeds) == 2 and "chamfer" in owners:
            owners[kind] = 1 - owners["chamfer"]
        else:
            raise ValueError(owner_key + " is required with multiple Cut seeds")
    require(len(set(owners.values())) == len(owners), "each rim must bind a different Cut seed")
    return owners


def check_request(values):
    n, seeds = values["total_instances"], values["seed_ids"]
    require(type(seeds) is list and all(type(s) is str for s in seeds), "expected seed ID list")
    if "combo" in values:
        combo_pattern.check_request(values)
    else:
        require(values["axis_id"] != "outer-cylinder", "outer-cylinder requires combo")
    fixed = values.get("stationary_ids", [])
    require(type(fixed) is list and ("stationary_ids" not in values or 1 <= len(fixed) <= 8),
            "expected 1–8 stationary Cut IDs when supplied")
    require(type(n) is int and 2 <= n <= 60 and 1 <= len(seeds) <= 8 and len(seeds)*n + len(fixed) <= 60,
            "expected 2–60 instances and at most 60 holes including stationary holes")
    keys = [values["axis_id"], *seeds, *fixed]
    if "feature_id" in values:
        keys.append(values["feature_id"])
    rims = rim_owners(values)
    if rims:
        keys.extend(values[kind+"_id"] for kind in rims)
        require("simple_hole_id" not in values
                and type(values["axis_id"]) is str and values["axis_id"].startswith("e-")
                and values["geometry_pattern"] is True and 3+(len(seeds)+len(rims))*n+len(fixed) <= 64,
                "rim pattern requires through-all Cuts, outer cylinder, geometry on and at most 64 faces")
    require(all(type(k) is str for k in keys) and len(set(keys)) == len(keys) and type(values["geometry_pattern"]) is bool,
            "distinct axis, seeds, stationary cuts and pattern and boolean geometry_pattern required")
    if "simple_hole_id" in values:
        require(values["simple_hole_id"] in seeds and len(seeds) > 1 and not fixed
                and values["axis_id"].startswith("e-") and values["geometry_pattern"],
                "name one SketchHole seed with other cuts, outer cylinder, geometry on and no stationary cuts")


def dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def delta(a, b):
    return [x-y for x, y in zip(a, b)]


def project(p, normal, level):
    distance = dot(normal, p) - level
    return [x-distance*t for x, t in zip(p, normal)]


def plan(proof):
    """Rotate each seed around a parallel, possibly eccentric axis (Rodrigues)."""
    n = proof["normal"]
    axis = proof["axis_mm"]
    disk = proof["disk_mm"]
    seeds = proof["seeds"]
    fixed = proof.get("stationary_holes", [])
    sources = [*seeds, *fixed]
    points = [axis, disk, n, *(s["center_mm"] for s in sources)]
    require(all(len(p) == 3 and all(math.isfinite(v) for v in p) for p in points)
            and abs(math.hypot(*n) - 1) <= 1e-8
            and all(abs(dot(delta(p, disk), n)) <= 1e-6 for p in [axis, *points[3:]]),
            "axis, disk and seeds must lie on one normal plane")
    require(all(math.isfinite(v) and v > 1e-5 for v in
                [proof["depth_mm"], proof["radius_mm"], *(s["radius_mm"] for s in sources)]),
            "invalid disk dimensions")
    occupied = []

    def add(p, r):
        require(math.dist(p, disk)+r+1e-5 < proof["radius_mm"], "hole crosses disk edge")
        require(all(math.dist(p, h["center_mm"]) > r+h["radius_mm"]+1e-5 for h in occupied),
                "pattern holes overlap or touch")
        occupied.append(dict(center_mm=p, radius_mm=r))

    for item in fixed:
        add(item["center_mm"], item["radius_mm"])
    x, y, z = n
    count = proof["total_instances"]
    for seed in seeds:
        d = delta(seed["center_mm"], axis)
        a, b, c = d
        cross = (y*c-z*b, z*a-x*c, x*b-y*a)
        r = seed["radius_mm"]
        for i in range(count):
            theta = i * math.tau/count
            p = [u + v*math.cos(theta) + w*math.sin(theta) for u, v, w in zip(axis, d, cross)]
            add(p, r)
    return occupied[len(fixed):]


def area(proof, holes):
    """Disk end area with the supplied pattern holes and all stationary holes."""
    all_holes = [*holes, *proof.get("stationary_holes", [])]
    return math.pi*(proof["radius_mm"]**2 - sum(h["radius_mm"]**2 for h in all_holes))


def compare(actual, expected):
    rest = list(actual)
    for hole in expected:
        matches = [i for i, h in enumerate(rest) if abs(h["radius_mm"]-hole["radius_mm"]) <= 1e-6
                   and math.dist(h["center_mm"], hole["center_mm"]) <= 1e-5]
        require(len(matches) == 1, "missing or ambiguous hole")
        rest.pop(matches[0])
    require(not rest, "unexpected holes")


def rim_plan(proof, sizes):
    """Plan all enlarged mouths together, including clearance to retained holes."""
    require(math.dist(proof["normal"], [0, 0, 1]) < 1e-8
            and math.dist(proof["disk_mm"], proof["axis_mm"]) < 1e-6, "invalid chamfer disk")
    mouths = proof["seeds"].copy()
    areas = {}
    for index, (distance, rounded) in sizes.items():
        require(math.isfinite(distance) and 1e-5 < distance < proof["depth_mm"]-1e-5, "invalid rim setback")
        seed = proof["seeds"][index]
        radius = seed["radius_mm"]
        mouths[index] = dict(seed, radius_mm=radius+distance)
        areas[index] = (math.tau*distance*((radius+distance)*math.pi/2-distance) if rounded
                        else math.pi*(2*radius+distance)*math.sqrt(2)*distance)
    count = proof["total_instances"]
    planned = plan(dict(proof, seeds=mouths))
    return {index: [dict(center_mm=[*hole["center_mm"][:2], hole["center_mm"][2]+proof["depth_mm"]],
                         area_mm2=surface) for hole in planned[index*count:(index+1)*count]]
            for index, surface in areas.items()}


def volume(proof, holes):
    value = area(proof, holes)*proof["depth_mm"]
    copies = len(holes)//len(proof["seeds"])
    if "fillet" in proof:
        d = proof["fillet"]["radius_mm"]
        # Revolve the square less its inner quarter disk about the bore.
        seed = proof["seeds"][proof["seed_ids"].index(proof["fillet"]["cut_id"])]
        major = seed["radius_mm"]+d
        value -= math.tau*d*d*(major*(1-math.pi/4)-d/6)*copies
    if "chamfer" in proof:
        d = proof["chamfer"]["distance_mm"]
        # Difference between the outer frustum and its through cylinder.
        seed = proof["seeds"][proof["seed_ids"].index(proof["chamfer"]["cut_id"])]
        value -= math.pi*d*d*(seed["radius_mm"]+d/3)*copies
    return value


def validate_result(name, result):
    check_request(result)
    mutation = result["mutation"]
    creating = name == CREATE
    require((creating or not (mutation["attempted"] or mutation["creation_returned"]))
            and (not mutation["creation_returned"] or mutation["attempted"])
            and (not (mutation["attempted"] or mutation["selection_access_attempted"])
                 or mutation["may_have_changed"]), "inconsistent mutation evidence")
    if not result["ok"]:
        return
    proof = result["verification"]
    if "combo" in result:
        combo_pattern.validate_result(result, creating)
        return
    require("seeds" in proof, "missing circular hole proof")
    fixed = "stationary_ids" in result
    require(fixed == ("stationary_ids" in proof) == ("stationary_holes" in proof)
            and (not fixed or (proof["stationary_ids"] == result["stationary_ids"]
                               and len(proof["stationary_holes"]) == len(result["stationary_ids"]))),
            "stationary hole evidence differs")
    require(result["axis_id"] != result["feature_id"] and result["feature_id"] not in result["seed_ids"]
            and all(proof[k] == result[k] for k in PARAMETERS)
            and type(proof["total_instances"]) is int and len(proof["seeds"]) == len(result["seed_ids"])
            and not result["cleanup_errors"] and mutation["selection_access_attempted"]
            and mutation["creation_returned"] is creating and result["rebuilt"] is creating
            and result["document"]["type"] == 1 and result["document"]["active"]
            and (not creating or result["document"]["modified"])
            and result["diagnostics"]["healthy"] and not result["diagnostics"]["truncated"]
            and result["diagnostics"]["issue_count"] == 0 and not result["diagnostics"]["issues"], "inconsistent pattern evidence")
    if creating:
        require(("simple_hole_id" in result) == ("simple_hole" in proof)
                and ("simple_hole" not in proof or proof["simple_hole"]["feature_id"] == result["simple_hole_id"]),
                "simple hole creation proof differs from explicit seed")
    if "simple_hole" in proof:
        hole = proof["simple_hole"]
        require(not fixed and result["axis_id"].startswith("e-")
                and result["geometry_pattern"] is True and result["document"]["modified"] is creating
                and result["document"]["path"] and len(result["seed_ids"]) > 1
                and hole["feature_id"] in result["seed_ids"], "unsupported simple hole evidence")
        seed = proof["seeds"][result["seed_ids"].index(hole["feature_id"])]
        require(abs(hole["diameter_mm"]-2*seed["radius_mm"]) <= 1e-5, "wrong simple hole diameter")
    owners = rim_owners(result)
    require(set(proof) & {"fillet", "chamfer"} == set(owners), "missing or unsolicited rim evidence")
    sizes = {}
    for kind, index in owners.items():
        rim = proof[kind]
        require(rim["feature_id"] == result[kind+"_id"] and rim["cut_id"] == result["seed_ids"][index]
                and result["document"]["path"] and result["document"]["modified"] is creating,
                "rim does not bind its Cut")
        rounded = kind == "fillet"
        sizes[index] = (rim["radius_mm" if rounded else "distance_mm"], rounded)
    expected_rims = rim_plan(proof, sizes) if sizes else {}
    for kind, index in owners.items():
        expected = expected_rims[index]
        actual = proof[kind]["rounds" if kind == "fillet" else "cones"]
        require(len(expected) == len(actual) and all(
            math.dist(a["center_mm"], b["center_mm"]) <= 1e-5 and abs(a["area_mm2"]-b["area_mm2"]) <= 1e-4
            for a, b in zip(expected, actual)), "wrong "+kind+" geometry")
    compare(proof["holes"], plan(proof))
    before = proof["seeds"] if creating else proof["holes"]
    for key, holes in (("before_volume_mm3", before), ("after_volume_mm3", proof["holes"])):
        require(abs(result[key]-volume(proof, holes)) <= 1e-4, "disk volume differs")


def validate_reply(name, response, request):
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    require(response["request_id"] == request["request_id"], "radial pattern request ID mismatch")
    if "result" not in response:
        require(not response["success"], "missing radial pattern result")
        return
    result = response["result"]
    validate_operation_result(name, result)
    require(result["ok"] is response["success"] and result["session_id"] == request["session_id"]
            and all((key in result) == (key in request["parameters"]) for key in (*OPTIONS, "simple_hole_id"))
            and all(result[k] == v for k, v in request["parameters"].items()), "wrong pattern reply")
    if result["ok"] or "document" in result:
        require(result["document"]["document_id"] == request["document_id"], "wrong pattern document")
    if result["ok"] and name == CREATE:
        require(result["document"]["update_stamp"] != request["expected_update_stamp"], "unchanged pattern stamp")
