"""R13 bounded RevCut contract. Public creation stays closed pending native proof.

The private Windows candidate is a calibration implementation, not a public
bypass. Aggregate geometry is necessary but cannot establish set difference,
body validity, saved identity or independent-process readback.
"""

import math

OPERATION = "feature.revolve-cut"
BOUNDS = (2, -5, 12, 15)
AXIS = (0, -5, 0, 15)
ANGLE = 90
DESCRIPTION = (
    "R13 candidate: standard Front offset rectangle [2,-5,12,15] mm, ordered +Y "
    "construction axis [0,-5,0,15], 90 degrees from +X toward -Z. "
    "Public native creation is not calibrated and always refuses without selection "
    "or activation; no environment flag or request option unlocks it."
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
                error=dict(type="RevCutNotCalibrated", message=DESCRIPTION))


def result_schema(document_schema, error_schema):
    """No successful public result can be represented before native qualification."""
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://swcli.dev/schema/v1/results/feature.revolve-cut.schema.json",
        "title": "SWCLI R13 RevCut guarded candidate result",
        "type": "object", "additionalProperties": False,
        "properties": {
            "ok": {"type": "boolean", "const": False}, "action": {"type": "string", "const": OPERATION},
            "document": document_schema, "session_id": {"type": "string"},
            **parameters(),
            "mutation": {"type": "object", "additionalProperties": False,
                         "properties": {key: {"type": "boolean", "const": False} for key in
                                        ("attempted", "creation_returned", "may_have_changed")},
                         "required": ["attempted", "creation_returned", "may_have_changed"]},
            "cleanup_errors": {"type": "array", "maxItems": 0, "items": {"type": "string"}},
            "native_execution_verified": {"type": "boolean", "const": False},
            "full_acceptance_eligible": {"type": "boolean", "const": False},
            "error": {**error_schema, "properties": {**error_schema["properties"],
                      "type": {"type": "string", "const": "RevCutNotCalibrated"}}},
        },
        "allOf": [{"properties": {"expected_profile_mm": {"const": list(BOUNDS)},
                                  "axis_mm": {"const": list(AXIS)}}}],
        "required": ["ok", "action", "sketch_id", "expected_profile_mm", "axis_mm", "angle_deg", "mutation",
                     "cleanup_errors", "native_execution_verified", "full_acceptance_eligible", "error"],
    }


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
