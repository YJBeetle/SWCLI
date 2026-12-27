"""Verify opt-in diagnostics against the originating open or diagnose request."""

OPTIONS = {
    "document.open": ("explain_load", "load_diagnostics"),
    "document.diagnose": ("assembly_references", "assembly_references"),
}


def validate_reply(name, response, request):
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    if response["request_id"] != request["request_id"]:
        raise ValueError("diagnostic request ID mismatch")
    if "result" not in response:
        return
    params, result = request["parameters"], response["result"]
    key, field = OPTIONS[name]
    validate_operation_result(name, result)
    if result["ok"] is not response["success"] or (field in result and not params.get(key)):
        raise ValueError("unexpected diagnostic status or scope")
    if name == "document.open" and "api_errors" in result and "api_warnings" in result and field not in result:
        raise ValueError("missing file load flag diagnostics")
    if not result["ok"]:
        error = result["error"]
        if error["type"] != response["error"]["code"] or error["message"] != response["error"]["message"]:
            raise ValueError("diagnostic refusal differs from envelope")
        return
    if field not in result or result.get("session_id") != request["session_id"]:
        raise ValueError("diagnostic scope or session mismatch")
    if name == "document.open":
        if (result["read_only"] is not params.get("read_only", False)
                or result["configuration"] != (params.get("configuration") or None)
                or result.get("open_mode", {}).get("requested") != params.get("mode")):
            raise ValueError("diagnostic open options mismatch")
        return
    info, doc = result[field], result["document"]
    target, stamp = request.get("document_id"), request.get("expected_update_stamp")
    if (doc.get("active") is not True
            or (target not in (None, "current", "active") and target != doc.get("document_id"))
            or (stamp is not None and stamp != info["update_stamp"])
            or info["files_requested"] is not params.get("check_reference_files", False)
            or (info["pair"] or {}).get("names") != params.get("reference_pair")):
        raise ValueError("assembly reference request mismatch")
