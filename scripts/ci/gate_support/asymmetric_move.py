"""Signed rotation witness for a generated plate with one eccentric bore."""
import math

from swcli.hosts.windows_assembly_mates import read
from swcli.hosts.windows_assembly_target_observation import require
from swcli.hosts.windows_cuts import cut_extrude_sketch_windows_with_handle
from swcli.hosts.windows_dimensions import _variant
from swcli.hosts.windows_entity_geometry import _numbers
from swcli.hosts.windows_features import extrude_sketch_windows_with_handle
from swcli.hosts.windows_sketches import (
    create_circle_sketch_windows_with_handle, create_rectangle_sketch_windows_with_handle,
)


def build_plate(app, part, call, case):
    def build(label, create, **options):
        result, feature = call(label, lambda: create(app=app, document=part, **options))
        case[label] = result
        require(result["ok"] is True and feature is not None and not result.get("warnings"),
                "plate fixture failed: " + label)
        return feature

    outline = build("rectangle", create_rectangle_sketch_windows_with_handle,
                    plane="front", width_mm=40, height_mm=30)
    build("boss", extrude_sketch_windows_with_handle, sketch_feature=outline, depth_mm=10)
    circle = build("bore", create_circle_sketch_windows_with_handle,
                   plane="front", radius_mm=3, center_x_mm=4, center_y_mm=5)
    build("cut", cut_extrude_sketch_windows_with_handle, sketch_feature=circle, end_condition="through-all")
    require(read(part, "EditRebuild3") is True, "plate rebuild failed")


def _match(actual, goal, label):
    require(all(abs(x-y) <= 1e-10 for x, y in zip(_numbers(actual, len(goal), label), goal)), label)


def measure_bore(part):
    body, = read(part, "GetBodies2", 0, False)
    surfaces = [read(face, "GetSurface") for face in read(body, "GetFaces")]
    require(len(surfaces) == 7 and sum(read(s, "IsPlane") is True for s in surfaces) == 6,
            "unexpected plate faces")
    bore, = [s for s in surfaces if read(s, "IsCylinder") is True]
    axis = _numbers(read(bore, "CylinderParams"), 7, "bore")
    # Native cylinder origins may slide along Z or have the reverse direction.
    _match([*axis[:2], *axis[3:5], abs(axis[5]), axis[6]], [.004, .005, 0, 0, 1, .003],
           "unexpected bore axis or radius")
    mass = _numbers(read(body, "GetMassProperties", 1.0), 12, "plate properties")
    hole = math.pi * .003**2
    area = .040 * .030 - hole
    _match(mass[:4], [-.004*hole/area, -.005*hole/area, .005, area*.010], "plate centroid or volume")
    return dict(cylinder_m=axis, centroid_m=mass[:3], volume_m3=mass[3])


def witness(utility, part, pair, turned):
    # _free_pair has already bound both instances to this exact source/configuration.
    geometry = measure_bore(part)
    local = (*geometry["cylinder_m"][:2], geometry["centroid_m"][2])
    worlds = []
    for index, item in enumerate(pair):
        matrix = read(item.native, "Transform2")
        point = read(utility, "CreatePoint", _variant("double-array", local))
        projected = read(point, "MultiplyTransform", matrix)
        actual = _numbers(read(projected, "ArrayData"), 3, "world bore")
        # Independent of _propose: both origins stay put, only (4,5) -> (-5,4) mm.
        goal = ([.004, .005, 0.] if index == 0 else
                [.035, -.008, .030] if turned else [.044, -.007, .030])
        _match(actual, goal, "signed bore position")
        worlds.append(actual)
    return dict(geometry, world_bores_m=worlds)
