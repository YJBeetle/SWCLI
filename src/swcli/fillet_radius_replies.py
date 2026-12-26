"""Bind fillet edits to the requested feature and both radii."""

from .fillet_radius_contract import OPERATION

OPERATIONS = (OPERATION, "feature.fillet")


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
    if result["ok"] is not response["success"]:
        raise ValueError("fillet status mismatch")
    if name == "feature.fillet":
        params = request["parameters"]
        for key in ("entity_id", "second_entity_id", "radius_mm"):
            if result.get(key) != params.get(key):
                raise ValueError(f"fillet {key} mismatch")
        if result["ok"] and ("references" in result) != params.get("include_references", False):
            raise ValueError("fillet reference capture mismatch")
        if "second_entity_id" in params and result["ok"]:
            if (result.get("session_id") != request["session_id"]
                    or result.get("document", {}).get("document_id") != request["document_id"]
                    or result["document"]["update_stamp"] == request["expected_update_stamp"]):
                raise ValueError("paired fillet document, session or stamp mismatch")
        return
    for key in ("feature_id", "radius_mm", "expected_radius_mm"):
        if result.get(key) != request["parameters"].get(key):
            raise ValueError(f"fillet {key} mismatch")
    # A failed final document description can leave only mutation evidence.
    if result["ok"] or "session_id" in result or "document" in result:
        if (result.get("session_id") != request["session_id"]
                or result.get("document", {}).get("document_id") != request["document_id"]):
            raise ValueError("fillet session or document mismatch")
    if result["ok"] and result["document"]["update_stamp"] == request["expected_update_stamp"]:
        raise ValueError("unchanged fillet stamp")
    expected = 2 if "second_edge" in request["parameters"].get("references", {}) else 1
    for key in ("before", "after"):
        if key in result and result[key]["definition"]["edge_count"] != expected:
            raise ValueError("fillet edge count differs from references")
