"""Cross-check X24 nearest points in the two unrotated cylinder frames."""
import math

from .volume_diff import transform_point

TOL_MM = 1e-6


def _support(point, other, center_z):
    x, y, z = point
    z -= center_z
    radial = math.hypot(x, y)
    if abs(max(radial - 4., abs(z) - 5.)) > TOL_MM:
        raise ValueError("closest point off the finite cylinder")
    distance = math.dist(point, other)
    if distance <= TOL_MM:
        return
    # A closest pair on disjoint convex bodies must attain both supporting
    # planes perpendicular to the segment connecting the witnesses.
    u, v, w = [(b-a)/distance for a, b in zip(point, other)]
    support = 4.*math.hypot(u, v) + 5.*abs(w)
    if abs(support - (x*u + y*v + z*w)) > TOL_MM:
        raise ValueError("points do not bound the minimum gap")


def check_gap(row, overlap, *, rotation_axis=(1., 0., 0.), pivot_mm=(0., 2., 17.), phase_deg=0.):
    distance, points = row["gap_mm"], row["points_mm"]
    if not math.isfinite(distance) or distance < 0:
        raise ValueError("invalid solid gap")
    if overlap:
        if distance != 0 or points:
            raise ValueError("overlap requires zero solid gap without witnesses")
        return
    if len(points) != 2 or any(len(p) != 3 or not all(math.isfinite(x) for x in p) for p in points):
        raise ValueError("expected two finite closest points")
    a, b = points
    if abs(math.dist(a, b) - distance) > TOL_MM:
        raise ValueError("gap differs from witness distance")
    inverse = dict(rotation_axis=rotation_axis, pivot_mm=pivot_mm, translation_mm=[0., 0., 0.],
                   angle_deg=-(row["angle_deg"] + phase_deg))
    _support(a, b, 0.)
    _support(transform_point(inverse, b), transform_point(inverse, a), 30.)
