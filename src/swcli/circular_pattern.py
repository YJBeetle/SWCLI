"""Bounded circular-pattern contract; 25/3 is a candidate pending native acceptance.

Only fixed pitch about the fixture's +Z axis is supported. Counts include the
seed. No arbitrary angles, full circles, equal-spacing mode or new native API.
"""

import math

CIRCULAR_PATTERN_PAIRS = ((30, 3), (45, 2), (25, 3))
CIRCULAR_PATTERN_DESCRIPTION = (
    "Supported pairs are 30 degrees with 3 total instances, 45 degrees with 2 total instances, "
    "or candidate 25 degrees with 3 total instances, including the seed. "
    "Fixed pitch only; 25/3 is pending Windows native acceptance."
)


def validate_pair(pitch_deg, total_instances):
    """Reject unknown pairings and numeric coercions before any native access."""
    if (type(pitch_deg) not in (int, float) or type(total_instances) is not int
            or (pitch_deg, total_instances) not in CIRCULAR_PATTERN_PAIRS):
        raise ValueError(CIRCULAR_PATTERN_DESCRIPTION)


def result_pair_constraint():
    """Link all present intent/proof fields to one exact pair, including errors.

    anyOf is intentional: failure receipts can omit intent/proof fields. Such a
    partial receipt can match multiple pairs (e.g. count=3 alone), whereas a
    successful receipt requires both fields and matches exactly one pair.
    Never infer a unique pitch from a shared count.
    """
    return {"anyOf": [
        {"properties": {
            "pitch_deg": {"const": pitch},
            "total_instances": {"const": count},
            "verification": {"properties": {
                "pitch_deg": {"const": pitch},
                "total_instances": {"const": count},
                "hole_centers_xy_mm": {"minItems": count, "maxItems": count},
            }},
        }} for pitch, count in CIRCULAR_PATTERN_PAIRS
    ]}


def expected_centers(pitch_deg, total_instances):
    """Analytic fixture expectation, not native evidence; sorted XY multiset."""
    validate_pair(pitch_deg, total_instances)
    return sorted(
        (-30 + 11 * math.cos(angle) - 3 * math.sin(angle),
         -15 + 11 * math.sin(angle) + 3 * math.cos(angle))
        for angle in (math.radians(pitch_deg * i) for i in range(total_instances))
    )


def validate_success(result):
    """Validate geometry after structural schema checks, without zip truncation."""
    pitch, count = result["pitch_deg"], result["total_instances"]
    centers = expected_centers(pitch, count)
    actual = result["verification"]["hole_centers_xy_mm"]
    if (result["feature_id"] == result["feature"]["feature_id"]
            or len(actual) != count
            or any(len(point) != 2 for point in actual)
            or any(not math.isclose(value, target, rel_tol=0, abs_tol=1e-5)
                   for point, expected in zip(sorted(actual), centers)
                   for value, target in zip(point, expected))
            or not math.isclose(result["before_volume_mm3"], 18000 - 16 * math.pi, rel_tol=0, abs_tol=1e-5)
            or not math.isclose(result["after_volume_mm3"], 18000 - count * 16 * math.pi, rel_tol=0, abs_tol=1e-5)):
        raise ValueError("inconsistent seed, centers or volume")
