"""Bind the requested cylinder to the single owner of both seed wall sets."""
import math

from ..radial_pattern import dot, project, require
from .windows import _com_value as get
from .windows_entity_geometry import _numbers
from .windows_entity_observation import _sequence
from .windows_feature_inspection import _types
from .windows_multibody_references import observe_census, confirm_census
from .windows_pattern_witness import _feature_faces
from .windows_radial_pattern import _unique


def resolve(app, doc, seeds, combo):
    require([_types(f)[1] for f in seeds] == ["BlendCut", "Cut"], "expected ordered BlendCut and Cut")
    bodies = observe_census(app, doc, faces_only=True)
    walls = _sequence(get(seeds[0], "GetFaces"), "loft walls")
    require(len(walls) == 4, "expected four loft walls")
    target = bodies[_unique(app, get(walls[0], "GetBody"), [b.body for b in bodies])]
    first, second = [_feature_faces(app, f, target) for f in seeds]
    require(len(first) == len(second) == 4 and not first & second, "ambiguous seed walls")
    origin, direction = combo["axis_origin_mm"], combo["axis_direction"]
    matches = []
    for face in target.faces:
        surface = get(face, "GetSurface")
        cylinder = get(surface, "IsCylinder")
        require(type(cylinder) is bool, "unreadable cylinder type")
        if cylinder:
            params = _numbers(get(surface, "CylinderParams"), 7, "axis cylinder")
            point = [v*1000 for v in params[:3]]
            if (math.dist(direction, params[3:6]) <= 1e-7
                    and abs(params[6]*1000 - combo["axis_radius_mm"]) <= 1e-6
                    and math.dist(project(point, direction, dot(origin, direction)), origin) <= 1e-6):
                matches.append(face)
    require(len(matches) == 1, "expected one matching seed-body cylinder")
    confirm_census(app, bodies, observe_census(app, doc, faces_only=True))
    return matches[0]
