"""Guarded dimension.set extension for a single two-center driving distance."""
import math
import re

from .sketch_constraints import FORCE_FIELDS, TOL, check_force, point, require

# Absolute millimetres, no relative tolerance. The solver's intended motion
# uses TOL; nominally fixed geometry is held to this tighter bound.
FIXED_TOL = 1e-9
OP = "dimension.set"
OPERATIONS = (OP,)
LENGTH = {"type": "number", "minimum": .01, "maximum": 10000}
ID = {"type": "string", "pattern": "^m-[a-z0-9]{6}$", "maxLength": 8}
PAIR = {"type": "array", "minItems": 2, "maxItems": 2,
        "items": {"type": "array", "minItems": 2, "maxItems": 2, "items": {"type": "number"}}}
FIELDS = {
    "dimension_id": ID, "from_distance_mm": LENGTH, "before_update_stamp": {"type": "integer", "minimum": 0},
    "attempted": {"type": "boolean"}, "may_have_changed": {"type": "boolean"},
    "axis": {"type": "string", "enum": ["x", "y"]}, "driver_name": {"type": "string", "minLength": 1},
    "before_mm": PAIR, "after_mm": PAIR, "actual_mm": {"type": "number"},
    "verified_others": {"type": "integer", "minimum": 4, "maximum": 18},
    "radii_mm": {"type": "array", "minItems": 2, "maxItems": 2,
                 "items": {"type": "number", "exclusiveMinimum": 0}},
}
FIELDS["after_radii_mm"] = FIELDS["radii_mm"]
ALWAYS = ("dimension_id", "from_distance_mm", "before_update_stamp", "attempted", "may_have_changed")


def validate_request(p, document_id, stamp, lease):
    require(set(p) == {"dimension_id", "value_mm", "from_distance_mm"}
            and type(stamp) is int and stamp >= 0
            and all(type(s) is str and re.fullmatch(pattern, s) for pattern, s in (
                ("d-[a-z0-9]{6}", document_id), ("l-[a-z0-9]{12}", lease), (ID["pattern"], p["dimension_id"]))),
            "point distance requires exact document, stamp, lease and driver without anchors")
    old, new = p["from_distance_mm"], p["value_mm"]
    require(all(type(v) in (float, int) and .01 <= v <= 10000 for v in (old, new))
            and abs(old-new) > 2*TOL, "point distance must change by more than 0.000002 mm")


def verify_radii(before, after):
    for index, (old, new) in enumerate(zip(before, after)):
        require(abs(old-new) <= FIXED_TOL,
                f"target hole radius changed: index={index} before_mm={old!r} after_mm={new!r} "
                f"delta_mm={new-old!r} tolerance_mm={FIXED_TOL}")


def verify_motion(before, after, axis, old, new):
    j = 1-axis
    start, end = (pair[1][axis]-pair[0][axis] for pair in (before, after))
    require(abs(abs(start)-old) <= TOL and abs(abs(end)-new) <= TOL and start*end > 0,
            f"wrong initial/final spacing or reversed centers: axis={axis} signed_mm={start!r}->{end!r} "
            f"expected_mm={old!r}->{new!r} tolerance_mm={TOL}")
    # The solver may split travel between centers, but never translate both
    # together or move either beyond the conservative clearance envelope.
    for i, (a, b) in enumerate(zip(before, after)):
        extent = math.copysign(1., start)*(new-old)*(1 if i else -1)
        require(abs(a[j]-b[j]) <= TOL and min(0., extent)-TOL <= b[axis]-a[axis] <= max(0., extent)+TOL,
                f"off-axis or excessive center movement: axis={axis} index={i} before_mm={a!r} "
                f"after_mm={b!r} signed_extent_mm={extent!r} tolerance_mm={TOL}")


def plan(rows, keys, axis, change):
    """Check the complete swept envelopes before writing, including non-target holes."""
    lines, circles = [], {}
    for k, row in rows.items():
        g = row["geometry"]
        require(row["construction"] is False, "construction geometry unsupported")
        if g["kind"] == "line":
            lines.append((point(g["start_mm"]), point(g["end_mm"])))
        else:
            require(g.get("complete_circle") and g["radius_mm"] > TOL, "only complete circles supported")
            circles[k] = point(g["center_mm"]), g["radius_mm"]
    require(len(lines) == 4 and 2 <= len(circles) <= 16 and len(set(keys)) == 2
            and all(k in circles for k in keys), "expected rectangular boundary and two to sixteen circles")
    xs, ys = zip(*(p for line in lines for p in line))
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    # Match each observed endpoint to exactly one extremal corner. A small
    # floating error must never turn ambiguous or repeated sides into a loop.
    sides = set()
    for line in lines:
        indices = []
        for end in line:
            hits = [i for i, corner in enumerate(corners) if math.dist(end, corner) <= FIXED_TOL]
            require(len(hits) == 1, f"axis-aligned rectangle required: endpoint_mm={end!r} "
                    f"corners_mm={corners!r} matches={hits} tolerance_mm={FIXED_TOL}")
            indices.append(hits[0])
        sides.add(tuple(sorted(indices)))
    require(sides == {(0, 1), (1, 2), (2, 3), (0, 3)}, "axis-aligned rectangle required")
    before = [circles[k][0] for k in keys]
    offset = before[1][axis] - before[0][axis]
    travel = math.copysign(1., offset)*change
    require(abs(offset)+change > TOL, "distance collapses")
    boxes = []
    for k, (xy, radius) in circles.items():
        v = -travel if k == keys[0] else travel if k == keys[1] else 0.
        lo, hi = list(xy), list(xy)
        lo[axis] += min(0., v)
        hi[axis] += max(0., v)
        require(min(lo[0]-x0, lo[1]-y0, x1-hi[0], y1-hi[1]) > radius+4*TOL, "boundary clearance")
        for a, b, r in boxes:
            gap = math.hypot(*(max(0., lo[i]-b[i], a[i]-hi[i]) for i in (0, 1)))
            require(gap > r+radius+4*TOL, "circle clearance")
        boxes.append((lo, hi, radius))
    return [list(v) for v in before], [circles[k][1] for k in keys]


def extend_schema(schema):
    # Preserve both original branches verbatim. The new discriminator may
    # never excuse missing evidence on a diameter or rectangle reply.
    from copy import deepcopy
    prior = deepcopy(schema)
    for field in ("$id", "$schema", "title"):
        prior.pop(field, None)
    props = {k: schema["properties"][k] for k in (
        "action", "ok", "error", "warnings", "session_id", "document", "value_mm", "sketch_id",
        "native_status", "needs_rebuild", "rebuilt")}
    props["point_distance"] = dict(type="object", properties={**FIELDS, **FORCE_FIELDS}, required=list(ALWAYS),
                                   additionalProperties=False)
    schema["properties"]["point_distance"] = props["point_distance"]
    branch = dict(type="object", properties=props, required=["ok", "action", "value_mm", "point_distance"],
                  additionalProperties=False)
    branch.update({"if": {"properties": {"ok": {"const": True}}},
                   "then": {"required": ["document", "session_id", "sketch_id", "native_status",
                                         "needs_rebuild", "rebuilt"], "not": {"required": ["error"]},
                            "properties": {"point_distance": {"required": list(FIELDS)}}},
                   "else": {"required": ["error"]}})
    schema["allOf"] = [{"if": {"required": ["point_distance"]}, "then": branch, "else": prior}]
    return schema


def validate_result(r):
    proof = r["point_distance"]
    check_force(r, proof)
    require(proof["attempted"] == proof["may_have_changed"], "inconsistent setter evidence")
    if not r["ok"]:
        return
    d = r["document"]
    old, new = proof["from_distance_mm"], r["value_mm"]
    require(d["type"] == 1 and d["active"] and d["modified"] and d["update_stamp"] > proof["before_update_stamp"]
            and r["rebuilt"] and r["native_status"] == r["needs_rebuild"] == 0 and proof["attempted"]
            and .01 <= new <= 10000 and abs(new-old) > 2*TOL and abs(proof["actual_mm"]-new) <= TOL,
            "inconsistent distance edit")
    verify_radii(proof["radii_mm"], proof["after_radii_mm"])
    verify_motion(proof["before_mm"], proof["after_mm"], "xy".index(proof["axis"]), old, new)


def validate_reply(name, response, request):
    from .result_schemas import validate_operation_result
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    Draft202012Validator(load_schema("response")).validate(response)
    r, p = response.get("result"), request["parameters"]
    if "from_distance_mm" not in p:
        require(not isinstance(r, dict) or "point_distance" not in r, "unexpected distance edit")
        if response["success"]:
            validate_operation_result(name, r)
        return
    require(response["request_id"] == request["request_id"], "distance request mismatch")
    if r is None:
        require(response["success"] is False, "missing result")
        return
    validate_operation_result(name, r)
    proof = r.get("point_distance", {})
    require(proof.get("dimension_id") == p["dimension_id"]
            and proof.get("before_update_stamp") == request["expected_update_stamp"]
            and proof.get("from_distance_mm") == p["from_distance_mm"] and r["value_mm"] == p["value_mm"]
            and r["ok"] is response["success"]
            and ("document" not in r or r["document"]["document_id"] == request["document_id"])
            and ("session_id" not in r or r["session_id"] == request["session_id"]), "distance reply mismatch")
