"""Resolve a pair of external gear axes from the observed component poses."""
from dataclasses import dataclass
import math

from .assembly_pose_profiles import rigid


@dataclass(frozen=True)
class LocalGear:
    """Part coordinates. Axis orientation sets the positive rotation sense."""
    teeth: int
    axis: tuple
    pivot_mm: tuple
    phase_deg: float


def _vector(values, bound):
    return (isinstance(values, (list, tuple)) and len(values) == 3
            and all(type(v) in (int, float) and -bound <= v <= bound for v in values))


def _validate(gear):
    if not isinstance(gear, LocalGear) or type(gear.teeth) is not int or not 1 <= gear.teeth <= 1000:
        raise ValueError("expected an integer tooth count from 1 to 1000")
    if type(gear.phase_deg) not in (float, int) or not -360 <= gear.phase_deg <= 360:
        raise ValueError("invalid gear phase")
    if not _vector(gear.axis, 1) or abs(math.hypot(*gear.axis) - 1) > 1e-10:
        raise ValueError("expected a unit local axis")
    if not _vector(gear.pivot_mm, 1000):
        raise ValueError("invalid local pivot")


def gear_ratio(driver, follower):
    _validate(driver)
    _validate(follower)
    ratio = -driver.teeth / follower.teeth
    if not 0.001 <= abs(ratio) <= 100:
        raise ValueError("unsupported follower ratio")
    return ratio


def _placed_axis(gear, matrix):
    rigid(matrix)
    # Transform2 rows are the images of the local basis vectors. Translation
    # is in metres and applies only to points, never to directions.
    def rotate(vector):
        return [sum(matrix[3*j+k]*vector[j] for j in range(3)) for k in range(3)]

    axis = rotate(gear.axis)
    pivot = [x + 1000*matrix[9+k] for k, x in enumerate(rotate(gear.pivot_mm))]
    if not _vector(pivot, 1000):
        raise ValueError("invalid assembly pivot")
    return [x / math.hypot(*axis) for x in axis], pivot


def gear_motion(*, driver, follower, moving_pose, fixed_pose):
    """Build assembly-frame options for the existing detached solid sampler."""
    ratio = gear_ratio(driver, follower)
    a, p = _placed_axis(driver, moving_pose)
    b, q = _placed_axis(follower, fixed_pose)
    normal = [a[1]*b[2] - a[2]*b[1], a[2]*b[0] - a[0]*b[2], a[0]*b[1] - a[1]*b[0]]
    sine = math.hypot(*normal)
    if sine <= 1e-8:
        raise ValueError("parallel or nearly parallel gear axes")
    distance = abs(sum((x-y)*n for x, y, n in zip(p, q, normal))) / sine
    if distance > 1e-6:
        raise ValueError("gear axes do not intersect")
    return dict(rotation_axis=a, pivot_mm=p, phase_deg=driver.phase_deg,
                follower=dict(follower_axis=b, follower_pivot_mm=q,
                              follower_phase_deg=follower.phase_deg, follower_ratio=ratio))
