"""Measurement bounds for an equal-section native loft."""

import math


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def verify_loft_metrics(metrics):
    """Bound the native loft's approximation to the ideal cylinder."""
    _require(type(metrics["solid_body_count"]) is int and metrics["solid_body_count"] == 1,
            "loft must produce exactly one solid")
    for field, expected in (("volume_mm3", 750 * math.pi), ("surface_area_mm2", 350 * math.pi)):
        delta = metrics[field] - expected
        relative = delta / expected
        _require(abs(relative) <= 1e-4, f"loft {field} differs from the analytic cylinder by more than 0.01%")
    for axis, expected in zip("xyz", (0, 15, 0)):
        actual = metrics["centroid_mm"][axis]
        _require(abs(actual - expected) <= 1e-4, f"loft centroid {axis} differs from the analytic cylinder")


def verify_loft_box(minimum_mm, maximum_mm):
    """Verify the approximate model-space bounds in millimeters."""
    _require(len(minimum_mm) == len(maximum_mm) == 3 and all(
        abs(actual - ideal) <= 0.25
        for actual, ideal in zip((*minimum_mm, *maximum_mm), (-5, 0, -5, 5, 30, 5))),
        "approximate native loft box differs from expected extent")
