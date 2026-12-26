"""Read-only witness of one reversed concentric solve, never a write ticket."""
import base64

from .assembly_pose_profiles import rigid
from .entity_contracts import _object

CREATE = "assembly.mates.create"
LIST = "assembly.mates.list"
OPERATIONS = (CREATE, LIST)
ROLES = ("feature", "fixed_face", "floating_face")
_TEXT = {"type": "string", "minLength": 1, "pattern": r"\S"}
_POSE = {"type": "array", "items": {"type": "number"}, "minItems": 16, "maxItems": 16}
REFERENCE = _object({
    "assembly_path": _TEXT, "configuration": _TEXT, "source_path": _TEXT,
    "source_configuration": _TEXT, "mate_name": _TEXT,
    "components": {"type": "array", "items": _TEXT, "minItems": 2, "maxItems": 2, "uniqueItems": True},
    "transforms": {"type": "array", "items": _POSE, "minItems": 2, "maxItems": 2},
    "references": _object({key: {"type": "string", "minLength": 4, "maxLength": 87384} for key in ROLES}),
})


def decode(reference):
    """After schema validation, reject non-finite poses or non-canonical bytes."""
    for pose in reference["transforms"]:
        try:
            rigid(pose)
        except OverflowError as exc:
            raise ValueError("invalid concentric reference pose") from exc
    values = []
    for role in ROLES:
        encoded = reference["references"][role]
        raw = base64.b64decode(encoded, validate=True)
        if not 0 < len(raw) <= 65536 or base64.b64encode(raw).decode("ascii") != encoded:
            raise ValueError("invalid concentric reference")
        values.append(raw)
    if len(set(values)) != 3:
        raise ValueError("repeated concentric reference")
    return values


def validate_witness(result, mate):
    frame = result["concentric_reference"]
    decode(frame)
    ends = mate["endpoints"]
    if (mate["kind"] != "concentric" or mate["alignment"] != "anti-aligned"
            or frame["assembly_path"] != result["document"]["path"] or frame["mate_name"] != mate["name"]
            or frame["components"] != [e["component_name"] for e in ends]
            or any(e["surface_kind"] != "cylinder" for e in ends)
            or ends[0]["face_index"] != ends[1]["face_index"]):
        raise ValueError("reversed concentric reference differs from mate")
    if "read_gate" in result:
        source = result["read_gate"]["sources"][0]["document"]
        if (frame["source_path"] != source["path"] or frame["source_configuration"] != source["configuration"]
                or frame["configuration"] != result["configuration"]):
            raise ValueError("reversed concentric reference differs from source")


def validate_reply(name, response, request):
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)
    if response["request_id"] != request["request_id"]:
        raise ValueError("mate request ID mismatch")
    if "result" not in response:
        if response["success"]:
            raise ValueError("missing mate result")
        return
    result = response["result"]
    validate_operation_result(name, result)
    if result["ok"] is not response["success"]:
        raise ValueError("mate result and envelope status differ")
    if not result["ok"]:
        return
    if result["session_id"] != request["session_id"] or result["document"]["document_id"] != request["document_id"]:
        raise ValueError("mate session or document mismatch")
    params = request["parameters"]
    if name == LIST:
        if (result["update_stamp"] != request["expected_update_stamp"]
                or result.get("concentric_reference") != params.get("concentric_reference")):
            raise ValueError("mate list stamp or original references differ")
        return
    mate = result["mate"]
    if (result["update_stamp"] == request["expected_update_stamp"] or mate["kind"] != params["kind"]
            or mate["alignment"] != params.get("alignment", "aligned")
            or [e["face_index"] for e in mate["endpoints"]] != [
                params["fixed_face_index"], params["floating_face_index"]]):
        raise ValueError("mate solve stamp, kind, alignment or endpoints differ")
    if mate["kind"] in ("distance", "angle"):
        from .assembly_mate_contracts import ANGLE_SOLVE_TOLERANCE_DEG, DISTANCE_SOLVE_TOLERANCE_MM

        if mate["kind"] == "angle":
            if mate["direction_reference"]["face_index"] != params["reference_face_index"]:
                raise ValueError("mate direction reference differs from request")
            field, tolerance = "angle_deg", ANGLE_SOLVE_TOLERANCE_DEG
        else:
            field, tolerance = "distance_mm", DISTANCE_SOLVE_TOLERANCE_MM
        # Definition and solved geometry can agree with each other yet miss the requested value.
        if not all(abs(mate[key] - params[field]) <= tolerance for key in (field, "solved_" + field)):
            raise ValueError(f"mate {field} differs from request")
