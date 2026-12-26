"""Internal nonconvex witness observations, never a global clearance bound."""
import math

from ..cylinder_gap import TOL_MM, in_part
from ..volume_diff import transform_point
from .windows_closest_points import sample_faces, sample_witness


def _unplace(point, pose, motion):
    if motion is None:
        return in_part(pose, point)
    # The forward operation rotates then translates in assembly coordinates.
    shifted = [v-d for v, d in zip(point, motion["translation_mm"])]
    undo = dict(motion, angle_deg=-motion["angle_deg"], translation_mm=[0., 0., 0.])
    return in_part(pose, transform_point(undo, shifted))


def observe(angle, overlap, closest, sources, *, bindings=None):
    """Each source provides the original face census, placement and virtual motion.

    A witness must lie on its own surface and agree with a point-to-face
    observation of the opposite endpoint. A different pair may be closer.
    """
    row = dict(angle_deg=angle, state="unknown", distance_mm=None, points_mm=[], checks=[])
    if overlap:
        return dict(row, state="overlap")
    stage = "ClosestDistance"
    try:
        raw = closest()
        distance, points = raw["gap_mm"], raw["points_mm"]
        if (not math.isfinite(distance) or distance < 0 or len(points) != 2
                or any(len(p) != 3 or not all(math.isfinite(x) for x in p) for p in points)):
            raise ValueError("invalid distance or points")
        row["native"] = raw
        if abs(math.dist(*points) - distance) > TOL_MM:
            raise ValueError("native distance differs from point separation")
        fixed, moving = sources
        for index, (census, pose, motion) in enumerate((fixed, moving)):
            stage = ("fixed", "moving")[index]
            local = [_unplace(points[k], pose, motion) for k in (index, 1-index)]
            own, other = (sample_faces(census, local) if bindings is None
                          else sample_witness(census, local, bindings, stage))
            row["checks"].append(dict(role=stage, own=own, opposite=other))
            if own["distance_mm"] > TOL_MM:
                raise ValueError("witness off source body")
            if abs(other["distance_mm"] - distance) > TOL_MM:
                raise ValueError("opposite point-to-face distance disagrees")
    except Exception as exc:
        # Only optional witness acquisition is isolated. The caller still
        # checks both temporary masses, source topology and document states.
        if bindings is not None:
            bindings.clear()
        return dict(row, stage=stage, error=dict(type=type(exc).__name__, message=str(exc)))
    return dict(row, state="zero_witness" if distance == 0 else "positive_witness",
                distance_mm=distance, points_mm=points)
