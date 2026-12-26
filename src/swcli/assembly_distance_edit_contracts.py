"""J23 candidate: one same-source planar distance edit, never a native acceptance claim."""
import math

from . import assembly_mechanism as drive
from .entity_contracts import _object

BEFORE_MM = 7.5
AFTER_MM = 10.0
TOLERANCE_MM = 1e-5
SCOPE = "active-assembly-distance-7.5-to-10-candidate-v1"
DISTANCE = drive.RANGE
PARAMETER_CONDITIONS = [{
    "if": {"required": ["distance_mm"]},
    "then": {"not": {"anyOf": [{"required": [field]} for field in
                                ("fixed_face_index", "floating_face_index")]}},
    "else": {"required": ["fixed_face_index", "floating_face_index"]},
}, {
    "if": {"required": ["expected_distance_mm"]},
    "then": {"required": ["distance_mm"]},
    "else": {"properties": {"distance_mm": {"const": AFTER_MM}}, "not": {"required": ["guide_mate_id"]}},
}]
EVIDENCE = _object({
    "before_signed_gap_mm": {"type": "number"},
    "after_signed_gap_mm": {"type": "number"},
    "native_acceptance_proven": {"const": False},
    "dof_verified": {"const": False},
    "persistence_verified": {"const": False},
})


def validate_parameters(parameters):
    faces = {"fixed_face_index", "floating_face_index"}
    if "expected_distance_mm" in parameters:
        drive.check_values(parameters["expected_distance_mm"], parameters.get("distance_mm"))
        if faces & parameters.keys() or parameters.get("guide_mate_id") == parameters["mate_id"]:
            raise ValueError("distance drive requires distinct mates and no endpoint replacement")
        return
    if "guide_mate_id" in parameters:
        raise ValueError("guide_mate_id requires expected_distance_mm")
    if "distance_mm" in parameters:
        value = parameters["distance_mm"]
        if faces & parameters.keys() or type(value) not in (int, float) or value != AFTER_MM:
            raise ValueError("distance_mm must be 10 and cannot be combined with face indices")
    elif not faces <= parameters.keys():
        raise ValueError("mate edit requires distance_mm or both fixed_face_index and floating_face_index")


def close(value, expected):
    return (type(value) in (int, float) and math.isfinite(value)
            and abs(value - expected) <= TOLERANCE_MM)


def evidence(before, after):
    return dict(before_signed_gap_mm=before, after_signed_gap_mm=after,
                native_acceptance_proven=False, dof_verified=False, persistence_verified=False)


def validate_result(result):
    old, new = result["previous_mate"], result["mate"]
    proof = result.get("distance_edit", {})
    before, after = proof.get("before_signed_gap_mm"), proof.get("after_signed_gap_mm")
    start, end, scope = BEFORE_MM, AFTER_MM, SCOPE
    if "drive" in result:
        drive.validate_drive(result)
        start, end, scope = result["drive"]["expected_distance_mm"], result["drive"]["distance_mm"], drive.SCOPE
    if (result["scope"] != scope or old["kind"] != "distance" or new["kind"] != "distance"
            or old["alignment"] != "aligned" or new["alignment"] != "aligned"
            or any(old[key] != new[key] for key in ("name", "endpoints"))
            or old["mate_id"] == new["mate_id"]
            or len({end["component_name"] for end in old["endpoints"]}) != 2
            or any(end["surface_kind"] != "plane" for end in old["endpoints"])
            or not all(close(old[key], start) and close(new[key], end)
                       for key in ("distance_mm", "solved_distance_mm"))
            or type(before) not in (int, float) or type(after) not in (int, float)
            or not close(abs(before), start) or not close(abs(after), end)
            or before * after <= 0
            or any(proof.get(key) is not False for key in
                   ("native_acceptance_proven", "dof_verified", "persistence_verified"))):
        raise ValueError("distance edit must preserve exact endpoints and side at the requested distances")
