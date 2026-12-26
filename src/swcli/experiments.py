"""A single in-memory trial followed by an optional, separately authorized replay."""
import hashlib
import json
import math

from .parametric_edits import PREVIEW_FIELDS, VARIABLES, validate

PREVIEW = "document.preview-experiment"
APPLY = "document.apply-experiment"
OPERATIONS = (PREVIEW, APPLY)
ACTIVATION_UNWRITTEN = -2147483648
ACTIVATION_REVISION = "33.5.0"
POSTCONDITIONS = ("identities_verified", "files_unchanged", "configurations_unchanged",
                  "stamps_unchanged", "both_hidden", "both_healthy", "selection_empty",
                  "neither_requires_rebuild", "policy_restored")
BOOL = {"type": "boolean"}
TEXT = {"type": "string", "minLength": 1}
TOKEN = {"type": "string", "pattern": "^xp-[0-9a-f]{32}$", "maxLength": 35}
SHA = {"type": "string", "pattern": "^[0-9a-f]{64}$"}
FEATURE = {"name": TEXT, "kind": {"type": "string", "enum": [
    "Fillet", "Chamfer", "Cut", "Boss", "Extrusion", "BlendCut", "CirPattern", "LPattern", "MoveFace",
]}, "expected_suppressed": BOOL, "suppress": BOOL}
LENGTH = {"type": "number", "exclusiveMinimum": 0}
DIMENSION = {"name": TEXT, "kind": {"type": "string", "enum": [*FEATURE["kind"]["enum"], "ProfileFeature"]},
             "parameter": TEXT, "expected_mm": LENGTH, "value_mm": LENGTH}
VALUES = {"type": "array", "items": LENGTH, "minItems": 1, "maxItems": 32}
DIMENSION_RECEIPT = {"native_status": {"type": "integer"}, "before_mm": VALUES, "after_mm": VALUES}
BASE = {"configuration": TEXT, "configurations": {"type": "array", "items": TEXT,
        "minItems": 1, "maxItems": 32, "uniqueItems": True}, "source_modified": BOOL,
        "scope": {"type": "string", "enum": ["active-configuration", "all-configurations"]}}
OPTIONS = {"dimension": {"type": "object", "properties": DIMENSION,
                         "required": list(DIMENSION), "additionalProperties": False},
           "changes": PREVIEW_FIELDS["changes"], "feature": {"type": "object", "properties": FEATURE,
           "required": list(FEATURE), "additionalProperties": False}}
CONDITIONS = [{"oneOf": [{"required": [key]} for key in OPTIONS]},
              {"if": {"required": ["changes"]},
               "then": {"properties": {"scope": {"const": "all-configurations"}}},
               "else": {"properties": {"scope": {"const": "active-configuration"}}}}]
METRICS = ("added_mm3", "removed_mm3", "net_mm3", "intersection_mm3")


def _positive_length(value):
    try:
        return type(value) in (int, float) and math.isfinite(value) and value / 1000 > 0
    except OverflowError:
        return False


def check_plan(parameters):
    names = parameters["configurations"]
    if parameters["configuration"] not in names or len({n.casefold() for n in names}) != len(names):
        raise ValueError("provide all distinct configuration names including the active configuration")
    if len(OPTIONS.keys() & parameters.keys()) != 1:
        raise ValueError("provide exactly one feature, dimension or variable plan")
    if "changes" in parameters:
        if parameters["scope"] != "all-configurations":
            raise ValueError("variable edits require explicit all-configurations scope")
        validate(VARIABLES, parameters)
    elif "dimension" in parameters:
        item = parameters["dimension"]
        if (parameters["scope"] != "active-configuration"
                or any(name != name.strip() or any(c in name for c in '@"\r\n\0')
                       for name in (item["name"], item["parameter"]))
                or any(not _positive_length(item[k]) for k in ("expected_mm", "value_mm"))
                or abs(item["expected_mm"] - item["value_mm"]) <= 2e-6):
            raise ValueError("require separate feature and parameter names and changed length in active configuration")
    else:
        feature = parameters["feature"]
        if (parameters["scope"] != "active-configuration"
                or feature["suppress"] is feature["expected_suppressed"]):
            raise ValueError("change suppression in the active configuration only")


def fingerprint(parameters):
    # Bind the response without echoing a one-use credential.
    return hashlib.sha256(json.dumps(parameters, allow_nan=False, sort_keys=True,
                                     separators=(",", ":")).encode("utf8")).hexdigest()


def _check_activation(result):
    activation = result.get("activation")
    if activation is None:
        raise ValueError("missing snapshot activation receipt")
    attempted = activation["attempted"]
    basis, code = activation["verified_by"], activation["status"]
    proof = activation.get("postconditions")
    if (code is not None and (type(code) is not int or not attempted)
            or activation["status_returned"] is not (code not in (None, ACTIVATION_UNWRITTEN))):
        raise ValueError("inconsistent snapshot activation status")
    if basis == "hidden-pair-postconditions":
        if (code != ACTIVATION_UNWRITTEN or not proof or proof["revision"] != ACTIVATION_REVISION
                or not all(proof[key] is True for key in POSTCONDITIONS)
                or proof["copy_modified"] is not False
                or type(proof["source_stamp"]) is not int or type(proof["copy_stamp"]) is not int):
            raise ValueError("incomplete snapshot activation postconditions")
        if result["ok"] and (result["document"]["update_stamp"] != proof["source_stamp"]
                             or result["document"]["modified"] is not proof["source_modified"]):
            raise ValueError("snapshot activation source mismatch")
    elif (proof is not None or (basis == "already-active" and attempted)
          or (basis == "native-status" and code != 0)
          or (basis == "unverified" and (result["ok"] or result["copy_attempted"]))):
        raise ValueError("inconsistent snapshot activation evidence")


def check_result(name, result):
    preview = name == PREVIEW
    required = ("copy_attempted", "discarded", "source_unchanged", "save_attempted") if preview else (
        "ticket_consumed", "attempted", "may_have_changed")
    if not {"request_sha256", "cleanup_errors", "completed", *required} <= result.keys():
        raise ValueError("missing experiment mutation evidence")
    if preview:
        _check_activation(result)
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
    fields = {*DIMENSION_RECEIPT, "trial_difference_mm3"}
    if fields.intersection(result):
        if (not DIMENSION_RECEIPT.keys() <= result.keys()
                or ("trial_difference_mm3" in result) is preview
                or type(result["native_status"]) is not int or result["native_status"] != 0
                or not all(_positive_length(x) for x in result["before_mm"] + result["after_mm"])
                or (preview and max(result["added_mm3"], result["removed_mm3"]) <= 1e-6)
                or len(result["before_mm"]) != len(result["after_mm"])
                or (not preview and not 0 <= result["trial_difference_mm3"] <= 1e-6)):
            raise ValueError("incomplete dimension proof")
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
    if name == PREVIEW:
        proof = result["activation"].get("postconditions")
        if proof and (proof["configuration"] != plan["configuration"]
                      or proof["source_modified"] is not plan["source_modified"]
                      or proof["source_stamp"] != request["expected_update_stamp"]):
            raise ValueError("activation proof does not match the request")
    dimensional = "dimension" in plan
    if not dimensional and set(result).intersection((*DIMENSION_RECEIPT, "trial_difference_mm3")):
        raise ValueError("unexpected dimension evidence")
    if not result["ok"]:
        error = result["error"]
        if response["error"]["code"] == "NativeCommandRestoreFailed" and "worker_error" in error:
            # Keep the first trial error while the envelope retires the failed worker.
            error = error["worker_error"]
            if not isinstance(error, dict) or set(error) != {"type", "message"}:
                raise ValueError("invalid experiment worker error")
        if error["type"] != response["error"]["code"] or error["message"] != response["error"]["message"]:
            raise ValueError("experiment failure differs from envelope")
        return
    if dimensional:
        if not DIMENSION_RECEIPT.keys() <= result.keys():
            raise ValueError("missing dimension evidence")
        expected = ["SetSystemValue3"]
        before, after = result["before_mm"], result["after_mm"]
        names, spec = plan["configurations"], plan["dimension"]
        active = names.index(plan["configuration"])
        if (type(result["native_status"]) is not int or result["native_status"] != 0
                or len(before) != len(names) or len(after) != len(names)
                or abs(before[active] - spec["expected_mm"]) > 1e-6
                or abs(after[active] - spec["value_mm"]) > 1e-6
                or any(a != b for i, (a, b) in enumerate(zip(before, after)) if i != active)
                or (name == APPLY and not 0 <= result["trial_difference_mm3"] <= 1e-6)):
            raise ValueError("dimension result differs from the requested scope or trial")
    else:
        expected = (["SetSuppression2"] if "feature" in plan else [c["name"] for c in plan["changes"]])
    doc = result["document"]
    if (result["completed"] != [*expected, "ForceRebuild3"]
            or ("preview_id" in result) is not plan.get("prepare_apply", False)
            or (doc["update_stamp"] == request["expected_update_stamp"]) != (name == PREVIEW)
            or (name == PREVIEW and doc["modified"] is not plan["source_modified"])):
        raise ValueError("experiment reply does not prove the requested transition")
