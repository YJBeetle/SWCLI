"""Scope and geometry proof for the front-plane through-hole operation."""

from __future__ import annotations

import math

CREATE = "sketch.dimension-circle-position"
MOVE = "dimension.set-circle-position"
DISCOVER = "dimension.discover-circle-position"
OPERATIONS = (CREATE, MOVE, DISCOVER)
ROLES = ("diameter", "center_x", "center_y")


def matches(actual, expected):
    return type(actual) in (float, int) and math.isclose(actual, expected, rel_tol=0, abs_tol=1e-6)


def verify_geometry(geometry, metrics, *, cut):
    x, y = geometry["center_x"], geometry["center_y"]
    if (not matches(geometry["diameter"], 6) or not 2e-6 < x < 17 - 1e-6
            or not 2e-6 < y < 12 - 1e-6 or not cut and not (matches(x, 4) and matches(y, 5))):
        raise ValueError("expected an interior positive-quadrant Ø6 hole, initially at (4,5) mm")
    removed = 9 * math.pi if cut else 0
    section = 1200 - removed
    ratio = -removed / section
    if type(metrics["solid_body_count"]) is not int or metrics["solid_body_count"] != 1:
        raise ValueError("expected one solid")
    for key, target in (("volume_mm3", section * 10),
                        ("surface_area_mm2", 2 * section + 1400 + (60 * math.pi if cut else 0))):
        if not math.isclose(metrics[key], target, rel_tol=1e-7, abs_tol=1e-5):
            raise ValueError("expected a centered 40×30×10 mm plate: " + key)
    for axis, target in (("x", ratio * x), ("y", ratio * y), ("z", 5)):
        if not math.isclose(metrics["centroid_mm"][axis], target, rel_tol=0, abs_tol=1e-5):
            raise ValueError("unexpected solid centroid on " + axis)


def verify_success(action, result):
    geometry = result["geometry_mm"]
    verify_geometry(geometry, result["metrics"], cut=action != CREATE)
    doc = result["document"]
    if (doc["type"] != 1 or not doc["active"] or doc["update_stamp"] != result["update_stamp"]
            or (action == DISCOVER and (not doc["path"] or doc["modified"]))
            or (action != DISCOVER and doc["path"] != "")):
        raise ValueError("part identity, access or stamp changed")
    for role in ROLES:
        dimension = result["dimensions"][role]
        if (dimension["configuration"] != result["configuration"]
                or not matches(dimension["value"], geometry[role])
                or (action != DISCOVER and dimension["read_only"])):
            raise ValueError("dimension and circle disagree: " + role)
    if action == MOVE:
        changed = "center_" + result["axis"]
        before = result["before_mm"]
        if (matches(before[changed], result["value_mm"])
                or not matches(geometry[changed], result["value_mm"])
                or any(not matches(before[k], geometry[k]) for k in ROLES if k != changed)):
            raise ValueError("expected exactly one axis to change")
