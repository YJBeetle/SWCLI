"""A local sampled correspondence on curved trimmed faces."""
import math

from .windows import _com_value
from .windows_closest_points import sample_faces
from .windows_entity_references import _resolve_native
from .windows_entity_observation import _identical, classify_surface
from .windows_multibody_references import confirm_census, observe_census
from .windows_entity_geometry import _numbers
from .native_trace import native_call
from ..face_trace import HIT_MM, MAX_PROJECTION_MM, CLEAR_MM, CURVATURE, MIN_CURVATURE, SURFACE_TYPES, CURVED_TYPES


def _principal(face, sample):
    """Use the trimmed hit, with signs relative to the outward face normal."""
    surface = _com_value(face, "GetSurface")
    kind = native_call("surface-trace", "ISurface.Identity", lambda: _com_value(surface, "Identity"))
    if type(kind) is not int or kind not in CURVED_TYPES:
        raise ValueError("unrecognized curved surface type")
    if kind == 4006 and any(_com_value(surface, test) is not False for test in ("IsSphere", "IsTorus")):
        raise ValueError("inconsistent native spline classification")
    xyz = [x / 1000 for x in sample["point_mm"]]
    raw = native_call("surface-trace", "ISurface.EvaluateAtPoint",
                      lambda: surface.EvaluateAtPoint(*xyz))
    values = _numbers(raw, 11, "principal curvature")
    normal, first, second = values[:3], values[3:6], values[6:9]
    sense = _com_value(face, "FaceInSurfaceSense")
    sign = -1 if sense else 1
    if (type(sense) is not bool
            or math.dist([sign * x for x in normal], sample["outward_normal"]) > 1e-5
            or any(abs(math.hypot(*v) - 1) > 1e-5 for v in (normal, first, second))
            or any(abs(sum(a*b for a, b in zip(u, v))) > 1e-5
                   for u, v in ((normal, first), (normal, second), (first, second)))):
        raise ValueError("inconsistent principal frame at witness")
    pair = sorted(sign * k / 1000 for k in values[9:])
    if min(map(abs, pair)) <= MIN_CURVATURE:
        raise ValueError("witness requires two nonzero principal curvatures")
    return kind, pair


def observe_surface_samples(app, document, points, bridge, *, require_double_curvature=False, previous_face=None,
                            projection_limit_mm=None):
    limit = HIT_MM
    if projection_limit_mm is not None:
        if (previous_face is None or require_double_curvature is not True
                or type(projection_limit_mm) not in (int, float)
                or not HIT_MM < projection_limit_mm <= MAX_PROJECTION_MM):
            raise ValueError("bounded projection requires a captured double-curvature face")
        limit = projection_limit_mm
    census = observe_census(app, document, faces_only=True)
    if len(census) != 1:
        raise ValueError("surface witnesses require exactly one solid")
    body = census[0]
    samples = sample_faces(census, points, normals=True, tie_details=True)
    faces, indices, normals, areas = [], [], [], []
    for i, row in enumerate(samples):
        if row["distance_mm"] > limit or row["tied_faces"] != 1:
            raise ValueError(f"witness is off the surface or ambiguous: witness_index={i} "
                             f"distance_mm={row['distance_mm']} tied_faces={row['tied_faces']}")
        index = row["face_index"]
        face = body.faces[index]
        normals.append(row["outward_normal"])
        if index not in indices:
            if classify_surface(_com_value(face, "GetSurface"))[1] != "unclassified":
                raise ValueError("expected a curved witness outside plane, cylinder and cone families")
            area = _com_value(face, "GetArea")
            if type(area) not in (int, float) or not math.isfinite(area) or area <= 0:
                raise ValueError("invalid native surface area")
            areas.append(area * 1e6)
            faces.append(face)
        indices.append(index)
    same = indices[0] == indices[1]
    if any(_identical(app, a, b) != same for a, b in
           ((faces[0], faces[-1]), (faces[-1], faces[0]))):
        raise ValueError("inconsistent witness identity")
    middle, = sample_faces(census, [bridge])
    gap = middle["distance_mm"]
    if same:
        if gap > limit or middle["tied_faces"] != 1 or middle["face_index"] != indices[0]:
            raise ValueError("bridge witness must lie inside the whole face")
    elif gap < CLEAR_MM:
        raise ValueError("bridge witness still touches the solid")
    evidence = dict(normals=normals, areas_mm2=areas, bridge_distance_mm=gap)
    if require_double_curvature:
        measured = [_principal(body.faces[index], row) for index, row in zip(indices, samples)]
        evidence[SURFACE_TYPES] = [kind for kind, _ in measured]
        evidence[CURVATURE] = [pair for _, pair in measured]
    if previous_face is not None:
        if not same or not require_double_curvature:
            raise ValueError("deformation witnesses must hit one doubly curved face")
        prior, status = _resolve_native(_com_value(document, "Extension"), previous_face)
        matches = []
        if type(status) is int and status == 0 and prior is not None:
            for index, candidate in enumerate(body.faces):
                forward = _identical(app, prior, candidate)
                if forward != _identical(app, candidate, prior):
                    raise ValueError("asymmetric native face resolution")
                if forward:
                    matches.append(index)
        if matches != [indices[0]]:
            raise ValueError(f"deformation requires unique native face: status={status!r} match={matches!r}")
        evidence["distances_mm"] = [*(sample["distance_mm"] for sample in samples), gap]
        if projection_limit_mm is not None:
            evidence["projected_mm"] = [row["point_mm"] for row in (*samples, middle)]
    confirm_census(app, census, observe_census(app, document, faces_only=True))
    return body.body, faces, [0, len(faces)-1], evidence
