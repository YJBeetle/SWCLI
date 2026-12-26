"""Request-bound, discrete native distance solves with an optional concentric guide."""
import math

from .entity_contracts import _object

OPERATIONS = ("assembly.mates.edit",)
SCOPE = "active-assembly-axial-distance-drive-v1"
RANGE = {"type": "number", "minimum": 0.1, "maximum": 100}
VECTOR = {"type": "array", "minItems": 3, "maxItems": 3, "items": {"type": "number"}}
TOL = 1e-5


def schema(mate):
    fields = _object({
        "snapshot_id": {"type": "string", "pattern": "^mc-[0-9a-f]{64}$", "maxLength": 67},
        "expected_distance_mm": RANGE, "distance_mm": RANGE,
        "root_normal": VECTOR, "translation_mm": VECTOR,
    })
    fields["properties"].update(previous_guide=mate, guide=mate)
    return fields


def check(ok, message):
    if not ok:
        raise ValueError(message)


def check_values(old, new):
    check(all(type(x) in (int, float) and 0.1 <= x <= 100 and math.isfinite(x) for x in (old, new))
          and abs(old-new) > 2*TOL, "distance drive needs distinct values in 0.1–100 mm beyond solve tolerance")


def validate_drive(result):
    proof = result["distance_edit"]
    drive = result["drive"]
    check_values(drive["expected_distance_mm"], drive["distance_mm"])
    normal = drive["root_normal"]
    delta = proof["after_signed_gap_mm"] - proof["before_signed_gap_mm"]
    check(abs(math.hypot(*normal)-1) <= 1e-8 and
          math.dist(drive["translation_mm"], [a*delta for a in normal]) <= 1e-6,
          "drive translation differs from signed displacement")
    if "previous_guide" in drive or "guide" in drive:
        previous, current = drive["previous_guide"], drive["guide"]
        check(len({m["mate_id"] for m in (previous, current, result["mate"], result["previous_mate"])}) == 4
              and previous["kind"] == current["kind"] == "concentric"
              and all(previous[k] == current[k] for k in ("name", "alignment", "endpoints"))
              and all(c["surface_kind"] == "cylinder" and c["component_name"] == e["component_name"]
                      and c["face_index"] != e["face_index"]
                      for c, e in zip(current["endpoints"], result["mate"]["endpoints"])),
              "guide identity or endpoints changed")


def validate_reply(name, response, request):
    from jsonschema import Draft202012Validator
    from .protocol import load_schema
    from .result_schemas import validate_operation_result

    Draft202012Validator(load_schema("response")).validate(response)

    check(response["request_id"] == request["request_id"], "mate edit request mismatch")
    if "result" not in response:
        check(response["success"] is False, "missing mate edit result")
        return
    result = response["result"]
    validate_operation_result(name, result)
    check(response["success"] is result["ok"], "mate edit status mismatch")
    if not result["ok"]:
        return
    params = request["parameters"]
    check(result["session_id"] == request["session_id"]
          and result["document"]["document_id"] == request["document_id"]
          and result["update_stamp"] != request["expected_update_stamp"]
          and result["previous_mate"]["mate_id"] == params["mate_id"], "mate edit context mismatch")
    check(("drive" in result) == ("expected_distance_mm" in params)
          and ("distance_edit" in result) == ("distance_mm" in params), "mate edit mode mismatch")
    if "drive" in result:
        drive = result["drive"]
        check(all(drive[k] == params[k] for k in ("snapshot_id", "expected_distance_mm", "distance_mm"))
              and drive.get("previous_guide", {}).get("mate_id") == params.get("guide_mate_id"),
              "drive request mismatch")
    elif "distance_mm" not in params:
        check([end["face_index"] for end in result["mate"]["endpoints"]] ==
              [params["fixed_face_index"], params["floating_face_index"]], "replacement endpoints differ")
