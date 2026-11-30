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
