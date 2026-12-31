"""One planar Move Face, a current target and explicit direction authority."""
import base64
import math
import re

CREATE = "feature.move-face"
EDIT = "feature.set-move-face"
VERIFY = "feature.verify-move-face"
OPERATIONS = (CREATE, EDIT, VERIFY)
MODES = ("offset", "translate", "rotate")
MUTATION = ("selection_attempted", "creation_attempted", "creation_returned",
            "access_attempted", "setter_attempted", "commit_attempted", "committed", "may_have_changed")
ENTITY = dict(type="string", pattern="^e-[a-z0-9]{6}$", maxLength=8)
TOKEN = dict(type="string", minLength=4, maxLength=87384)
REFS = dict(type="object", properties=dict(feature=TOKEN, face=TOKEN, direction=TOKEN),
            required=["feature", "face"], additionalProperties=False)
AMOUNT = dict(type="number", exclusiveMinimum=0.0001)
COMMON = dict(move_type=dict(type="string", enum=list(MODES)), amount=AMOUNT, reverse=dict(type="boolean"))
DESCRIPTIONS = {
    CREATE: "Move one planar face. Offset along its normal, translate along a perpendicular straight edge "
            "or rotate around an in-plane straight edge. Use mm or degrees (rotation <90). No save.",
    EDIT: "Change a Move Face amount in place with original references, unchanged mode and reversal. "
          "Terminal only except for a +Z box offset followed by one independent Front center rectangle. "
          "Amounts in mm or rotation degrees. No save.",
    VERIFY: "Verify Move Face by original references, mode, reversal and amount (mm or rotation degrees). "
            "Terminal only except for a +Z box offset followed by one independent Front center rectangle. "
            "Temporary selection access advances the stamp. Requires a lease.",
}


def spec(name):
    fields = dict(COMMON)
    required = list(fields)
    conditions = []
    if name == CREATE:
        fields.update(face_id=ENTITY, direction_id=ENTITY)
        required.append("face_id")
        direction = {"required": ["direction_id"]}
    else:
        fields.update(references=REFS)
        required.append("references")
        direction = {"properties": {"references": {"required": ["direction"]}}}
    if name == EDIT:
        fields.update(expected_amount=AMOUNT)
        required.append("expected_amount")
    conditions.append({"if": {"properties": {"move_type": {"const": "offset"}}},
                       "then": {"not": direction}, "else": direction})
    conditions.append({"if": {"properties": {"move_type": {"const": "rotate"}}},
                       "then": {"properties": {k: {"exclusiveMaximum": 90}
                                               for k in fields if k.endswith("amount")}}})
    return dict(properties=fields, required=tuple(required), document_id="required",
                expected_update_stamp="required", lease_id="required", description=DESCRIPTIONS[name],
                parameter_conditions=conditions)


def decode(refs, mode):
    roles = {"feature", "face"} if mode == "offset" else {"feature", "face", "direction"}
    if type(refs) is not dict or set(refs) != roles:
        raise ValueError("expected original Move Face references for this mode")
    result = {}
    for role, text in refs.items():
        if type(text) is not str or not 4 <= len(text) <= 87384:
            raise ValueError("invalid move reference")
        data = base64.b64decode(text, validate=True)
        if not 0 < len(data) <= 65536 or base64.b64encode(data).decode("ascii") != text or data in result.values():
            raise ValueError("ambiguous move reference")
        result[role] = data
    return result


def validate_parameters(name, params):
    mode = params["move_type"]
    if mode not in MODES or type(params["reverse"]) is not bool:
        raise ValueError("invalid move type or reversal")
    for key in ("amount", "expected_amount") if name == EDIT else ("amount",):
        x = params[key]
        if (type(x) not in (float, int) or not 0.0001 < x < math.inf or
                (mode == "rotate" and x >= 90)):
            raise ValueError("positive move over 0.0001 mm or degrees and rotation below 90 degrees required")
    if name == EDIT and abs(params["amount"] - params["expected_amount"]) <= 0.00002:
        raise ValueError("move must change by more than 0.00002")
    if name != CREATE:
        decode(params["references"], mode)
        return
    if ("direction_id" in params) != (mode != "offset") or params.get("direction_id") == params["face_id"]:
        raise ValueError("translate and rotate require a separate direction edge, offset takes none")
    for key in ("face_id", "direction_id"):
        if key in params and (type(params[key]) is not str or not re.fullmatch(ENTITY["pattern"], params[key])):
            raise ValueError("invalid move entity ID")


def _object(**fields):
    return dict(type="object", properties=fields, required=list(fields), additionalProperties=False)


def result_fields(name):
    fields = dict(
        inputs=_object(**{k: v for k, v in spec(name)["properties"].items() if k != "direction_id"}),
        references=REFS, feature_name=dict(type="string", minLength=1),
        initial_update_stamp=dict(type="integer", minimum=0),
        final_update_stamp=dict(type="integer", minimum=0),
        measured_amount=AMOUNT, unit=dict(type="string", enum=["mm", "deg"]),
        volume_mm3=dict(type="number", exclusiveMinimum=0), face_count=dict(type="integer", minimum=4, maximum=64),
        identity_verified=dict(type="boolean"), selection_released=dict(type="boolean"),
        mutation=_object(**{k: dict(type="boolean") for k in MUTATION}),
        cleanup_errors=dict(type="array", items=_object(stage=dict(type="string"), error=dict(type="string"))))
    if name == CREATE:
        fields["inputs"]["properties"]["direction_id"] = ENTITY
    if name != VERIFY:
        fields["rebuilt"] = dict(type="boolean")
    return fields, (*fields, "document", "session_id")


def validate_result(name, result):
    p, m = result["inputs"], result["mutation"]
    validate_parameters(name, p)
    if ((m["creation_returned"] and not m["creation_attempted"])
            or (m["creation_attempted"] and not m["selection_attempted"])
            or (name != CREATE and (m["selection_attempted"] or m["creation_attempted"]))
            or (name != EDIT and m["setter_attempted"])
            or (m["commit_attempted"] and not m["setter_attempted"])
            or (m["committed"] and not m["commit_attempted"])
            or (m["setter_attempted"] and not m["access_attempted"])
            or (any(m.values()) and not m["may_have_changed"])):
        raise ValueError("inconsistent move mutation evidence")
    if not result["ok"]:
        if "references" in result:
            raise ValueError("failed move cannot issue references")
        return
    doc, mode = result["document"], p["move_type"]
    decode(result["references"], mode)
    if (not result["identity_verified"] or not result["selection_released"] or result["cleanup_errors"]
            or result.get("warnings") or not m["access_attempted"] or not result["session_id"]
            or doc["type"] != 1 or not doc["active"] or not doc.get("document_id")
            or doc["update_stamp"] != result["final_update_stamp"]
            or doc["update_stamp"] <= result["initial_update_stamp"]
            or (name == VERIFY and doc["update_stamp"] != result["initial_update_stamp"] + 2)
            or (name != VERIFY and doc["update_stamp"] < result["initial_update_stamp"] + 3)
            or (name != VERIFY and (not result["rebuilt"] or not doc["modified"]))
            or (name == EDIT and not m["committed"]) or (name == CREATE and not m["creation_returned"])
            or (name != CREATE and p["references"] != result["references"])
            or result["unit"] != ("deg" if mode == "rotate" else "mm")
            or not math.isfinite(result["volume_mm3"])
            or not abs(result["measured_amount"] - p["amount"]) <= 1e-5):
        raise ValueError("incomplete move verification")


def validate_reply(name, response, request):
    from jsonschema import Draft202012Validator, ValidationError
    from .protocol import load_schema
    from .result_schemas import OperationResultInvalid, validate_operation_result
    try:
        Draft202012Validator(load_schema("response")).validate(response)
        if "result" in response:
            validate_operation_result(name, response["result"])
    except (ValidationError, OperationResultInvalid):
        raise ValueError("invalid Move Face reply") from None
    if response["request_id"] != request["request_id"]:
        raise ValueError("Move Face request mismatch")
    if "result" not in response:
        if response["success"]:
            raise ValueError("missing Move Face result")
        return
    r = response["result"]
    if (r["ok"] is not response["success"] or r["inputs"] != request["parameters"]
            or r["initial_update_stamp"] != request["expected_update_stamp"]
            or r["session_id"] != request["session_id"]
            or ("document" in r and r["document"].get("document_id") != request["document_id"])):
        raise ValueError("Move Face inputs, session or document mismatch")
