"""Public contract for leased, active-document equation reads and single-row edits."""
import math
import re

READ = "document.equations"
SET = "document.set-equation"
OPERATIONS = (READ, SET)
PARAMETERS = {
    "configuration": {"type": "string", "minLength": 1},
    "name": {"type": "string", "minLength": 1, "maxLength": 128, "description": "Global variable name without quotes"},
    "expected": {"type": "string", "minLength": 1, "maxLength": 1024, "description": "Exact original equation including quoted name"},
    "expression": {"type": "string", "minLength": 1, "maxLength": 1024, "description": "Full replacement equation including quoted name"},
    "expected_value": {"type": "number", "description": "Expected evaluated value after rebuild"},
}


def _lhs(expression):
    match = re.fullmatch(r'\s*"([^"\r\n]+)"\s*=\s*(.+)', expression)
    if not match or not match[2].strip():
        raise ValueError("a full equation with a quoted name is required")
    return match[1]


def validate_request(operation, values, document_id, stamp, lease):
    if type(document_id) is not str or not re.fullmatch(r"d-[0-9a-hjkmnp-tv-z]{6}", document_id):
        raise ValueError("equations require the active document's explicit ID")
    if type(stamp) is not int or stamp < 0:
        raise ValueError("equations require a nonnegative update stamp")
    if type(lease) is not str or not re.fullmatch(r"l-[0-9a-hjkmnp-tv-z]{12}", lease):
        raise ValueError("equations require an explicit lease")
    if operation == SET:
        for key in ("configuration", "name", "expected", "expression"):
            if (not values[key].strip() or any(c in values[key] for c in "\r\n\0")
                    or len(values[key]) > PARAMETERS[key].get("maxLength", math.inf)):
                raise ValueError(f"invalid equation field {key}")
        if (_lhs(values["expected"]) != values["name"] or _lhs(values["expression"]) != values["name"]
                or values["expected"] == values["expression"]):
            raise ValueError("both equations must target the named variable and differ")


def validate_result(operation, result):
    if operation == SET and result["attempted"] != result["may_have_changed"]:
        raise ValueError("inconsistent equation mutation flags")
    if not result["ok"]:
        return
    doc = result["document"]
    if (not doc.get("document_id") or doc.get("active") is not True
            or type(doc["type"]) is not int or doc["type"] not in (1, 2)
            or type(doc["update_stamp"]) is not int or doc["update_stamp"] < 0
            or not result["configuration"].strip()):
        raise ValueError("active part or assembly and configuration required")
    for rows in (result["equations"], result.get("before_equations", [])):
        for i, row in enumerate(rows):
            if (type(row["index"]) is not int or row["index"] != i or not row["expression"].strip()
                    or not math.isfinite(row["value"]) or type(row["configuration_option"]) is not int):
                raise ValueError("invalid equation row")
    if operation == SET:
        before, after = result["before_equations"], result["equations"]
        if (len(before) != len(after) or type(result["needs_rebuild"]) is not int
                or not doc["path"] or not doc["modified"]):
            raise ValueError("invalid equation edit receipt")
        changed = [(a, b) for a, b in zip(before, after) if a != b]
        if len(changed) != 1:
            raise ValueError("exactly one equation must change")
        a, b = changed[0]
        if (not a["global_variable"] or not b["global_variable"] or a["expression"] == b["expression"]
                or _lhs(a["expression"]) != _lhs(b["expression"])
                or a["configuration_option"] != 2 or b["configuration_option"] != 2):
            raise ValueError("invalid equation target")


def validate_reply(name, response, request):
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    if response["request_id"] != request["request_id"]:
        raise ValueError("equation request ID mismatch")
    if "result" not in response:
        return
    result = response["result"]
    validate_operation_result(name, result)
    if (result["ok"] is not response["success"]
            or ("session_id" in result and result["session_id"] != request["session_id"])
            or ("document" in result and result["document"].get("document_id") != request["document_id"])):
        raise ValueError("equation receipt context mismatch")
    if not result["ok"]:
        return
    if name == READ:
        if result["document"]["update_stamp"] != request["expected_update_stamp"]:
            raise ValueError("equation read stamp mismatch")
        return
    p = request["parameters"]
    before = result["before_equations"]
    targets = [r for r in before
               if r["global_variable"] and _lhs(r["expression"]).casefold() == p["name"].casefold()]
    if (result["configuration"] != p["configuration"] or len(targets) != 1
            or targets[0]["expression"] != p["expected"]):
        raise ValueError("equation precondition mismatch")
    row = result["equations"][targets[0]["index"]]
    if (row["expression"] != p["expression"]
            or not math.isclose(row["value"], p["expected_value"], rel_tol=1e-9, abs_tol=1e-8)):
        raise ValueError("equation postcondition mismatch")
