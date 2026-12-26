"""Bind a guided loft verification to its exact feature and optional topology."""
from .parametric_edits import LOFT_SCOPE, loft_reference_digest, loft_target
from .topology_references import document_path

OPERATIONS = (LOFT_SCOPE,)


def validate_reply(name, response, request):
    from jsonschema import Draft202012Validator

    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    if response["request_id"] != request["request_id"]:
        raise ValueError("loft verification request ID mismatch")
    if "result" not in response:
        return
    result = response["result"]
    validate_operation_result(name, result)
    if result["ok"] is not response["success"] or result.get("session_id") != request["session_id"]:
        raise ValueError("loft verification status or session mismatch")
    doc = result.get("document")
    if doc is not None and doc["document_id"] != request["document_id"]:
        raise ValueError("loft verification document mismatch")
    params, proof = request["parameters"], result.get("loft_scope")
    if proof is None:
        if result["attempted"]:
            raise ValueError("missing loft access evidence")
        return
    if (proof["stamp_before"] != request["expected_update_stamp"]
            or proof["feature_name"] != params["feature_name"]
            or proof["feature_index"] != params["feature_index"]):
        raise ValueError("loft feature or update stamp mismatch")
    # A preflight failure (for example, a foreign path) may not establish
    # a body mapping. A successful or attempted verification must bind it.
    if not result["attempted"] and "target_body_index" not in proof:
        return
    snapshot = loft_target(params, request["expected_update_stamp"])
    if (params.get("target_body_index") != proof.get("target_body_index")
            or (snapshot is not None and (
                len(snapshot["bodies"]) != proof["solid_count"]
                or proof["target_reference_sha256"] != loft_reference_digest(params["target_reference"])))):
        raise ValueError("loft target snapshot or body mismatch")
    if "empty_scope_rollback_order" in proof and (
            response["error"]["code"] != result["error"]["type"]
            or response["error"]["message"] != result["error"]["message"]):
        raise ValueError("inconsistent empty loft scope refusal")
    complete = result["ok"] or "empty_scope_rollback_order" in proof
    if complete and (doc["type"] != 1 or not doc["active"]
                     or result["parametric"]["configuration"] != params["configuration"]
                     or snapshot is not None and document_path(doc["path"]) != snapshot["document_path"]):
        raise ValueError("loft result is outside the requested document or configuration")
