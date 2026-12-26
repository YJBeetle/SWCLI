"""Unsigned nearest points on actual faces, with no persistent or edit handles."""
import math
from struct import pack

from ..multibody_reference_contracts import TIE_MM
from .native_trace import native_call
from .windows import _com_value
from .windows_entity_geometry import _direction, _millimeters, _numbers
from .windows_simple_hole_dispatch import bind_closest_point


def _normal(face, uv, hit, cache, key):
    cached = cache.get(key)
    surface = _com_value(face, "GetSurface") if cached is None else cached[0]
    values = _numbers(native_call("closest-points", "ISurface.Evaluate",
                                  lambda: surface.Evaluate(*uv, 0, 0)), 6, "surface XYZ and normal")
    if math.dist(_millimeters(values[:3], "surface XYZ"), hit) > 1e-5:
        raise ValueError("native UV evaluation disagrees with closest point")
    if cached is None:
        sense = _com_value(face, "FaceInSurfaceSense")
        if type(sense) is not bool:
            raise ValueError("unavailable face sense")
        cache[key] = surface, sense
    else:
        sense = cached[1]
    normal = _direction(values[3:], "surface normal")
    return [-x for x in normal] if sense else normal


def _bind_faces(census, selected):
    # Bind once per face. Never skip a failed candidate: it could be the nearest.
    return [(i, j, bind_closest_point(face, {}, "closest-points"))
            for i, body in enumerate(census) for j, face in enumerate(body.faces)
            if selected is None or j in selected]


def sample_witness(census, points, bindings, role):
    """Reuse only interfaces from this scan's exact list of frozen BodyCensus rows."""
    original, rows, faces = bindings.get(role, (None, (), None))
    if (original is not census or len(rows) != len(census)
            or any(old is not current for old, current in zip(rows, census))):
        faces = _bind_faces(census, None)
        bindings[role] = (census, tuple(census), faces)
    return _sample_faces(census, points, faces, normals=False, tie_details=False)


def sample_faces(census, points, *, selected=None, normals=False, tie_details=False):
    return _sample_faces(census, points, _bind_faces(census, selected), normals=normals, tie_details=tie_details)


def sample_page(indexed_faces, points):
    """Keep traversal positions even when filtering leaves gaps or crosses bodies."""
    if not indexed_faces:
        return []
    faces = [(i, j, bind_closest_point(face, {}, "closest-points")) for i, j, face in indexed_faces]
    return _sample_faces(None, points, faces, normals=False, tie_details=False, reuse_page_hits=True)


def _sample_faces(census, points, faces, *, normals, tie_details, reuse_page_hits=False):
    samples = []
    # Positions identify faces only within this census. Evaluate every hit at its own UV.
    normal_inputs = {}
    # Only reuse within a single page. Never carry a hit across pages,
    # changing motion poses or normal evaluations. Preserve signed zeros.
    page_hits = {}
    for index, point in enumerate(points):
        if reuse_page_hits:
            key = pack(">ddd", *point)
            previous = page_hits.get(key)
            if previous is not None:
                samples.append(dict(previous, input_mm=point, point_mm=previous["point_mm"].copy(),
                                    uv_native=previous["uv_native"].copy()))
                continue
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
        tied = [c for c in candidates if c[0] - distance <= TIE_MM]
        samples.append(dict(input_mm=point, point_mm=hit, uv_native=uv, distance_mm=distance,
                            body_index=i, face_index=j, tied_faces=len(tied)))
        if reuse_page_hits:
            page_hits[key] = samples[-1]
        if tie_details:
            samples[-1]["ties"] = [
                dict(distance_mm=d, body_index=b, face_index=f, point_mm=p, uv_native=u)
                for d, b, f, p, u in sorted(tied)
            ]
        if normals:
            try:
                normal = _normal(census[i].faces[j], uv, hit, normal_inputs, (i, j))
                projection = math.fsum((x-y)*n for x, y, n in zip(point, hit, normal))
                samples[-1].update(outward_normal=normal, normal_projection_mm=projection)
            except Exception as exc:
                raise RuntimeError(f"sample {index}, body {i}, face {j}: {exc}") from exc
    return samples
