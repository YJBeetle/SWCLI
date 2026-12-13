"""Closed motion presets, not a general transform or native-evidence authority.

X24 uses the existing generated pair's identity basis and (0, 0, 25) mm
origin. No new COM rotation/composition API or caller-supplied matrix is used.
"""
from dataclasses import dataclass
import math


@dataclass(frozen=True)
class Motion:
    name: str
    scope: str
    final: tuple
    delta: tuple
    axis: tuple
    pivot: tuple

    def intent(self):
        return dict(profile=self.name, frame="root", order="rotate_then_translate",
                    axis_root=list(self.axis), pivot_root_mm=list(self.pivot),
                    angle_deg=90, translation_root_mm=list(self.delta))

    def points_m(self):
        # Independent explicit point equations, NOT multiplication by final.
        # The unequal, non-coplanar witnesses expose transpose and order errors.
        points = ((0, 0, 0), (10, 0, 0), (0, 10, 0), (0, 0, 10)) if self.name == LEGACY.name else WITNESSES_MM
        for x, y, z in points:
            if self.name == LEGACY.name:
                after = (5-y, -2+x, 26+z)
            elif self.name == ECCENTRIC.name:
                after = (1+x, 17-z, 23+y)
            else:
                raise ValueError("unknown pose profile")
            yield tuple(v/1000 for v in (x, y, z)), tuple(v/1000 for v in after)


LEGACY = Motion("axial-z-v1", "generated-cylinder-pair-v1",
                (0., 1., 0., -1., 0., 0., 0., 0., 1., .005, -.002, .026, 1., 0., 0., 0.),
                (5, -2, 1), (0, 0, 1), (0, 0, 25))
ECCENTRIC = Motion("eccentric-x-v1", "generated-cylinder-pair-eccentric-x-v1",
                   (1., 0., 0., 0., 0., 1., 0., -1., 0., .001, .017, .023, 1., 0., 0., 0.),
                   (1, 2, 3), (1, 0, 0), (0, 10, 30))
WITNESSES_MM = ((0, 0, 0), (7, 0, 0), (0, 3, 0), (0, 0, 11), (2, 3, 5))
NAMES = (LEGACY.name, ECCENTRIC.name)
PROFILE_SCHEMA = {"type": "string", "enum": list(NAMES)}


def get(name=LEGACY.name):
    for motion in (LEGACY, ECCENTRIC):
        if type(name) is str and motion.name == name:
            return motion
    raise ValueError("unknown pose profile; custom motion is not supported")


def rigid(values):
    """Reject factory repair, nonfinite/bool, reflections and reserved-slot drift."""
    if (len(values) != 16 or any(type(v) not in (int, float) or not math.isfinite(v) for v in values)
            or list(values[12:]) != [1, 0, 0, 0]):
        raise ValueError("expected finite rigid Transform2 with exact unit scale and zero reserved slots")
    a, b, c = [values[i:i+3] for i in (0, 3, 6)]
    rows = (a, b, c)
    if any(abs(sum(x*y for x, y in zip(r, s)) - int(i == j)) > 1e-10
           for i, r in enumerate(rows) for j, s in enumerate(rows)):
        raise ValueError("expected orthonormal Transform2")
    det = a[0]*(b[1]*c[2]-b[2]*c[1])-a[1]*(b[0]*c[2]-b[2]*c[0])+a[2]*(b[0]*c[1]-b[1]*c[0])
    if abs(det-1) > 1e-10:
        raise ValueError("expected right-handed Transform2; reflection is not supported")
