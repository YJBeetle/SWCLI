"""Request-bound validation for equation-curve edits and single-edge chamfers."""

import json

from . import equation_curve, guide_twelfth
from .parametric_edits import CURVE

CHAMFER = "feature.chamfer"
OPERATIONS = (CURVE, CHAMFER)


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _validate_curve(result, request):
    params = request["parameters"]
    frame = result["parametric"]
    rollback = "restore_before_feature" in params
    steps = ["SetEquationParameters2", "ForceRebuild3"]
    if rollback:
        steps.insert(0, "roll-to-end")
    _require(result["completed"] == steps and result["needs_rebuild"] == 0
             and result["diagnostics"]["healthy"] and not result["diagnostics"]["truncated"],
             "curve write or rebuild was not verified")
    _require(frame["configuration"] == params["configuration"] and frame["scope"] == "tree_end"
             and frame["first_rolled_back_index"] is None, "curve configuration or tree readback mismatch")
    # A temporary rollback edit reports its tree-end frame before it restores
    # the original rollback boundary and obtains the final document metadata.
    if not rollback:
        _require(frame["update_stamp"] == result["document"]["update_stamp"],
                 "curve frame and document update stamps differ")

    if "expected_locked" in params:
        doc = result["document"]
        _require(doc["active"] and doc["type"] == 1 and doc["modified"]
                 and frame["update_stamp"] > request["expected_update_stamp"], "unverified curve edit")
        equation_curve.observe(frame, params, edited=True)
        return
    features = [feature for feature in frame["features"] if feature["name"] == params["sketch"]]
    _require(len(features) == 1, "curve sketch binding mismatch")
    feature = features[0]
    curves = feature.get("equation_curves", [])
    _require(feature["kind"] == "3DProfileFeature" and not feature["rolled_back"]
             and not feature["suppressed"] and len(curves) == 1, "curve sketch readback incomplete")
    curve = curves[0]
    _require(curve["segment_id"] == params["segment_id"] and curve["xyz"] == params["xyz"]
             and curve["parameter_range"] == params.get("parameter_range", [0, 1])
             and not curve["angle_range"] and curve["locked"] == [False, False]
             and curve["rotation_and_offsets"] == [0, 0, 0] and curve["length_m"] > 0,
             "curve segment, expression or parameter state mismatch")
    if guide_twelfth.matches_plan(params):
        _require(result["document"]["modified"] and frame["update_stamp"] != request["expected_update_stamp"]
                 and "domain_quartiles_m" in curve, "degree-12 edit readback incomplete")
        guide_twelfth.verify_curve(curve, frame["equations"], params["segment_id"], edited=True)


def validate_reply(name, response, request):
    from jsonschema import Draft202012Validator

    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    json.dumps(response, ensure_ascii=False, allow_nan=False).encode("utf-8")
    Draft202012Validator(load_schema("response")).validate(response)
    _require(response["request_id"] == request["request_id"], "response request ID mismatch")
    if "result" not in response:
        return  # Envelope validation requires a daemon error in this case.
    result = response["result"]
    validate_operation_result(name, result)
    _require(result["ok"] is response["success"], "inconsistent response status")
    if not result["ok"]:
        if name == CURVE and "expected_locked" in request["parameters"]:
            doc = result.get("document")
            _require((not doc or doc["document_id"] == request["document_id"])
                     and result.get("session_id", request["session_id"]) == request["session_id"]
                     and (not result["attempted"] or result["may_have_changed"]), "inconsistent curve refusal")
        return  # Preserve the typed refusal, including any partial mutation evidence.

    document = result.get("document")
    _require(document and document["document_id"] == request["document_id"]
             and result.get("session_id") == request["session_id"], "document or session binding mismatch")
    if name == CHAMFER:
        params = request["parameters"]
        _require(result["entity_id"] == params["entity_id"] and result["distance_mm"] == params["distance_mm"],
                 "chamfer edge or distance binding mismatch")
    else:
        _validate_curve(result, request)
