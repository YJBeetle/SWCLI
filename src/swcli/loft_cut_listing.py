"""Bind opt-in BlendCut listings to the feature.list request, including empty lists."""

from jsonschema import Draft202012Validator

from .protocol import load_schema
from .result_schemas import validate_operation_result


def validate_reply(name, response, request):
    Draft202012Validator(load_schema("response")).validate(response)
    if response["request_id"] != request["request_id"]:
        raise ValueError("feature.list request ID mismatch")
    if "result" not in response:
        return
    result = response["result"]
    validate_operation_result(name, result)
    if result["ok"] is not response["success"]:
        raise ValueError("feature.list status mismatch")
    if not result["ok"]:
        return
    params = request["parameters"]
    document = result["document"]
    target = request.get("document_id")
    stamp = request.get("expected_update_stamp")
    if (params.get("loft_cuts") is not True or result["scope"] != "part-loft-cuts"
            or result["count"] > params.get("max_features", 1000)
            or result.get("session_id") != request["session_id"]
            or not document.get("document_id")
            or (target == "active" and document.get("active") is not True)
            or (target is None and document.get("current") is not True)
            or (target not in (None, "active") and document["document_id"] != target)
            or (stamp is not None and document["update_stamp"] != stamp)):
        raise ValueError("feature.list loft cut receipt differs from request")
