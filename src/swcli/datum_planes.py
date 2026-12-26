"""Explicit datum references and signed offsets for single-configuration parts."""
from __future__ import annotations

import math

LIST = "plane.list"
CREATE = "plane.create"
EDIT = "plane.set-offset"
WRITES = (CREATE, EDIT)
OPERATIONS = (LIST, CREATE, EDIT)
PRIMARY = ("front", "top", "right")
LIMIT = 128
ID = {"type": "string", "pattern": r"^f-[a-z0-9]{6}$", "maxLength": 8}
OFFSET = {"type": "number", "minimum": -100000, "maximum": 100000, "not": {"const": 0}}
FIELDS = {
    LIST: {},
    CREATE: {"base_id": ID, "second_id": ID, "signed_offset_mm": OFFSET},
    EDIT: {"feature_id": ID, "base_id": ID, "expected_offset_mm": OFFSET,
           "signed_offset_mm": OFFSET},
}
HELP = {
    LIST: "List active part datum frames and live feature IDs. Local Z is the normal, translation in metres.",
    CREATE: "Create a signed offset along the base normal, or a mid-plane between distinct parallel planes.",
    EDIT: "Edit a leaf offset plane by verified base and previous signed distance. Change sign to flip.",
}


def catalog(operation):
    return {name: operation(
        name, fields, required=("base_id",) if name == CREATE else tuple(fields),
        parameter_conditions=[{"oneOf": [{"required": ["signed_offset_mm"]}, {"required": ["second_id"]}]}]
        if name == CREATE else None,
        document_id="required", expected_update_stamp="required",
        lease_id="required" if name in WRITES else "optional",
        description=HELP[name] + " Single configuration, idle, active SOLIDWORKS 2025 SP5 part. "
        "Writes require an empty selection and a lease. No automatic save or retry.")
        for name, fields in FIELDS.items()}


def require(value, message):
    if not value:
        raise ValueError(message)


def validate_request(name, params):
    keys = set(params)
    if name == CREATE:
        require(keys in ({"base_id", "second_id"}, {"base_id", "signed_offset_mm"}),
                "specify either a second plane or a signed distance")
    else:
        require(keys == set(FIELDS[name]), "unexpected datum parameters")
    ids = [p for k, p in params.items() if k.endswith("_id")]
    require(len(ids) == len(set(ids)), "distinct datum handles required")
    for key, value in params.items():
        if key.endswith("_mm"):
            require(type(value) in (int, float) and 1e-5 <= abs(value) <= 100000,
                    "signed distance magnitude must be 0.00001 to 100000 mm")
    if name == EDIT:
        require(abs(params["signed_offset_mm"] - params["expected_offset_mm"]) > 1e-6,
                "plane offset would be unchanged")


def _obj(fields):
    return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}


def result_fields():
    boolean = {"type": "boolean"}
    text = {"type": "string", "minLength": 1}
    frame = {"type": "array", "minItems": 16, "maxItems": 16, "items": {"type": "number"}}
    row = _obj({"feature_id": ID, "name": text, "plane_to_model": frame,
                "primary": {"type": "string", "enum": [*PRIMARY, "custom"]}})
    common = {
        "read_only": boolean, "configuration": text, "update_stamp": {"type": "integer", "minimum": 0},
        "mutation": _obj({k: boolean for k in ("attempted", "creation_returned", "may_have_changed")}),
        "cleanup_errors": {"type": "array", "items": _obj({"stage": text, "error": {"type": "string"}})},
    }
    edit = {
        "base": row, "plane": row, "signed_offset_mm": OFFSET,
        "constraints": {"type": "array", "minItems": 3, "maxItems": 3, "items": {"type": "integer"}},
        "references_verified": {"const": True}, "rebuilt": {"const": True},
    }
    required = ("document", "session_id", *common)
    return {
        LIST: (dict(common, planes={"type": "array", "items": row, "minItems": 3, "maxItems": LIMIT}),
               (*required, "planes")),
        CREATE: (dict(common, **edit, second=row, partial_feature_id=ID), (*required, *edit)),
        EDIT: (dict(common, **edit, previous_offset_mm=OFFSET), (*required, *edit, "previous_offset_mm")),
    }


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def check_frame(values):
    require(len(values) == 16 and all(type(x) in (float, int) and abs(x) < 1e9 for x in values),
            "invalid datum transform")
    x, y, z = values[:3], values[3:6], values[6:9]
    cross = [x[1]*y[2]-x[2]*y[1], x[2]*y[0]-x[0]*y[2], x[0]*y[1]-x[1]*y[0]]
    require(all(abs(_dot(axis, axis)-1) < 1e-9 for axis in (x, y, z))
            and abs(_dot(x, y)) < 1e-9 and math.dist(cross, z) < 1e-9
            and values[12:] == [1, 0, 0, 0], "datum frame must be right-handed and rigid")


def distance(base, other):
    check_frame(base)
    check_frame(other)
    n = base[6:9]
    require(min(math.dist(n, other[6:9]), math.dist(n, [-a for a in other[6:9]])) < 1e-8,
            "parallel plane references required")
    return 1000 * _dot(n, [b-a for a, b in zip(base[9:12], other[9:12])])


def check_rows(planes):
    require(len(planes) == len({row["feature_id"] for row in planes}), "duplicate datum identity")
    for row in planes:
        values = row["plane_to_model"]
        check_frame(values)
        if row["primary"] != "custom":
            axis = {"front": 2, "top": 1, "right": 0}[row["primary"]]
            require(abs(abs(values[6 + axis]) - 1) <= 1e-9 and math.dist(values[9:12], (0, 0, 0)) <= 1e-9,
                    "inconsistent standard plane")


def validate_result(name, result):
    mutation = result["mutation"]
    require(not mutation["attempted"] or mutation["may_have_changed"], "attempt without uncertainty")
    require(not mutation["creation_returned"] or (name == CREATE and mutation["attempted"]),
            "inconsistent plane creation")
    if name == LIST:
        require(not mutation["attempted"] and (not result["ok"] or not mutation["may_have_changed"]),
                "datum list must be passive")
    if not result["ok"]:
        return
    doc = result["document"]
    require(doc["active"] and doc["type"] == 1 and doc["update_stamp"] == result["update_stamp"]
            and not result["cleanup_errors"] and not result.get("warnings"), "inconsistent datum document")
    if name == LIST:
        check_rows(result["planes"])
        require(sorted(p["primary"] for p in result["planes"] if p["primary"] != "custom")
                == sorted(PRIMARY), "three unique primary planes required")
        return
    require(not result["read_only"] and doc["modified"] and mutation["attempted"]
            and mutation["creation_returned"] == (name == CREATE) and "partial_feature_id" not in result,
            "inconsistent datum write receipt")
    base, target, second = result["base"], result["plane"], result.get("second")
    check_rows([base, target] + ([second] if second else []))
    require(target["primary"] == "custom", "cannot write to a primary plane")
    origin = base["plane_to_model"]
    signed = result["signed_offset_mm"]
    require(1e-5 <= abs(signed) <= 100000
            and abs(distance(origin, target["plane_to_model"]) - signed) <= 1e-6,
            "signed offset differs from actual datum transform")
    if second:
        require(name == CREATE and abs(distance(origin, second["plane_to_model"])/2 - signed) <= 1e-6,
                "mid-plane does not bisect its references")
        constraints = [128, 128, 0]
    else:
        constraints = [264 if signed < 0 else 8, 0, 0]
    require(result["constraints"] == constraints and all(type(n) is int for n in result["constraints"]),
            "datum constraint flags differ")
    if name == EDIT:
        validate_request(EDIT, dict(base_id=base["feature_id"], feature_id=target["feature_id"],
                                    expected_offset_mm=result["previous_offset_mm"], signed_offset_mm=signed))


def correlate(name, result, params, stamp):
    if name == LIST:
        return
    require(result["update_stamp"] > stamp, "datum write did not advance update stamp")
    for key, field in (("base_id", "base"), ("second_id", "second"), ("feature_id", "plane")):
        if key in params:
            require(result[field]["feature_id"] == params[key], "datum reference differs from request")
    require(("second" in result) == ("second_id" in params), "unexpected mid-plane reference")
    for key, field in (("signed_offset_mm", "signed_offset_mm"), ("expected_offset_mm", "previous_offset_mm")):
        if key in params:
            require(abs(result[field] - params[key]) <= 1e-6, "datum offset differs from request")


def configure(actions, add_document, add_lease):
    for name, fields in FIELDS.items():
        p = actions.add_parser(name.split(".")[1], help=HELP[name], description=HELP[name])
        p.set_defaults(p7_operation=name)
        choices = p.add_mutually_exclusive_group(required=True) if name == CREATE else None
        for key in fields:
            if key == "feature_id":
                p.add_argument(key)
            else:
                group = choices if choices and key != "base_id" else p
                group.add_argument("--" + key.replace("_", "-"), required=group is p,
                                   type=float if key.endswith("_mm") else str)
        add_document(p, require_stamp=True, require_id=True)
        add_lease(p, required=name in WRITES)
        p.add_argument("--json", action="store_true", dest="as_json")
