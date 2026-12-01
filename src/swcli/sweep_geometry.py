"""Analytic verification for bounded 10 mm diameter swept bosses."""

import math


SWEEP_PATH_LENGTHS_MM = (30, 40)
SWEEP_QUARTER_ARC = "quarter-arc"
SWEEP_ARC_RADIUS_MM = 30


def verify_sweep_metrics(metrics, path=30):
    if type(metrics["solid_body_count"]) is not int or metrics["solid_body_count"] != 1:
        raise ValueError("sweep must produce exactly one solid")
    if path == SWEEP_QUARTER_ARC:
        radius = SWEEP_ARC_RADIUS_MM
        length = radius * math.pi / 2
        # The toroidal volume element weights the outer side of the disk more.
        radial_centroid = (radius + 25 / (4 * radius)) * 2 / math.pi
        centroid = (radius - radial_centroid, radial_centroid, 0)
    elif path in SWEEP_PATH_LENGTHS_MM:
        length = path
        centroid = (0, length / 2, 0)
    else:
        raise ValueError("unsupported sweep path")
    for field, expected in (("volume_mm3", 25 * length * math.pi),
                            ("surface_area_mm2", (50 + 10 * length) * math.pi)):
        if not math.isclose(metrics[field], expected, rel_tol=1e-8, abs_tol=1e-6):
            raise ValueError(f"sweep {field} differs from the analytic swept solid")
    for axis, expected in zip("xyz", centroid):
        if not math.isclose(metrics["centroid_mm"][axis], expected, rel_tol=0, abs_tol=1e-6):
            raise ValueError("sweep centroid differs from the analytic swept solid")


def verify_supported_sweep_metrics(metrics):
    """Validate a receipt without access to its source sketches."""
    for path in (*SWEEP_PATH_LENGTHS_MM, SWEEP_QUARTER_ARC):
        try:
            verify_sweep_metrics(metrics, path)
        except ValueError:
            continue
        return
    raise ValueError("sweep metrics must match one supported path in full")
