"""Rigid SOLIDWORKS sketch frames shared by portable validation and host checks."""
import math
from typing import Sequence


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def axes_for(frame: Sequence[float]) -> tuple[tuple[float, ...], ...]:
    """Columns of the rigid model-to-sketch transform, translations in mm."""
    _require(len(frame) == 16 and all(type(x) in (int, float) and math.isfinite(x) for x in frame)
             and abs(frame[12]-1.) < 1e-10, "invalid or scaled sketch frame")
    u, v, w = tuple(zip(frame[:3], frame[3:6], frame[6:9]))
    cross = (u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0])
    _require(all(abs(math.hypot(*a)-1.) < 1e-10 for a in (u, v, w))
             and abs(math.fsum(x*y for x, y in zip(u, v))) < 1e-10
             and math.dist(cross, w) < 1e-10, "sketch transform is not a proper rotation")
    return tuple((*a, 1000*t) for a, t in zip((u, v, w), frame[9:12]))
