"""Geometry and identity checks for a concentric guide paired with a distance mate."""
import math

from . import windows_assembly_mates as native
from .windows_assembly_mate_geometry import PARALLEL_TOLERANCE, signed_cylinder_dot


def signed_gap(components, endpoints):
    """Rooted signed gap using unit outward normals; anti-parallel is not aligned."""
    planes = []
    native.require(len(components) == len(endpoints) == 2, "exactly two planar endpoints required")
    for component, end in zip(components, endpoints):
        native.require(component["name"] == end["component_name"], "endpoint owner order changed")
        plane = component["faces"][end["face_index"]]["geometry"]["surface_geometry"]["plane"]
        pose = component["transform"]
        normal, point = plane["outward_normal"], plane["point_mm"]
        native.require(len(normal) == len(point) == 3 and all(type(x) in (int, float) and math.isfinite(x)
                       for x in (*normal, *point)), "plane observation is unavailable")
        native.require(abs(sum(x*x for x in normal) - 1) <= 1e-8, "outward normal is not unit")
        rotate = lambda v: [sum(v[j] * pose[j*3+i] for j in range(3)) for i in range(3)]
        planes.append(([x + pose[9+i]*1000 for i, x in enumerate(rotate(point))], rotate(normal)))
    (point, normal), (other, other_normal) = planes
    native.require(abs(sum(a*b for a, b in zip(normal, other_normal)) - 1) <= 1e-8,
                   "distance edit requires co-oriented outward normals", "UnsupportedAssemblyMateScope")
    gap = sum((b-a)*n for a, b, n in zip(point, other, normal))
    native.require(math.isfinite(gap), "signed plane separation is unavailable")
    return gap


def check_guide(app, inventory, distance, indices):
    fixed, moving = inventory.components
    native.require(native.same(app, fixed.source, moving.source) and fixed.facts["state"] == moving.facts["state"],
                   "guide requires the same source part and configuration", "UnsupportedAssemblyMateScope")
    components = inventory.census.value["components"]
    offset = len(components[0]["faces"])
    for pair in (indices, tuple(e["face_index"] for e in distance["endpoints"])):
        native.require(native.same(app, inventory.census.bindings[pair[0]].source,
                                   inventory.census.bindings[offset + pair[1]].source),
                       "the guide and distance must each use one source face", "MateTargetMismatch")
    for c, plane, cylinder in zip(components, distance["endpoints"], indices):
        faces = c["faces"]
        n = faces[plane["face_index"]]["geometry"]["surface_geometry"]["plane"]["outward_normal"]
        axis = faces[cylinder]["geometry"]["surface_geometry"]["cylinder"]["axis_direction"]
        native.require(min(math.dist(n, axis), math.dist(n, [-x for x in axis])) <= PARALLEL_TOLERANCE,
                       "guide must be normal to both distance planes", "MateTargetMismatch")
    native.require(abs(signed_cylinder_dot(components, indices)-1) <= PARALLEL_TOLERANCE,
                   "guide axes must point in the same direction", "MateTargetMismatch")
