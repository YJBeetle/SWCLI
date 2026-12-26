"""D9 model-edge dimension candidate: observable preflight, restricted horizontal creation.

Creation checks live documents and identities. Preflight is NOT an association proof or a write ticket.
"""
from math import isfinite
from typing import Any, Dict
from re import fullmatch

PREFLIGHT = "drawing.dimension.preflight"
CREATE = "drawing.dimension.create"
OPERATIONS = (PREFLIGHT, CREATE)
SCOPE = "front-horizontal-model-edge-candidate-v1"
BLOCKERS = (
    "native-selection-and-attachment-calibration",
    "dimension-type-value-and-text-override-calibration",
    "model-to-sheet-and-text-origin-calibration",
    "view-move-source-change-and-distractor-propagation",
    "independent-readonly-reopen-lineage",
)
GATE_ERROR = "DrawingDimensionCalibrationRequired"
GATE_MESSAGE = "D9 creation requires a dedicated hidden worker"


def _object(fields):
    return dict(type="object", additionalProperties=False, properties=fields, required=list(fields))


def _vector(n):
    return dict(type="array", items={"type": "number"}, minItems=n, maxItems=n)


def parameters():
    label = dict(type="string", minLength=1, maxLength=256)
    return dict(source_document_id=dict(type="string", pattern="^d-[a-z0-9]{6}$", maxLength=8),
                source_update_stamp=dict(type="integer", minimum=0),
                entity_id=dict(type="string", pattern="^e-[a-z0-9]{6}$", maxLength=8),
                configuration=label, sheet=label, view=label,
                x_mm=dict(type="number", exclusiveMinimum=0, maximum=297),
                y_mm=dict(type="number", exclusiveMinimum=0, maximum=210))


def validate_request(p, document_id):
    if p["source_document_id"] == document_id:
        raise ValueError("drawing and source must be different documents")
    for field, prefix in (("source_document_id", "d"), ("entity_id", "e")):
        if type(p[field]) is not str or fullmatch(prefix + r"-[a-z0-9]{6}", p[field]) is None:
            raise ValueError("D9 requires exact document-local identifiers")
    if type(p["source_update_stamp"]) is not int or p["source_update_stamp"] < 0:
        raise ValueError("source_update_stamp must be a nonnegative integer")
    for field in ("sheet", "view", "configuration"):
        if type(p[field]) is not str or not p[field].strip() or "\0" in p[field] or len(p[field]) > 256:
            raise ValueError("invalid D9 " + field)
    for field, maximum in (("x_mm", 297), ("y_mm", 210)):
        value = p[field]
        if type(value) not in (int, float) or not isfinite(value) or not 0 < value < maximum:
            raise ValueError("D9 text insertion point must be finite and strictly inside A4")


def result_fields():
    common = dict(scope={"const": SCOPE}, ready={"const": False}, native_verified={"const": False},
                  association_verified={"const": False},
                  blockers=dict(type="array", items={"type": "string"}, minItems=len(BLOCKERS), maxItems=len(BLOCKERS)),
                  mutation=_object({key: {"const": False} for key in
                                    ("attempted", "may_have_changed", "native_succeeded")}),
                  cleanup_errors=dict(type="array", maxItems=0, items={"type": "string"}))
    observation = _object(dict(
        source_document_id=parameters()["source_document_id"],
        source_update_stamp=parameters()["source_update_stamp"], entity_id=parameters()["entity_id"],
        configuration=parameters()["configuration"], sheet=parameters()["sheet"], view=parameters()["view"],
        update_stamp=dict(type="integer", minimum=0),
        drawing_read_only={"type": "boolean"}, source_read_only={"const": True},
        source_sha256=dict(type="string", pattern="^[0-9a-f]{64}$"),
        drawing_sha256=dict(type="string", pattern="^[0-9a-f]{64}$"),
        insertion_point_sheet_m=_vector(3), view_position_m=_vector(2), view_scale_ratio=_vector(2),
        sheet_scale_ratio=_vector(2), raw_model_to_view_transform=_vector(16),
        transform_interpretation={"const": "uninterpreted-native-array"},
        target_parameter_points_m=dict(type="array", items=_vector(3), minItems=2, maxItems=2),
        target_coordinate_system={"const": "part-model"},
        target_view_points_m=dict(type="array", items=_vector(3), minItems=2, maxItems=2),
        dimension_input_prompt_enabled={"type": "boolean"},
        visibility_verified={"const": True}, state_unchanged={"const": True},
    ))
    write = dict(common, observation=observation, value_m={"type": "number", "exclusiveMinimum": 0},
                 annotation_origin_m=_vector(3), attached={"const": True},
                 override={"const": False}, dimension_input_prompt_after={"type": "boolean"}, prompt_restored={"const": True},
                 mutation=_object({key: {"type": "boolean"} for key in common["mutation"]["properties"]}),
                 cleanup_errors=dict(type="array", items={"type": "string"}))
    return {PREFLIGHT: (dict(common, observation=observation), ("document", "session_id", "observation", *common)),
            CREATE: (write, ("document", "session_id", *write))}


def base_result(operation):
    return dict(ok=False, action=operation, scope=SCOPE, ready=False, native_verified=False,
                association_verified=False, blockers=list(BLOCKERS), cleanup_errors=[],
                mutation=dict(attempted=False, may_have_changed=False, native_succeeded=False))


def validate_result(operation, result):
    if result["blockers"] != list(BLOCKERS):
        raise ValueError("D9 calibration blockers differ")
    if operation == CREATE:
        mutation = result["mutation"]
        if (mutation["native_succeeded"] and not mutation["attempted"]
                or mutation["attempted"] and not mutation["may_have_changed"]):
            raise ValueError("inconsistent dimension mutation")
        if result["ok"]:
            if not all(mutation.values()) or result["cleanup_errors"]:
                raise ValueError("unverified dimension write")
            expected = validate_placement(result["observation"])
            if (type(result["value_m"]) not in (float, int) or not isfinite(result["value_m"])
                    or abs(result["value_m"] - expected) >= 1e-9):
                raise ValueError("dimension differs from the model edge")
            if result["dimension_input_prompt_after"] is not result["observation"]["dimension_input_prompt_enabled"]:
                raise ValueError("input prompt differs after write")
            origin = result["annotation_origin_m"]
            if not all(isfinite(x) for x in origin) or not on_sheet(origin):
                raise ValueError("invalid native annotation origin")
        elif any(k in result for k in ("value_m", "annotation_origin_m", "dimension_input_prompt_after",
                                       "attached", "override", "prompt_restored")):
            raise ValueError("failed write cannot assert a verified dimension")
        elif result["error"]["type"] == GATE_ERROR and any(mutation.values()):
            raise ValueError("isolation refusal cannot write")
    if not result["ok"]:
        if "observation" in result or "document" in result or "session_id" in result:
            raise ValueError("failed D9 operation published a completed observation")
        return
    obs, doc = result["observation"], result["document"]
    if (doc["type"] != 3 or doc.get("active") is not True or doc["modified"] is not (operation == CREATE)
            or not doc.get("path") or not doc.get("document_id")
            or doc["document_id"] == obs["source_document_id"]
            or type(obs["update_stamp"]) is not int or (operation == PREFLIGHT and doc["update_stamp"] != obs["update_stamp"])):
        raise ValueError("D9 observation/document mismatch")
    validate_request(dict(source_document_id=obs["source_document_id"], source_update_stamp=obs["source_update_stamp"],
                          entity_id=obs["entity_id"], configuration=obs["configuration"], sheet=obs["sheet"],
                          view=obs["view"], x_mm=obs["insertion_point_sheet_m"][0]*1000,
                          y_mm=obs["insertion_point_sheet_m"][1]*1000), doc["document_id"])
    if obs["insertion_point_sheet_m"][2] != 0 or any(x <= 0 for x in obs["view_scale_ratio"] + obs["sheet_scale_ratio"]):
        raise ValueError("invalid D9 sheet position/scale")
    u, v = obs["target_view_points_m"]
    if (not all(type(x) in (int, float) and isfinite(x) for x in u + v)
            or abs(v[0]-u[0]) <= 1e-8 or abs(v[1]-u[1]) > 1e-8):
        raise ValueError("D9 target must project to a nonzero horizontal line")
    a, b = obs["target_parameter_points_m"]
    if abs(b[0]-a[0]) <= 1e-8 or any(abs(a[i]-b[i]) > 1e-8 for i in (1, 2)):
        raise ValueError("D9 requires a nonzero model-X line")


def validate_reply(operation: str, response: Dict[str, Any], request: Dict[str, Any]) -> None:
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    if response["request_id"] != request["request_id"]:
        raise ValueError("D9 request ID mismatch")
    if "result" not in response:
        if response["success"]:
            raise ValueError("missing D9 result")
        return
    result = response["result"]
    validate_operation_result(operation, result)
    if result["ok"] is not response["success"]:
        raise ValueError("D9 response status mismatch")
    if not result["ok"]:
        error = result["error"].get("worker_error", result["error"])
        if (error["type"], error["message"]) != (response["error"]["code"], response["error"]["message"]):
            raise ValueError("D9 first error differs from response error")
        return
    obs, p = result["observation"], request["parameters"]
    if (result["session_id"] != request["session_id"] or result["document"]["document_id"] != request["document_id"]
            or obs["update_stamp"] != request["expected_update_stamp"]
            or any(obs[k] != p[k] for k in ("source_document_id", "source_update_stamp", "entity_id", "configuration", "sheet", "view"))
            or obs["insertion_point_sheet_m"] != [p["x_mm"]/1000, p["y_mm"]/1000, 0.]):
        raise ValueError("D9 observation is not bound to request")


def on_sheet(point):
    return 0 < point[0] < .297 and 0 < point[1] < .210


def validate_placement(obs):
    """Validate model length against native projected span, never infer a translation."""
    if obs["drawing_read_only"] is not False:
        raise ValueError("writable drawing required")
    a, b = obs["target_parameter_points_m"]
    u, v = obs["target_view_points_m"]
    at = obs["insertion_point_sheet_m"]
    numerator, denominator = obs["view_scale_ratio"]
    if not all(type(x) in (int, float) and isfinite(x) for x in
               a+b+u+v+at+obs["view_position_m"]+obs["view_scale_ratio"]+obs["sheet_scale_ratio"]):
        raise ValueError("nonfinite drawing placement")
    if (not all(on_sheet(p) for p in (u, v, at, obs["view_position_m"]))
            or abs(at[1]-u[1]) <= 1e-8 or at[2] != 0):
        raise ValueError("edge, view and insertion must lie on A4 with a distinct dimension line")
    if min(numerator, denominator) <= 0:
        raise ValueError("invalid view scale")
    span = b[0]-a[0]
    expected = span * (numerator/denominator)
    if (not isfinite(expected) or abs(span) <= 1e-8 or abs(v[0]-u[0]-expected) > 1e-8
            or abs(u[2]-v[2]) > 1e-8):
        raise ValueError("horizontal projection differs from model length and view scale")
    return abs(span)
