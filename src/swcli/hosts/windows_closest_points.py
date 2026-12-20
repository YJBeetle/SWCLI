"""Unsigned nearest points on actual faces, with no persistent or edit handles."""
import math

from .native_trace import native_call
from .windows_entity_geometry import _millimeters, _numbers
from .windows_simple_hole_dispatch import bind_closest_point


def sample_faces(census, points):
    # Bind once per face. Never skip a failed candidate: it could be the nearest.
    faces = [(i, j, bind_closest_point(face, {}, "closest-points"))
             for i, body in enumerate(census) for j, face in enumerate(body.faces)]
    samples = []
    for index, point in enumerate(points):
        xyz = tuple(v / 1000 for v in point)
        candidates = []
        for i, j, face in faces:
            try:
                raw = native_call("closest-points", "IFace2.GetClosestPointOn",
                                  lambda: face.GetClosestPointOn(*xyz))
                values = _numbers(raw, 5, "closest XYZ/UV")
                hit = _millimeters(values[:3], "closest XYZ")
                distance = math.dist(point, hit)
                if not math.isfinite(distance):
                    raise ValueError("nonfinite distance")
            except Exception as exc:
                raise RuntimeError(f"sample {index}, body {i}, face {j}: {exc}") from exc
            candidates.append((distance, i, j, hit, values[3:]))
        distance, i, j, hit, uv = min(candidates)
        tied = sum(abs(c[0] - distance) <= 1e-7 for c in candidates)
        samples.append(dict(input_mm=point, point_mm=hit, uv_native=uv, distance_mm=distance,
                            body_index=i, face_index=j, tied_faces=tied))
    return samples
