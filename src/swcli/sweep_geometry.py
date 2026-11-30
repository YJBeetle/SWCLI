"""Analytic verification for the fixed 10 mm diameter by 30 mm sweep."""

import math


def verify_sweep_metrics(metrics):
    if type(metrics["solid_body_count"]) is not int or metrics["solid_body_count"] != 1:
        raise ValueError("sweep must produce exactly one solid")
    for field, expected in (("volume_mm3", 750 * math.pi), ("surface_area_mm2", 350 * math.pi)):
        if not math.isclose(metrics[field], expected, rel_tol=1e-8, abs_tol=1e-6):
            raise ValueError(f"sweep {field} differs from the analytic cylinder")
    for axis, expected in zip("xyz", (0, 15, 0)):
        if not math.isclose(metrics["centroid_mm"][axis], expected, rel_tol=0, abs_tol=1e-6):
            raise ValueError("sweep centroid differs from the analytic cylinder")
