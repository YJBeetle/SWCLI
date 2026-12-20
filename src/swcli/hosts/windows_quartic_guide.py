"""Geometric guard for the measured 20-cut ring, in model coordinates."""
import math

from .. import guide_twelfth
from .native_trace import native_call
from .windows import _com_value as read, _dispatch
from .windows_entity_geometry import _numbers


def _nearest(faces, point):
    candidates = []
    for index, face in enumerate(faces):
        raw = native_call("guide", "IFace2.GetClosestPointOn", lambda: face.GetClosestPointOn(*point))
        closest = _numbers(raw, 5, "closest XYZ/UV")[:3]
        distance = math.dist(point, closest)
        if not math.isfinite(distance):
            raise ValueError("nonfinite guide surface distance")
        candidates.append((distance, index, closest))
    return min(candidates)


def ring_samples(doc, baseline=None, *, variable=False, twelfth=False):
    """Check 60 distinct angle/station pairs. Face ordinals are local to this census."""
    if variable and twelfth:
        raise ValueError("cannot combine guide and variable edits")
    body, = doc.GetBodies2(0, False)
    body = _dispatch(body)
    faces = [_dispatch(face) for face in read(body, "GetFaces")]
    if len(faces) != 23 or read(body, "GetFaceCount") != len(faces):
        raise ValueError("expected one 23-face ring")
    points = {}
    assignment = {}
    for t in (.25, .5, .75):
        if twelfth:
            original = guide_twelfth.point_m(t, edited=False)[0]
            target_radius = guide_twelfth.point_m(t, edited=True)[0]
        else:
            shape = t - 2*t**2 + 2*t**3 - t**4
            original = .0027 + .002*(shape if variable else t*(1-t))
            target_radius = .0027 + (.0015 if variable else .002)*shape
        for i in range(20):
            angle = i*math.pi/10

            def radial(radius):
                return (radius*math.cos(angle), .03*t, radius*math.sin(angle))

            target = radial(original if baseline is None else target_radius)
            control = radial(target_radius) if baseline is None else baseline[t, i]
            error, index, closest = _nearest(faces, target)
            if error >= 1e-5 or _nearest(faces, control)[0] <= 5e-5:
                raise ValueError(f"guide surface or control differs at t={t}, instance={i}")
            if twelfth and baseline is not None:
                shift = math.hypot(closest[0], closest[2]) - math.hypot(control[0], control[2])
                if abs(shift - (target_radius-original)) >= 2e-5:
                    raise ValueError(f"guide radial shift differs at t={t}, instance={i}")
            if assignment.setdefault(i, index) != index:
                raise ValueError("guide face changed between stations")
            points[t, i] = closest
        if len(set(assignment.values())) != 20:
            raise ValueError("expected twenty distinct guide faces")
    return points
