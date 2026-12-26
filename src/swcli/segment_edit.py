"""One explicit change to an unconstrained, unconsumed 2D sketch."""
import math
import re

OP = "sketch.edit-segment"
OPERATIONS = (OP,)
ACTIONS = ("add-line", "add-arc", "add-circle", "delete", "set-construction")
ID = {"type": "string", "pattern": "^se-[0-9a-f]{32}$", "maxLength": 35}
POINT = {"type": "array", "items": {"type": "number", "minimum": -100000, "maximum": 100000},
         "minItems": 2, "maxItems": 2}
PARAMETERS = {
    "sketch_id": {"type": "string", "pattern": "^s-[a-z0-9]{6}$", "maxLength": 8},
    "mode": {"type": "string", "enum": list(ACTIONS)},
    "segment_id": ID, "construction": {"type": "boolean"},
    "start_mm": POINT, "end_mm": POINT, "center_mm": POINT,
    "radius_mm": {"type": "number", "minimum": 0.001, "maximum": 100000},
    "rotation": {"type": "integer", "enum": [-1, 1]},
}
FIELDS = {"add-line": ("start_mm", "end_mm"), "add-circle": ("center_mm", "radius_mm"),
          "add-arc": ("start_mm", "end_mm", "center_mm", "rotation"),
          "delete": ("segment_id",), "set-construction": ("segment_id", "construction")}
REQUIRED = ("sketch_id", "mode")
CONDITIONS = [
    {"if": {"properties": {"mode": {"const": mode}}}, "then": {
        "required": list(fields), "properties": {key: False for key in PARAMETERS
            if key not in REQUIRED + fields and not (mode.startswith("add-") and key == "construction")}}}
    for mode, fields in FIELDS.items()]
LEDGER = ("attempted", "write_attempted", "write_returned", "may_have_changed", "rebuilt")
COUNT = {"type": "integer", "minimum": 1, "maximum": 256}
STAMP = {"type": "integer", "minimum": 0}
RESULT = {
    "input": {"type": "object", "additionalProperties": False, "properties": PARAMETERS,
              "required": list(REQUIRED), "allOf": CONDITIONS},
    **{k: {"type": "boolean"} for k in LEDGER},
    "cleanup_errors": {"type": "array", "items": {"type": "string"}},
    "before_update_stamp": STAMP, "final_update_stamp": STAMP, "ordinary_update_stamp": STAMP,
    "force_rebuild_attempted": {"const": True}, "force_rebuilt": {"type": "boolean"},
    "before_count": COUNT, "after_count": COUNT, "verified_others": {"type": "integer", "minimum": 0},
    "constraint_status": {"type": "integer", "enum": [2, 3]},
    "new_segment_id": ID, "construction": {"type": "boolean"},
}
ALWAYS = ("input", *LEDGER, "cleanup_errors", "before_update_stamp")
SUCCESS = ("document", "session_id", *ALWAYS, "before_count", "after_count", "verified_others",
           "final_update_stamp", "constraint_status")


def require(test, message):
    if not test:
        raise ValueError(message)


def validate(values):
    mode = values["mode"]
    fields = set(REQUIRED + FIELDS[mode])
    if mode.startswith("add-") and "construction" in values:
        fields.add("construction")
    require(set(values) == fields, "fields do not match segment edit mode")
    if "segment_id" in values:
        require(re.fullmatch(ID["pattern"], values["segment_id"]), "expected one segment ID")
    for name in ("start_mm", "end_mm", "center_mm", "radius_mm"):
        if name in values:
            coordinates = [values[name]] if name == "radius_mm" else values[name]
            require(all(type(v) in (int, float) and -100000 <= v <= 100000 and math.isfinite(v)
                        for v in coordinates), "nonfinite or invalid local coordinate")
    if "start_mm" in values:
        require(math.dist(values["start_mm"], values["end_mm"]) >= .001, "coincident endpoints")
    if mode == "add-arc":
        a, b = [math.dist(values[key], values["center_mm"]) for key in ("start_mm", "end_mm")]
        require(type(values["rotation"]) is int and .001 <= a <= 100000 and abs(a-b) <= 1e-7,
                "expected equal endpoint radii and integer rotation")


def validate_result(result):
    values = result["input"]
    validate(values)
    require(result["attempted"] == result["may_have_changed"]
            and result["attempted"] >= result["write_attempted"] >= result["write_returned"] >= result["rebuilt"],
            "inconsistent segment mutation ledger")
    forced = {"force_rebuild_attempted", "force_rebuilt", "ordinary_update_stamp"}
    if forced.intersection(result):
        require(forced.issubset(result) and result["rebuilt"] is True
                and result["ordinary_update_stamp"] == result["before_update_stamp"]
                and (not result["ok"] or result["force_rebuilt"] is True), "unverified forced rebuild")
    if not result["ok"]:
        require("new_segment_id" not in result, "unverified segment ID")
        return
    mode = values["mode"]
    require(all(result[k] is True for k in LEDGER) and not result["cleanup_errors"], "incomplete edit")
    require(result["document"]["update_stamp"] == result["final_update_stamp"] > result["before_update_stamp"]
            and result["document"]["active"] and result["document"]["modified"], "missing edit stamp")
    others = result["before_count"] - int(not mode.startswith("add-"))
    require(result["verified_others"] == others and result["after_count"] == others + int(mode != "delete"),
            "incomplete sketch verification")
    if mode == "delete":
        require("new_segment_id" not in result and "construction" not in result, "deleted ID still present")
    else:
        require(result.get("new_segment_id") and result["new_segment_id"] != values.get("segment_id")
                and result.get("construction") is values.get("construction", False), "wrong segment edit result")


def validate_reply(name, response, request):
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    require(response["request_id"] == request["request_id"], "segment edit request ID mismatch")
    result = response.get("result")
    if result is None:
        require(not response["success"], "missing segment edit result")
        return
    validate_operation_result(name, result)
    require(result["ok"] is response["success"] and result["input"] == request["parameters"]
            and result["before_update_stamp"] == request["expected_update_stamp"], "wrong segment edit request")
    if result["ok"] or "document" in result or "session_id" in result:
        require(result.get("session_id") == request["session_id"]
                and result.get("document", {}).get("document_id") == request["document_id"],
                "wrong segment edit target")


def validate_snapshot(result):
    rows = result["segments"]
    require("material_profiles" not in result and "circle_relations" not in result
            and 1 <= len(rows) <= 256 and len(rows) == result["segment_count"]
            and result["profile_segment_count"] == sum(not r["construction"] for r in rows)
            and not result["editing"] and result["geometry_complete"], "invalid segment snapshot")
    issued = set()
    for i, row in enumerate(rows):
        geometry, refs = row["geometry"], row["references"]
        kind = row["type_code"]
        require(row["index"] == i and type(kind) is int and kind in (0, 1)
                and geometry["kind"] == ("line", "arc")[kind], "unreadable segment")
        roles = {"segment"}
        if kind:
            roles.add("center")
            require(math.isfinite(geometry["radius_mm"]) and geometry["radius_mm"] > 0, "invalid radius")
        full = geometry.get("complete_circle", False)
        require(type(full) is bool and ("complete_circle" in geometry) == bool(kind),
                "invalid circle classification")
        if kind and not full:
            require(type(row.get("rotation")) is int and row["rotation"] in (-1, 1), "invalid arc rotation")
        if not full:
            roles.update(("start", "end"))
            require(math.isfinite(row["length_mm"]) and row["length_mm"] > 0, "invalid segment length")
        require(("rotation" in row) == bool(kind and not full)
                and ("length_mm" in row) == (not full)
                and set(refs) == roles and len(set(refs.values())) == len(roles)
                and not issued.intersection(refs.values()), "ambiguous segment references or trim")
        issued.update(refs.values())
        for role in ("start", "end", "center"):
            require((role + "_mm" in geometry) == (role in roles), "unexpected point role")
            if role in roles:
                p = geometry[role + "_mm"]
                require(all(math.isfinite(p[k]) for k in "xyz") and abs(p["z"]) <= 1e-6,
                        "point outside sketch plane")
    require("matched_element_id" not in result or result["matched_element_id"] in issued,
            "unbound segment reference")
