"""Analytic verification for a 10 mm diameter straight sweep."""

import math


SWEEP_PATH_LENGTHS_MM = (30, 40)


def verify_sweep_metrics(metrics, path_length_mm=30):
    if type(metrics["solid_body_count"]) is not int or metrics["solid_body_count"] != 1:
        raise ValueError("sweep must produce exactly one solid")
    for field, expected in (("volume_mm3", 25 * path_length_mm * math.pi),
                            ("surface_area_mm2", (50 + 10 * path_length_mm) * math.pi)):
        if not math.isclose(metrics[field], expected, rel_tol=1e-8, abs_tol=1e-6):
            raise ValueError(f"sweep {field} differs from the analytic cylinder")
    for axis, expected in zip("xyz", (0, path_length_mm / 2, 0)):
        if not math.isclose(metrics["centroid_mm"][axis], expected, rel_tol=0, abs_tol=1e-6):
            raise ValueError("sweep centroid differs from the analytic cylinder")


def verify_supported_sweep_metrics(metrics):
    """Validate a receipt without access to its source sketches."""
    for length in SWEEP_PATH_LENGTHS_MM:
        try:
            verify_sweep_metrics(metrics, length)
        except ValueError:
            continue
        return
    raise ValueError("sweep metrics must match one supported path in full")
