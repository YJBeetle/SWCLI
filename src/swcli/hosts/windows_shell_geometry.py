"""Geometry checks for the fixed inward box shell calibration."""

import math

THICKNESS_MM = 2
INPUT_VOLUME_MM3 = 12000
SHELL_VOLUME_MM3 = 4512
OPENING_FACE = (2, 1, 10, 1200)
BOX_FACES = (
    (0, -1, -20, 300), (0, 1, 20, 300),
    (1, -1, -15, 400), (1, 1, 15, 400),
    (2, -1, 0, 1200), OPENING_FACE,
)
SHELL_FACES = BOX_FACES[:-1] + (
    (0, 1, -18, 208), (0, -1, 18, 208),
    (1, 1, -13, 288), (1, -1, 13, 288),
    (2, 1, 2, 936), (2, 1, 10, 264),
)


def matches_face(row, expected):
    if row["surface_kind"] != "plane":
        return False
    axis, sign, position, area = expected
    plane = row["surface_geometry"]["plane"]
    return (
        all(math.isclose(value, sign if index == axis else 0, rel_tol=0, abs_tol=1e-8)
            for index, value in enumerate(plane["outward_normal"]))
        and math.isclose(plane["point_mm"][axis], position, rel_tol=0, abs_tol=1e-5)
        and math.isclose(row["area_mm2"], area, rel_tol=0, abs_tol=1e-4)
    )


def matches_faces(rows, expected):
    return len(rows) == len(expected) and all(
        sum(matches_face(row, face) for row in rows) == 1 for face in expected
    )
