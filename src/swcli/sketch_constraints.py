"""Geometry-preserving constraints on existing sketch elements, in local mm."""
import math
import re

from .linked_diameter import require

OP = "sketch.constrain"
OPERATIONS = (OP,)
CODES = {"coincident": 9, "tangent": 6, "symmetric": 11, "pierce": 40,
         "horizontal-distance": 1, "vertical-distance": 1}
MODES = ("add", "remove", "verify")
TOL = 1e-6
SKETCH = dict(type="string", pattern="^s-[a-z0-9]{6}$", maxLength=8)
PARAMS = dict(bind_driver={"type": "boolean"}, segment_references={"type":"boolean"}, sketch_id=SKETCH, mode=dict(type="string", enum=list(MODES)),
              relation=dict(type="string", enum=list(CODES)),
              element_ids=dict(type="array", minItems=2, maxItems=3, uniqueItems=True,
                               items=dict(type="string", pattern="^se-[0-9a-f]{32}$", maxLength=35)),
              guide_sketch_id=SKETCH, distance_mm=dict(type="number", minimum=0.01, maximum=10000))
REQUIRED = ("sketch_id", "mode", "relation", "element_ids")
CONDITIONS = [
    {"if": {"required": ["bind_driver"], "properties": {"bind_driver": {"const": True}}},
     "then": {"properties": {"relation": {"enum": ["horizontal-distance", "vertical-distance"]},
                              "segment_references": {"const": False}}}},
    {"if": {"properties": {"relation": {"const": "symmetric"}}},
     "then": {"properties": {"element_ids": {"minItems": 3}}},
     "else": {"properties": {"element_ids": {"maxItems": 2}}}},
    {"if": {"properties": {"relation": {"const": "pierce"}}},
     "then": {"required": ["guide_sketch_id"]}, "else": {"not": {"required": ["guide_sketch_id"]}}},
    {"if": {"properties": {"relation": {"enum": [k for k, v in CODES.items() if v == 1]}}},
     "then": {"required": ["distance_mm"], "properties": {"mode": {"enum": ["add", "verify"]}}},
     "else": {"not": {"required": ["distance_mm"]}}},
]
DESCRIPTION = ("Add, remove or verify one constraint without moving geometry. Use fresh sketch.inspect "
               "references in this order: coincident point/line, tangent line/circle, symmetric points/axis, "
               "pierce point/line of another guide sketch, or driving horizontal/vertical distance "
               "between points at the current distance_mm (add or verify). Hidden owned worker. "
               "bind_driver requests a dimension.set handle for a sole rectangular plate hole-pair driver. "
               "May temporarily suppress dimension input. Partial writes possible. No save.")


def validate_input(p):
    require(type(p.get("segment_references", False)) is bool, "invalid reference mode")
    mode, kind, ids = p["mode"], p["relation"], p["element_ids"]
    require(mode in MODES and isinstance(kind, str) and kind in CODES, "invalid constraint")
    for name in ("sketch_id", "guide_sketch_id"):
        if name in p:
            require(isinstance(p[name], str) and re.fullmatch(SKETCH["pattern"], p[name]), "invalid sketch")
    require(isinstance(ids, list) and len(ids) == (3 if kind == "symmetric" else 2)
            and all(isinstance(i, str) and re.fullmatch("se-[0-9a-f]{32}", i) for i in ids)
            and len(set(ids)) == len(ids), "expected distinct sketch element references")
    require(("guide_sketch_id" in p) == (kind == "pierce") and p.get("guide_sketch_id") != p["sketch_id"],
            "pierce requires a distinct registered guide sketch")
    require(("distance_mm" in p) == (CODES[kind] == 1), "distance_mm required only for dimensions")
    require(type(p.get("bind_driver", False)) is bool and
            (not p.get("bind_driver") or ("distance_mm" in p and not p.get("segment_references"))),
            "bind_driver requires a distance on a closed profile")
    if "distance_mm" in p:
        v = p["distance_mm"]
        require(mode != "remove" and type(v) in (int, float) and .01 <= v <= 10000,
                "dimensions require a positive current distance and add or verify")


FORCE_FIELDS = dict(force_rebuild_attempted={"const": True}, force_rebuilt={"type": "boolean"},
                    ordinary_update_stamp={"type": "integer", "minimum": 0})


def check_force(r, proof):
    if FORCE_FIELDS.keys() & proof.keys():
        require(all(k in proof for k in FORCE_FIELDS) and proof["force_rebuild_attempted"] is True
                and proof["ordinary_update_stamp"] == proof["before_update_stamp"]
                and r.get("rebuilt") is True and proof["attempted"] and proof["may_have_changed"]
                and (not r["ok"] or proof["force_rebuilt"] is True), "incomplete forced rebuild evidence")


def validate_result(r):
    validate_input(r)
    check_force(r, r)
    write = r["mode"] != "verify"
    require((not r["attempted"] or r["may_have_changed"]) and
            (write or not r["may_have_changed"]), "invalid mutation flags")
    if not r["ok"]:
        return
    selection = {"selection_counts", "selection_types", "selection_marks", "deselect_status"}
    if selection & r.keys():
        require(selection <= r.keys(), "incomplete selection cleanup")
        counts = r["selection_counts"]
        types = r["selection_types"]
        if "distance_mm" in r:
            require(types in ([], [11], [11, 11], [14]), "unexpected dimension selection")
        else:
            require(len(types) <= len(r["element_ids"]) and all(t in (10, 11, 24) for t in types),
                    "unexpected relation selection")
        require(write and counts[0] == counts[1] == len(r["selection_types"]) == len(r["selection_marks"])
                == len(r["deselect_status"]) and all(m == 0 for m in r["selection_marks"])
                and all(s in (-1, 1) for s in r["deselect_status"]), "unverified selection cleanup")
    require(("dimension_id" in r) == r.get("bind_driver", False), "driver binding mismatch")
    if r.get("bind_driver"):
        require(r["relations_after"] == 1, "expected sole distance relation")
    delta = {"verify": 0, "remove": -1, "add": 1}[r["mode"]]
    doc = r["document"]
    require(r["native_type"] == CODES[r["relation"]] and r["attempted"] == r["may_have_changed"] == write
            and r["rebuilt"] == write and not r["cleanup_errors"] and r["geometry_unchanged"]
            and doc["active"] and doc["type"] == 1 and (not write or doc["modified"])
            and (doc["update_stamp"] > r["before_update_stamp"] if write else doc["update_stamp"] == r["before_update_stamp"])
            and r["relations_after"] == r["relations_before"] + delta
            and r["relations_before"] >= (delta != 1)
            and r["relations_after"] >= (delta != -1)
            and r["constraint_status"] in (2, 3), "invalid constraint lifecycle")
    if "distance_mm" in r:
        require(bool(r["driver_name"]) and abs(r["actual_mm"]-r["distance_mm"]) <= TOL,
                "unverified driving dimension")
    else:
        require("driver_name" not in r and "actual_mm" not in r, "unexpected driver")


def validate_reply(name, response, request):
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result
    Draft202012Validator(load_schema("response")).validate(response)
    require(response["request_id"] == request["request_id"], "constraint request ID mismatch")
    if "result" not in response:
        require(response["success"] is False, "missing constraint result")
        return
    r = response["result"]
    validate_operation_result(name, r)
    require(r["ok"] is response["success"] and {k: r[k] for k in PARAMS if k in r} == request["parameters"]
            and r["before_update_stamp"] == request["expected_update_stamp"]
            and ("document" not in r or r["document"]["document_id"] == request["document_id"])
            and ("session_id" not in r or r["session_id"] == request["session_id"]),
            "mismatched sketch constraint response")


def point(data):
    p = tuple(data[a] for a in "xyz")
    require(all(math.isfinite(n) for n in p) and abs(p[2]) <= TOL, "non-planar point")
    return p[:2]


def model(xy, frame):
    rows = [frame[i:i+3] for i in (0, 3, 6)]
    require(len(frame) == 16 and all(math.isfinite(n) for n in frame) and frame[12] == 1
            and all(abs(sum(a*b for a, b in zip(r, s)) - (i == j)) <= 1e-9
                    for i, r in enumerate(rows) for j, s in enumerate(rows)), "unsupported transform")
    local = [u-1000*v for u, v in zip((*xy, 0.), frame[9:12])]
    return tuple(sum(a*b for a, b in zip(row, local)) for row in rows)


def verify_geometry(p, args, frame, guide=None):
    """Args are point pairs or segment geometry. Never ask the solver to relocate inputs."""
    kind = p["relation"]
    if CODES[kind] == 1:
        a, b = args
        i = int(kind == "vertical-distance")
        require(abs(abs(a[i]-b[i])-p["distance_mm"]) <= TOL, "dimension differs from geometry")
        return
    line = args[0] if kind == "tangent" else args[-1]
    require(line["kind"] == "line", "expected a straight line")
    a, b = point(line["start_mm"]), point(line["end_mm"])
    length = math.dist(a, b)
    require(length > TOL, "degenerate line")
    if kind == "pierce":
        start, end, target = model(a, guide), model(b, guide), model(args[0], frame)
        normal = frame[2:9:3]
        za, zb = (sum((s-t)*n for s, t, n in zip(v, target, normal)) for v in (start, end))
        require(min(za, zb) < -TOL and max(za, zb) > TOL, "guide does not cross sketch plane")
        hit = tuple(s+(e-s)*za/(za-zb) for s, e in zip(start, end))
        require(math.dist(hit, target) <= TOL, "wrong pierce point")
        return
    dx, dy = ((end-start)/length for start, end in zip(a, b))
    if kind == "symmetric":
        first, second = args[:2]
        require(math.dist(first, second) > TOL and
                abs((first[0]-second[0])*dx+(first[1]-second[1])*dy) <= TOL,
                "points are not opposite about selected axis")
        xy = tuple((x+y)/2 for x, y in zip(first, second))
    elif kind == "tangent":
        require(args[1].get("complete_circle"), "expected a full circle")
        xy = point(args[1]["center_mm"])
    else:
        xy = args[0]
    x, y = xy[0]-a[0], xy[1]-a[1]
    offset = args[1]["radius_mm"] if kind == "tangent" else 0
    require(abs(abs(x*dy-y*dx)-offset) <= TOL, "requested relation would move geometry")
    if kind != "symmetric":
        require(-TOL <= x*dx+y*dy <= length+TOL, "outside the finite line")
