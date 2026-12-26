"""Detached scan poses, part-frame observations and X24 cylinder gap checks."""
import math

from .volume_diff import transform_point

TOL_MM = 1e-6


def _supports_pair(points, bases, normal):
    length = math.hypot(*normal)
    if not length:
        return False
    for point, basis, sense in zip(points, bases, (1, -1)):
        x, y, z = point
        u, v, w = [sense * sum(a*b for a, b in zip(normal, axis)) / length for axis in basis]
        support = 4.*math.hypot(u, v) + 5.*abs(w)
        if not abs(support - (x*u + y*v + z*w)) <= TOL_MM:
            return False
    return True


def _cross(a, b):
    x, y, z = a
    u, v, w = b
    return (y*w - z*v, z*u - x*w, x*v - y*u)


def _basis(pose, motion):
    # Images of the part axes in the sampled assembly, without translation.
    rows = [pose[i:i+3] for i in (0, 3, 6)]
    if motion is None:
        return rows
    rotation = dict(motion, pivot_mm=[0., 0., 0.], translation_mm=[0., 0., 0.])
    return [transform_point(rotation, axis) for axis in rows]


def _check_contact(points, bases):
    # Coincident witnesses can also lie on crossing faces. Require opposite
    # support at the witnesses. Smooth contact supplies a cap or side normal.
    # At two rims a common normal must be perpendicular to both rim tangents.
    candidates, tangents = [], []
    for (x, y, _), (u, v, axis) in zip(points, bases):
        radial = [x*a + y*b for a, b in zip(u, v)]
        candidates.extend((axis, radial))
        tangents.append(_cross(axis, radial))
    candidates.append(_cross(*tangents))
    for normal in candidates:
        if _supports_pair(points, bases, normal) or _supports_pair(points, bases, [-v for v in normal]):
            return
    raise ValueError("zero gap lacks a common supporting plane")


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
    separation = math.dist(*points)
    if abs(separation - distance) > TOL_MM:
        raise ValueError("gap differs from witness distance")
    motions = sample_transforms(row["angle_deg"], rotation_axis=rotation_axis, pivot_mm=pivot_mm,
                                phase_deg=phase_deg, follower=follower, sample_index=None,
                                follower_offset_mm=0., moving_translation_mm=None)
    if poses is None:
        # X24 default centers at assembly z=0 and 30 mm, local z=5 mm.
        poses = [[1., 0., 0., 0., 1., 0., 0., 0., 1., 0., 0., z, 1., 0., 0., 0.] for z in (-.005, .025)]
    local = []
    for point, pose, motion in zip(points, poses, motions):
        x, y, z = unplace(point, pose, motion)
        z -= 5.
        if not abs(max(math.hypot(x, y) - 4., abs(z) - 5.)) <= TOL_MM:
            raise ValueError("closest point off the finite cylinder")
        local.append((x, y, z))
    bases = [_basis(pose, motion) for pose, motion in zip(poses, motions)]
    if separation <= TOL_MM:
        _check_contact(local, bases)
        return
    # A closest pair on disjoint convex bodies must attain both supporting
    # planes perpendicular to the segment connecting the witnesses.
    if not _supports_pair(local, bases, [b-a for a, b in zip(*points)]):
        raise ValueError("points do not bound the minimum gap")
