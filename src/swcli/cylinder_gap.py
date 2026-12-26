"""Detached scan poses, part-frame observations and X24 cylinder gap checks."""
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


def in_part(matrix, point):
    # Transform2 images of the local basis are rows. Undo translation (m)
    # then project onto those basis vectors. Input and output points are mm.
    delta = [point[k] - 1000*matrix[9+k] for k in range(3)]
    return [sum(matrix[3*j+k]*delta[k] for k in range(3)) for j in range(3)]


def follower_transform(follower, angle, index=None):
    rotation = (follower["follower_schedule_deg"][index] if "follower_schedule_deg" in follower
                else angle*follower["follower_ratio"] + follower["follower_phase_deg"])
    return dict(rotation_axis=follower["follower_axis"], pivot_mm=follower["follower_pivot_mm"],
                angle_deg=rotation,
                translation_mm=[0., 0., 0.])


def sample_transforms(angle, *, rotation_axis, pivot_mm, phase_deg, follower, sample_index,
                      follower_offset_mm, moving_translation_mm):
    """Virtual motion in assembly coordinates, in fixed/moving component order."""
    primary = dict(rotation_axis=rotation_axis, angle_deg=angle + phase_deg, pivot_mm=pivot_mm,
                   translation_mm=list(moving_translation_mm or (0., 0., 0.)))
    secondary = follower_transform(follower, angle, sample_index) if follower else None
    if secondary and follower_offset_mm:
        secondary["translation_mm"] = [follower_offset_mm*u for u in secondary["rotation_axis"]]
    return secondary, primary


def unplace(point, pose, motion):
    if motion is None:
        return in_part(pose, point)
    # The forward operation rotates then translates in assembly coordinates.
    shifted = [v-d for v, d in zip(point, motion["translation_mm"])]
    undo = dict(motion, angle_deg=-motion["angle_deg"], translation_mm=[0., 0., 0.])
    return in_part(pose, transform_point(undo, shifted))


def check_gap(row, overlap, *, poses=None, follower=None, rotation_axis=(1., 0., 0.), pivot_mm=(0., 2., 17.), phase_deg=0.):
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
    start_b, start_a = transform_point(inverse, b), transform_point(inverse, a)
    if follower:
        undo = follower_transform(follower, row["angle_deg"])
        undo["angle_deg"] *= -1
        a, b = transform_point(undo, a), transform_point(undo, b)
    if poses is None:
        _support(a, b, 0.)
        _support(start_b, start_a, 30.)
    else:
        _support(in_part(poses[0], a), in_part(poses[0], b), 5.)
        _support(in_part(poses[1], start_b), in_part(poses[1], start_a), 5.)
