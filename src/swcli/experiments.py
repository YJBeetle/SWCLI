"""A single in-memory trial followed by an optional, separately authorized replay."""
import hashlib
import json
import math

from .parametric_edits import PREVIEW_FIELDS, VARIABLES, validate

PREVIEW = "document.preview-experiment"
APPLY = "document.apply-experiment"
OPERATIONS = (PREVIEW, APPLY)
BOOL = {"type": "boolean"}
TEXT = {"type": "string", "minLength": 1}
TOKEN = {"type": "string", "pattern": "^xp-[0-9a-f]{32}$", "maxLength": 35}
SHA = {"type": "string", "pattern": "^[0-9a-f]{64}$"}
FEATURE = {"name": TEXT, "kind": {"type": "string", "enum": [
    "Fillet", "Chamfer", "Cut", "Boss", "Extrusion", "BlendCut", "CirPattern", "LPattern", "MoveFace",
]}, "expected_suppressed": BOOL, "suppress": BOOL}
BASE = {"configuration": TEXT, "configurations": {"type": "array", "items": TEXT,
        "minItems": 1, "maxItems": 32, "uniqueItems": True}, "source_modified": BOOL,
        "scope": {"type": "string", "enum": ["active-configuration", "all-configurations"]}}
OPTIONS = {"changes": PREVIEW_FIELDS["changes"], "feature": {"type": "object", "properties": FEATURE,
           "required": list(FEATURE), "additionalProperties": False}}
CONDITIONS = [{"oneOf": [{"required": ["changes"], "properties": {"scope": {"const": "all-configurations"}}},
                          {"required": ["feature"], "properties": {"scope": {"const": "active-configuration"}}}]},
              {"not": {"required": ["changes", "feature"]}}]
METRICS = ("added_mm3", "removed_mm3", "net_mm3", "intersection_mm3")


def check_plan(parameters):
    names = parameters["configurations"]
    if parameters["configuration"] not in names or len({n.casefold() for n in names}) != len(names):
        raise ValueError("provide all distinct configuration names including the active configuration")
    if ("changes" in parameters) == ("feature" in parameters):
        raise ValueError("provide exactly one feature or one variable plan")
    if "changes" in parameters:
        if parameters["scope"] != "all-configurations":
            raise ValueError("variable edits require explicit all-configurations scope")
        validate(VARIABLES, parameters)
    else:
        feature = parameters["feature"]
        if (parameters["scope"] != "active-configuration"
                or feature["suppress"] is feature["expected_suppressed"]):
            raise ValueError("change suppression in the active configuration only")


def fingerprint(parameters):
    # Bind the response without echoing a one-use credential.
    return hashlib.sha256(json.dumps(parameters, allow_nan=False, sort_keys=True,
                                     separators=(",", ":")).encode("utf8")).hexdigest()


def check_result(name, result):
    preview = name == PREVIEW
    required = ("copy_attempted", "discarded", "source_unchanged", "save_attempted") if preview else (
        "ticket_consumed", "attempted", "may_have_changed")
    if not {"request_sha256", "cleanup_errors", "completed", *required} <= result.keys():
        raise ValueError("missing experiment mutation evidence")
    if not preview and result["attempted"] and not (result["ticket_consumed"] and result["may_have_changed"]):
        raise ValueError("unbound experiment write")
    if not result["ok"]:
        if set(result).intersection((*METRICS, "preview_id")):
            raise ValueError("failed trial published a credential or measurements")
        return
    if (not all(result[k] is True for k in required) or result["cleanup_errors"]
            or len(result["completed"]) < 2 or result["completed"][-1] != "ForceRebuild3"
            or not result["document"]["active"] or result["document"]["type"] != 1):
        raise ValueError("incomplete experiment proof")
    if preview:
        if (result["api_saved"] is not True or result["save_errors"] or result["save_warnings"]
                or not all(math.isfinite(result[k]) for k in METRICS)
                or not math.isclose(result["added_mm3"] - result["removed_mm3"],
                                    result["net_mm3"], abs_tol=1e-6, rel_tol=0)):
            raise ValueError("invalid experiment snapshot or volumes")
    elif (not result["document"]["modified"] or not math.isfinite(result["volume_mm3"])
          or result["volume_mm3"] <= 0):
        raise ValueError("unverified experiment application")


def validate_reply(name, response, request):
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    if response["request_id"] != request["request_id"] or (response["success"] and "result" not in response):
        raise ValueError("missing or miscorrelated experiment reply")
    if "result" not in response:
        return
    result = response["result"]
    validate_operation_result(name, result)
    plan = request["parameters"]
    if (result["ok"] is not response["success"] or result.get("session_id") != request["session_id"]
            or result["request_sha256"] != fingerprint(plan)
            or ("document" in result and result["document"]["document_id"] != request["document_id"])):
        raise ValueError("experiment status, plan, session or document mismatch")
    if not result["ok"]:
        error = result["error"]
        if error["type"] != response["error"]["code"] or error["message"] != response["error"]["message"]:
            raise ValueError("experiment failure differs from envelope")
        return
    expected = (["SetSuppression2"] if "feature" in plan else [c["name"] for c in plan["changes"]])
    doc = result["document"]
    if (result["completed"] != [*expected, "ForceRebuild3"]
            or ("preview_id" in result) is not plan.get("prepare_apply", False)
            or (doc["update_stamp"] == request["expected_update_stamp"]) != (name == PREVIEW)
            or (name == PREVIEW and doc["modified"] is not plan["source_modified"])):
        raise ValueError("experiment reply does not prove the requested transition")
