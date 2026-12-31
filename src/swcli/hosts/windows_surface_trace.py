"""A local sampled correspondence on non-analytic trimmed faces."""
import math

from .windows import _com_value
from .windows_closest_points import sample_faces
from .windows_entity_observation import _identical, classify_surface
from .windows_multibody_references import confirm_census, observe_census
from ..face_trace import HIT_MM, CLEAR_MM


def observe_surface_samples(app, document, points, bridge):
    census = observe_census(app, document, faces_only=True)
    if len(census) != 1:
        raise ValueError("surface witnesses require exactly one solid")
    body = census[0]
    samples = sample_faces(census, points, normals=True, tie_details=True)
    faces, indices, normals, areas = [], [], [], []
    for row in samples:
        if row["distance_mm"] > HIT_MM or row["tied_faces"] != 1:
            raise ValueError("witness is off the surface or ambiguous")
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
        if gap > HIT_MM or middle["tied_faces"] != 1 or middle["face_index"] != indices[0]:
            raise ValueError("bridge witness must lie inside the whole face")
    elif gap < CLEAR_MM:
        raise ValueError("bridge witness still touches the solid")
    confirm_census(app, census, observe_census(app, document, faces_only=True))
    return body.body, faces, [0, len(faces)-1], dict(
        normals=normals, areas_mm2=areas, bridge_distance_mm=gap)
