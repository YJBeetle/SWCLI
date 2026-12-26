"""Request and evidence contract for uniform, explicit edge fillets."""
import base64
import math
import re

OP = "feature.fillet-edges"
OPERATIONS = (OP,)
MAX = 64
DESCRIPTION = ("Create, inspect or edit a constant-radius circular edge fillet in the active single-solid part. "
               "inspect uses temporary selection access and changes the stamp. edit requires the original "
               "definition, current IDs to add and original references to remove. No automatic save or retry.")
REF = {"type": "string", "minLength": 4, "maxLength": 87384}
RADIUS = {"type": "number", "exclusiveMinimum": 2e-6}
FEATURE = {"type": "string", "pattern": "^f-[a-z0-9]{6}$"}


def _array(item):
    return {"type": "array", "items": item, "minItems": 1, "maxItems": MAX, "uniqueItems": True}


def _object(fields, required=None):
    return {"type": "object", "properties": fields, "additionalProperties": False,
            "required": list(fields if required is None else required)}


DEFINITION = _object(dict(fillet=REF, edges=_array(REF), radius_mm=RADIUS, tangent_propagation={"type": "boolean"}))
FIELDS = dict(mode={"type": "string", "enum": ["create", "inspect", "edit"]}, feature_id=FEATURE,
              expected=DEFINITION, add_entity_ids=_array({"type": "string", "pattern": "^e-[a-z0-9]{6}$"}),
              remove_references=_array(REF), radius_mm=RADIUS, tangent_propagation={"type": "boolean"})
CONDITIONS = [
    {"if": {"properties": {"mode": {"const": mode}}},
     "then": {"required": required, "properties": {key: False for key in excluded}}}
    for mode, required, excluded in (
        ("create", ["add_entity_ids", "radius_mm", "tangent_propagation"], ["feature_id", "expected", "remove_references"]),
        ("inspect", ["feature_id"], ["add_entity_ids", "remove_references", "radius_mm", "tangent_propagation"]),
        ("edit", ["feature_id", "expected"], []),
    )
]
FLAGS = ("selection_attempted", "creation_attempted", "creation_returned", "selection_access_attempted",
         "setter_attempted", "commit_attempted", "committed", "may_have_changed")
RESULT = dict(requested=_object(FIELDS, ["mode"]), feature_id=FEATURE, before=DEFINITION, after=DEFINITION,
              mutation=_object({key: {"type": "boolean"} for key in FLAGS}), rollback_restored={"type": ["boolean", "null"]},
              cleanup_errors={"type": "array", "items": _object({"stage": {"type": "string"}, "error": {"type": "string"}})},
              native_acceptance={"const": False}, rebuilt={"type": "boolean"},
              before_volume_mm3={"type": "number", "exclusiveMinimum": 0},
              after_volume_mm3={"type": "number", "exclusiveMinimum": 0})
REQUIRED = tuple(k for k in RESULT if k != "before") + ("document", "session_id")


def decode(token):
    raw = base64.b64decode(token, validate=True)
    if not 0 < len(raw) <= 65536 or encode(raw) != token:
        raise ValueError("noncanonical fillet reference")
    return raw


def encode(raw):
    return base64.b64encode(raw).decode("ascii")


def _radius(value):
    if (type(value) not in (float, int) or not 2e-6 < value < 2**33 or math.ulp(value) > 1e-6):
        raise ValueError("unresolvable fillet radius")


def check_definition(value):
    _radius(value["radius_mm"])
    refs = [value["fillet"], *value["edges"]]
    if len(set(refs)) != len(refs):
        raise ValueError("duplicate fillet references")
    for ref in refs:
        decode(ref)


def validate(values):
    from jsonschema import Draft202012Validator

    schema = dict(_object(FIELDS, ["mode"]), allOf=CONDITIONS)
    if not Draft202012Validator(schema).is_valid(values):
        raise ValueError("invalid fillet edge options")
    if "radius_mm" in values:
        _radius(values["radius_mm"])
    if any(not re.fullmatch("e-[0-9a-z]{6}", item) for item in values.get("add_entity_ids", [])):
        raise ValueError("invalid edge ID")
    if "feature_id" in values and not re.fullmatch("f-[0-9a-z]{6}", values["feature_id"]):
        raise ValueError("invalid feature ID")
    if "expected" in values:
        check_definition(values["expected"])
    if values["mode"] == "edit":
        source = values["expected"]
        removed = values.get("remove_references", [])
        if not set(removed) <= set(source["edges"]):
            raise ValueError("removals must be original edge references")
        added = values.get("add_entity_ids", [])
        if not 1 <= len(source["edges"]) - len(removed) + len(added) <= MAX:
            raise ValueError("invalid resulting edge count")
        if not (removed or added or any(key in values and values[key] != source[key]
                                       for key in ("radius_mm", "tangent_propagation"))):
            raise ValueError("no fillet change requested")


def validate_result(result):
    values = result["requested"]
    validate(values)
    if "feature_id" in values and result.get("feature_id") != values["feature_id"]:
        raise ValueError("fillet feature differs")
    for key in ("before", "after"):
        if key in result:
            check_definition(result[key])
    mutation = result["mutation"]
    mode = values["mode"]
    if (mutation["creation_returned"] and not mutation["creation_attempted"]
            or mutation["creation_attempted"] and not mutation["selection_attempted"]
            or mutation["setter_attempted"] and not mutation["selection_access_attempted"]
            or mutation["commit_attempted"] and not mutation["setter_attempted"]
            or mutation["committed"] and not mutation["commit_attempted"]
            or mutation["selection_attempted"] and mode != "create"
            or mutation["setter_attempted"] and mode != "edit"
            or any(mutation.values()) and not mutation["may_have_changed"]):
        raise ValueError("contradictory fillet mutation")
    if not result["ok"]:
        return
    after = result["after"]
    if ("before" in result) != (mode == "edit") or result.get("before") != (
            values.get("expected") if mode == "edit" else None):
        raise ValueError("fillet source differs")
    source = values.get("expected", {})
    for key in ("radius_mm", "tangent_propagation", "fillet"):
        target = values.get(key, source.get(key))
        if target is not None and after[key] != target:
            raise ValueError("fillet definition differs")
    if mode != "inspect" or source:
        retained = [ref for ref in source.get("edges", []) if ref not in values.get("remove_references", [])]
        if (after["edges"][:len(retained)] != retained
                or len(after["edges"]) != len(retained) + len(values.get("add_entity_ids", []))
                or set(after["edges"]) & set(values.get("remove_references", []))):
            raise ValueError("fillet edge set differs")
    for key in FLAGS:
        expected = (key in ("selection_access_attempted", "may_have_changed") or
                    (mode == "create" and key in ("selection_attempted", "creation_attempted", "creation_returned")) or
                    (mode == "edit" and key in ("setter_attempted", "commit_attempted", "committed")))
        if mutation[key] is not expected:
            raise ValueError("inconsistent fillet mutation")
    doc = result["document"]
    if (doc["type"] != 1 or doc["active"] is not True or result["cleanup_errors"]
            or result["rollback_restored"] is not True or result["rebuilt"] != (mode != "inspect")
            or mode != "inspect" and doc["modified"] is not True
            or mode == "inspect" and not math.isclose(result["before_volume_mm3"], result["after_volume_mm3"],
                                                       abs_tol=1e-6, rel_tol=1e-10)
            or not all(math.isfinite(result[k]) for k in ("before_volume_mm3", "after_volume_mm3"))):
        raise ValueError("fillet state or cleanup differs")


def validate_reply(name, response, request):
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    if response["request_id"] != request["request_id"]:
        raise ValueError("fillet request ID mismatch")
    if "result" not in response:
        if response["success"]:
            raise ValueError("missing fillet result")
        return
    result = response["result"]
    validate_operation_result(name, result)
    if result["ok"] is not response["success"] or result["requested"] != request["parameters"]:
        raise ValueError("fillet request mismatch")
    if result["ok"] or "document" in result or "session_id" in result:
        if (result.get("session_id") != request["session_id"]
                or result.get("document", {}).get("document_id") != request["document_id"]):
            raise ValueError("fillet context mismatch")
    if result["ok"] and (type(result["document"]["update_stamp"]) is not int
                         or result["document"]["update_stamp"] <= request["expected_update_stamp"]):
        raise ValueError("missing fillet stamp transition")
