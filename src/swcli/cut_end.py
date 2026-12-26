"""Public contract for changing circular cuts to a native face or face offset."""
import base64
import math
import re

EDIT = "feature.set-cut-end"
VERIFY = "feature.verify-cut-end"
OPERATIONS = (EDIT, VERIFY)
THROUGH_ALL = 1
UP_TO_SURFACE = 4
OFFSET_FROM_SURFACE = 5
DEFAULT_END = "offset-from-face"
ENDS = {DEFAULT_END: OFFSET_FROM_SURFACE, "up-to-face": UP_TO_SURFACE}
END_SCHEMA = dict(type="string", enum=list(ENDS))
FACE_REFERENCE = 3
LENGTH_EPS_MM = 1e-5
MUTATION_KEYS = ("selection_access_attempted", "setter_attempted", "commit_attempted",
                 "committed", "may_have_changed")


def _object(fields):
    return dict(type="object", properties=fields, additionalProperties=False, required=list(fields))


REFERENCES = _object({k: dict(type="string", minLength=4, maxLength=87384) for k in ("cut", "face")})
FEATURE = dict(type="string", pattern="^f-[a-z0-9]{6}$", maxLength=8)
FACE = dict(type="string", pattern="^e-[a-z0-9]{6}$", maxLength=8)
OFFSET = dict(type="number", minimum=0)
GEOMETRY = _object({
    **{k: dict(type="number", exclusiveMinimum=0) for k in
       ("width_mm", "height_mm", "thickness_mm", "radius_mm", "depth_mm", "volume_mm3", "surface_area_mm2")},
    "center_mm": dict(type="array", items=dict(type="number"), minItems=2, maxItems=2),
    "face_count": dict(type="integer", enum=[7, 8]),
})


def decode_references(refs):
    if type(refs) is not dict or set(refs) != {"cut", "face"}:
        raise ValueError("expected the original cut and back face references")
    decoded = {}
    for key, text in refs.items():
        if type(text) is not str or not 4 <= len(text) <= 87384:
            raise ValueError("invalid reference length")
        data = base64.b64decode(text, validate=True)
        if not 0 < len(data) <= 65536 or base64.b64encode(data).decode("ascii") != text:
            raise ValueError("invalid native reference encoding")
        decoded[key] = data
    if decoded["cut"] == decoded["face"]:
        raise ValueError("cut and face require distinct native references")
    return decoded


def check_offset(value):
    try:
        if type(value) in (float, int) and math.isfinite(value) and (value == 0 or value > LENGTH_EPS_MM):
            return float(value)
    except OverflowError:
        pass
    raise ValueError("offset must be zero or greater than 0.00001 mm")


def validate_parameters(name, params):
    if (not re.fullmatch("f-[a-z0-9]{6}", params["feature_id"])
            or not re.fullmatch("e-[a-z0-9]{6}", params["face_id"])):
        raise ValueError("current cut feature and face IDs required")
    mode = params.get("end_condition", DEFAULT_END)
    offset = check_offset(params["expected_offset_mm" if name == VERIFY else "offset_mm"])
    if mode not in ENDS or (mode == "up-to-face" and offset):
        raise ValueError("up-to-face requires zero offset")
    if name == VERIFY:
        decode_references(params["references"])
    elif "references" in params or "expected_offset_mm" in params:
        if not {"references", "expected_offset_mm"} <= params.keys():
            raise ValueError("editing a saved offset requires original references and expected offset")
        decode_references(params["references"])
        old = check_offset(params["expected_offset_mm"])
        if mode != DEFAULT_END or abs(old - offset) <= LENGTH_EPS_MM:
            raise ValueError("re-edit requires a different offset-from-face distance")
    return offset


def conditions(name):
    key = "expected_offset_mm" if name == VERIFY else "offset_mm"
    checks = [{"if": {"required": ["end_condition"], "properties": {"end_condition": {"const": "up-to-face"}}},
               "then": {"properties": {key: {"const": 0}}}}]
    if name == EDIT:
        checks.append({"dependentRequired": {"references": ["expected_offset_mm"], "expected_offset_mm": ["references"]},
                       "if": {"required": ["references"]},
                       "then": {"properties": {"end_condition": {"const": DEFAULT_END}}}})
    return checks


def result_fields(name):
    fields = dict(
        feature_id=FEATURE, face_id=FACE, offset_mm=OFFSET, references=REFERENCES,
        end_condition=END_SCHEMA, native_end_condition=dict(type="integer", enum=list(ENDS.values())),
        reference_type=dict(const=FACE_REFERENCE), geometry=GEOMETRY,
        initial_update_stamp=dict(type="integer", minimum=0), final_update_stamp=dict(type="integer", minimum=0),
        identity_verified=dict(type="boolean"), selection_released=dict(type="boolean"),
        mutation=_object({k: dict(type="boolean") for k in MUTATION_KEYS}),
        cleanup_errors=dict(type="array", items=_object(dict(stage=dict(type="string"), error=dict(type="string")))),
    )
    if name == EDIT:
        fields.update(before_geometry=GEOMETRY, rebuilt=dict(type="boolean"),
                      previous_end_condition=dict(type="string", enum=["through-all", DEFAULT_END]))
    required = (*fields, "document", "session_id")
    if name == EDIT:
        fields["previous_offset_mm"] = OFFSET
    return fields, required


def _check_geometry(geometry, offset):
    width, height, thickness, radius, depth = (geometry[k] for k in
        ("width_mm", "height_mm", "thickness_mm", "radius_mm", "depth_mm"))
    x, y = geometry["center_mm"]
    disk = math.pi * radius**2
    volume = width * height * thickness - disk * depth
    area = 2 * (width * height + thickness * (width + height)) + math.tau * radius * depth
    if not offset:
        area -= 2 * disk
    if (thickness - offset <= LENGTH_EPS_MM or abs(depth - (thickness - offset)) > LENGTH_EPS_MM
            or abs(x) + radius >= width / 2 - LENGTH_EPS_MM or abs(y) + radius >= height / 2 - LENGTH_EPS_MM
            or geometry["face_count"] != (8 if offset else 7)
            or not math.isclose(geometry["volume_mm3"], volume, abs_tol=1e-5, rel_tol=1e-8)
            or not math.isclose(geometry["surface_area_mm2"], area, abs_tol=1e-5, rel_tol=1e-8)):
        raise ValueError("cut geometry contradicts the offset")


def validate_result(name, result):
    writing = name == EDIT
    mutation = result["mutation"]
    progression = [mutation[k] for k in MUTATION_KEYS[:-1]]
    if (any(b and not a for a, b in zip(progression, progression[1:]))
            or (not writing and any(progression[1:]))
            or ((progression[0] or result["cleanup_errors"]) and not mutation["may_have_changed"])):
        raise ValueError("inconsistent cut mutation state")
    if not result["ok"]:
        if "references" in result:
            raise ValueError("failed operation returned unverified references")
        return
    doc = result["document"]
    initial, final = result["initial_update_stamp"], result["final_update_stamp"]
    if (any(type(stamp) is not int for stamp in (initial, final, doc["update_stamp"]))
            or (final - initial < 4 if writing else final - initial != 2)):
        raise ValueError("unexpected cut end update stamps")
    if (doc["type"] != 1 or doc.get("active") is not True or not doc["path"] or not doc.get("document_id")
            or doc["modified"] is not writing or doc["update_stamp"] != result["final_update_stamp"]
            or not result["session_id"] or not result["identity_verified"] or not result["selection_released"]
            or not progression[0] or result["cleanup_errors"] or result.get("warnings")
            or (writing and (not all(progression) or not result["rebuilt"]))):
        raise ValueError("incomplete cut end verification")
    decode_references(result["references"])
    offset = check_offset(result["offset_mm"])
    if (type(result["native_end_condition"]) is not int
            or result["native_end_condition"] != ENDS[result["end_condition"]]
            or (result["end_condition"] == "up-to-face" and offset)):
        raise ValueError("inconsistent native cut end condition")
    _check_geometry(result["geometry"], offset)
    if writing:
        before, after = result["before_geometry"], result["geometry"]
        old = check_offset(result.get("previous_offset_mm", 0))
        if ((result["previous_end_condition"] == DEFAULT_END) != ("previous_offset_mm" in result)
                or ("previous_offset_mm" in result and
                    (result["end_condition"] != DEFAULT_END or abs(old - offset) <= LENGTH_EPS_MM))):
            raise ValueError("inconsistent previous cut end")
        _check_geometry(before, old)
        if (math.dist(before["center_mm"], after["center_mm"]) > LENGTH_EPS_MM
                or any(abs(before[k] - after[k]) > LENGTH_EPS_MM
                       for k in ("width_mm", "height_mm", "thickness_mm", "radius_mm"))):
            raise ValueError("cut changed the stock or the hole profile")


def validate_reply(name, response, request):
    """Reject replies for another document, another cut or a different offset."""
    from jsonschema import Draft202012Validator, ValidationError
    from .protocol import load_schema
    from .result_schemas import OperationResultInvalid, validate_operation_result

    try:
        Draft202012Validator(load_schema("response")).validate(response)
    except ValidationError:
        raise ValueError("malformed cut end response envelope") from None
    if response["request_id"] != request["request_id"]:
        raise ValueError("cut end request ID mismatch")
    if "result" not in response:
        if response["success"]:
            raise ValueError("missing cut end result")
        return
    result, params = response["result"], request["parameters"]
    try:
        validate_operation_result(name, result)
    except OperationResultInvalid:
        # Schema diagnostics can otherwise render the entire untrusted receipt.
        raise ValueError("invalid cut end result") from None
    if result["ok"] is not response["success"]:
        raise ValueError("cut end status mismatch")
    expected = dict(feature_id=params["feature_id"], face_id=params["face_id"],
                    initial_update_stamp=request["expected_update_stamp"], session_id=request["session_id"],
                    offset_mm=params["offset_mm" if name == EDIT else "expected_offset_mm"])
    expected["end_condition"] = params.get("end_condition", DEFAULT_END)
    if name == EDIT and result["ok"]:
        if result.get("previous_offset_mm") != params.get("expected_offset_mm"):
            raise ValueError("previous cut offset mismatch")
    if any(result.get(k, v) != v for k, v in expected.items()):
        raise ValueError("cut end operation arguments or session mismatch")
    if "document" in result and result["document"].get("document_id") != request["document_id"]:
        raise ValueError("cut end document mismatch")
    if result["ok"] and "references" in params and result["references"] != params["references"]:
        raise ValueError("cut or face reference mismatch")
