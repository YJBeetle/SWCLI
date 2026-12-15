"""Bounded single-cylinder RevCut. Per-operation evidence is not full qualification."""

import math

OPERATION = "feature.revolve-cut"
BOUNDS = (2, -5, 12, 15)
AXIS = (0, -5, 0, 15)
ANGLE = 90
DESCRIPTION = (
    "R13 candidate: standard Front offset rectangle [2,-5,12,15] mm, ordered +Y "
    "construction axis [0,-5,0,15], 90 degrees from +X toward -Z. "
    "Requires a clean saved single-cylinder part, radius 15 mm along Y from -10 to 20 mm, "
    "native x64 Windows SOLIDWORKS 2025 SP5, active document, stamp and lease. Does not save."
)
MISSING_EVIDENCE = (
    "cut-specific-native-calibration",
    "global-added-and-removal-symmetric-difference",
    "body-fault-classification",
    "axial-sections-and-point-classification",
    "saved-independent-process-readonly-reopen",
    "public-cli-sdk-mcp-native-acceptance",
)


def _finite(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def validate_intent(bounds, axis, angle):
    for name, actual, expected in (("expected_profile_mm", bounds, BOUNDS), ("axis_mm", axis, AXIS)):
        if not isinstance(actual, (list, tuple)) or len(actual) != 4 or any(
                not _finite(a) or a != b for a, b in zip(actual, expected)):
            raise ValueError(f"{name} must exactly match the fixed R13 candidate {expected}")
    if not _finite(angle) or angle != ANGLE:
        raise ValueError("R13 requires exactly 90 degrees, not radians or another direction")


def parameters():
    # Fixed array values are enforced by the catalog's allOf and validate_intent.
    return {
        "sketch_id": {"type": "string", "pattern": "^s-[a-z0-9]{6}$"},
        "expected_profile_mm": {"type": "array", "minItems": 4, "maxItems": 4,
                                "items": {"type": "number"}},
        "axis_mm": {"type": "array", "minItems": 4, "maxItems": 4,
                    "items": {"type": "number"}},
        "angle_deg": {"type": "number", "enum": [ANGLE]},
    }


def refusal(bounds, axis, angle):
    validate_intent(bounds, axis, angle)
    return dict(ok=False, action=OPERATION,
                expected_profile_mm=list(bounds), axis_mm=list(axis), angle_deg=angle,
                mutation=dict(attempted=False, creation_returned=False, may_have_changed=False),
                cleanup_errors=[], native_execution_verified=False, full_acceptance_eligible=False,
                error=dict(type="RevCutNotCalibrated", message="unsupported RevCut host or missing live binding"))


def result_schema(document_schema, error_schema):
    def shape(**properties):
        return dict(type="object", additionalProperties=False, properties=properties, required=list(properties))

    def array(values):
        return dict(type="array", items=dict(type="integer"), const=values)

    number = dict(type="number")
    metrics = shape(solid_body_count=dict(type="integer", const=1),
                    volume_mm3=number, surface_area_mm2=number,
                    centroid_mm=shape(x=number, y=number, z=number))
    evidence = shape(axis_matches=dict(type="boolean", const=True),
                     scope_same=array([1, 1]), scope_count=dict(type="integer", const=1),
                     angle_rad=dict(type="number", const=math.pi/2), rebuilt=dict(type="boolean", const=True),
                     stock=shape(hits=dict(type="integer", const=60), inside=array([30]*5)),
                     cut=shape(hits=dict(type="integer", const=66), inside=array([30, 27, 27, 27, 30])),
                     before=metrics, after=metrics)
    mutation_keys = ("attempted", "creation_returned", "may_have_changed")
    required = ["ok", "action", *parameters(), "mutation", "cleanup_errors",
                "native_execution_verified", "full_acceptance_eligible"]
    success = dict(required=["feature", "document", "session_id", "removed_mm3", "update_stamp", "evidence"],
                   properties=dict(native_execution_verified=dict(const=True),
                                   mutation=dict(const=dict.fromkeys(mutation_keys, True)),
                                   feature=dict(required=["feature_id"]),
                                   cleanup_errors=dict(maxItems=0)), **{"not": {"required": ["error"]}})
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://swcli.dev/schema/v1/results/feature.revolve-cut.schema.json",
        "title": "SWCLI bounded single-solid RevCut result",
        "type": "object", "additionalProperties": False, "required": required,
        "properties": {
            "ok": {"type": "boolean"}, "action": {"type": "string", "const": OPERATION},
            "document": document_schema, "session_id": {"type": "string"}, **parameters(),
            "mutation": shape(**{k: dict(type="boolean") for k in mutation_keys}),
            "cleanup_errors": dict(type="array", items=shape(stage=dict(type="string"), error=dict(type="string"))),
            "native_execution_verified": {"type": "boolean"},
            "full_acceptance_eligible": {"type": "boolean", "const": False},
            "feature": dict(type="object", additionalProperties=False, required=["name", "type"],
                            properties=dict(name=dict(type="string", minLength=1), type=dict(type="string", const="RevCut"),
                                            feature_id=dict(type="string", pattern="^f-[a-z0-9]{6}$"))),
            "removed_mm3": dict(type="number", exclusiveMinimum=0), "evidence": evidence,
            "update_stamp": dict(type="integer", minimum=0), "error": error_schema,
        },
        "allOf": [{"properties": {"expected_profile_mm": {"const": list(BOUNDS)}, "axis_mm": {"const": list(AXIS)}}},
                  {"if": {"properties": {"ok": {"const": True}}}, "then": success,
                   "else": {"required": ["error"], "properties": {"native_execution_verified": {"const": False}}}}],
    }


def validate_result(result):
    validate_intent(result["expected_profile_mm"], result["axis_mm"], result["angle_deg"])
    flags = result["mutation"]
    if ((flags["creation_returned"] and not flags["attempted"])
            or (flags["attempted"] and not flags["may_have_changed"])
            or (result.get("error", {}).get("type") == "RevCutNotCalibrated" and any(flags.values()))):
        raise ValueError("inconsistent RevCut mutation evidence")
    if result["ok"]:
        document, evidence = result["document"], result["evidence"]
        removed = verify_removal(evidence["before"], evidence["after"])
        if (not _finite(result["removed_mm3"]) or abs(result["removed_mm3"] - removed) > 1e-6
                or document["update_stamp"] != result["update_stamp"] or document["type"] != 1
                or not document["modified"] or not document["active"] or not document["document_id"]):
            raise ValueError("RevCut document or material removal differs")


def reference_metrics(after=False):
    """Fixed analytic expectation; never substitute it for an actual observation."""
    shift = 688 / (363 * math.pi)
    return dict(solid_body_count=1,
                volume_mm3=(6050 if after else 6750) * math.pi,
                surface_area_mm2=1560 * math.pi + 400 if after else 1350 * math.pi,
                centroid_mm=dict(x=-shift if after else 0, y=5, z=shift if after else 0))


def verify_metrics(actual, *, after=False):
    expected = reference_metrics(after)
    if type(actual) is not dict or type(actual.get("solid_body_count")) is not int or actual["solid_body_count"] != 1:
        raise ValueError("R13 requires exactly one measured solid")
    for key in ("volume_mm3", "surface_area_mm2"):
        value = actual.get(key)
        if not _finite(value) or not math.isclose(value, expected[key], rel_tol=1e-8, abs_tol=1e-6):
            raise ValueError(f"R13 {key} mismatch")
    center = actual.get("centroid_mm")
    if type(center) is not dict or set(center) != set("xyz") or any(
            not _finite(center[k]) or not math.isclose(center[k], expected["centroid_mm"][k], rel_tol=0, abs_tol=1e-6)
            for k in "xyz"):
        raise ValueError("R13 signed centroid mismatch; do not infer or reverse the expected direction")


def verify_removal(before, after):
    verify_metrics(before)
    verify_metrics(after, after=True)
    removed = before["volume_mm3"] - after["volume_mm3"]
    if removed <= 0 or not math.isclose(removed, 700 * math.pi, rel_tol=1e-8, abs_tol=1e-6):
        raise ValueError("R13 material removal mismatch")
    return removed
