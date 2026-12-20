"""Analytic mate solve checks using rooted component transforms."""
import math

from ..assembly_mate_contracts import DISTANCE_SOLVE_TOLERANCE_MM as LINEAR_TOLERANCE_MM

PARALLEL_TOLERANCE = 1e-8


def separation(components, endpoints, surface):
    """Return unsigned plane separation or axis offset (mm), and parallel residual."""
    coordinates = []
    for component, end in zip(components, endpoints):
        if component["name"] != end["component_name"]:
            raise ValueError("mate endpoint order changed")
        geometry = component["faces"][end["face_index"]]["geometry"]["surface_geometry"][surface]
        if surface == "plane":
            point, direction = geometry["point_mm"], geometry["surface_normal"]
        else:
            point, direction = geometry["axis_point_mm"], geometry["axis_direction"]
        pose = component["transform"]
        rotated_point = [sum(point[j] * pose[j * 3 + i] for j in range(3)) for i in range(3)]
        rotated_direction = [sum(direction[j] * pose[j * 3 + i] for j in range(3)) for i in range(3)]
        coordinates.append(([p + pose[9+i] * 1000 for i, p in enumerate(rotated_point)], rotated_direction))

    (origin, axis), (other_origin, other_axis) = coordinates
    delta = [a - b for a, b in zip(origin, other_origin)]
    axial = sum(a * b for a, b in zip(delta, axis))
    error = abs(axial) if surface == "plane" else math.hypot(
        *(a - axial * b for a, b in zip(delta, axis))
    )
    parallel = abs(1 - abs(sum(a * b for a, b in zip(axis, other_axis))))
    return error, parallel


def _assembly_direction(component, local):
    pose = component["transform"]
    return [sum(local[j] * pose[j * 3 + i] for j in range(3)) for i in range(3)]


def _plane_normal(component, index):
    local = component["faces"][index]["geometry"]["surface_geometry"]["plane"]["outward_normal"]
    return _assembly_direction(component, local)


def _dot(left, right):
    return sum(a * b for a, b in zip(left, right))


def signed_cylinder_dot(components, indices):
    """Axis signs are comparable only for two instances of the same source face."""
    axes = [
        _assembly_direction(c, c["faces"][i]["geometry"]["surface_geometry"]["cylinder"]["axis_direction"])
        for c, i in zip(components, indices)
    ]
    return _dot(*axes)


def opposite_plane_residual(components, indices):
    fixed, floating = components
    return abs(1 + _dot(_plane_normal(fixed, indices[0]), _plane_normal(floating, indices[1])))


def signed_plane_angle(components, indices, reference_index):
    """Right-hand angle from fixed to floating outward normals around the fixed face normal."""
    fixed, moving = components
    left, right = _plane_normal(fixed, indices[0]), _plane_normal(moving, indices[1])
    axis = _plane_normal(fixed, reference_index)
    cross = [left[(i + 1) % 3] * right[(i + 2) % 3] - left[(i + 2) % 3] * right[(i + 1) % 3]
             for i in range(3)]
    return math.degrees(math.atan2(_dot(axis, cross), _dot(left, right))), max(abs(_dot(axis, n)) for n in (left, right))
