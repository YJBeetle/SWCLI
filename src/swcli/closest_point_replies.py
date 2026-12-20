"""Bind nearest face observations to the submitted part, points and options."""

OPERATIONS = ("entity.closest-points",)


def validate_reply(name, response, request):
    from jsonschema import Draft202012Validator

    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    if response["request_id"] != request["request_id"]:
        raise ValueError("closest point request ID mismatch")
    if "result" not in response:
        return
    result = response["result"]
    validate_operation_result(name, result)
    if result["ok"] is not response["success"] or result.get("session_id") != request["session_id"]:
        raise ValueError("closest point status or session mismatch")
    if not result["ok"]:
        return
    params = request["parameters"]
    doc = result["document"]
    samples = result["samples"]
    if ((request.get("document_id") is not None and doc["document_id"] != request["document_id"])
            or (request.get("expected_update_stamp") is not None
                and doc["update_stamp"] != request["expected_update_stamp"])
            or [row["input_mm"] for row in samples] != params["points_mm"]
            or ("ties" in samples[0]) != params.get("tie_details", False)
            or ("outward_normal" in samples[0]) != params.get("normals", False)
            or {row["face_id"] for row in result.get("candidates", [])} != set(params.get("face_ids", []))):
        raise ValueError("closest point result differs from request")
