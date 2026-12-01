"""Public Windows CLI acceptance of the fixed circular pattern and native roundtrip."""

import math
from pathlib import Path
from runpy import run_path

linear = run_path(str(Path(__file__).with_name("verify-linear-pattern.py")))
base = linear["base"]


def axis_edge(rows):
    expected = (-30, -15, 0, -30, -15, 10)
    matches = []
    for row in rows:
        if row["curve_kind"] == "line":
            data = row["parameter_data"]
            start, end = sorted((data["start_point_mm"], data["end_point_mm"]))
            if all(abs(value - target) <= 1e-5 for value, target in zip((*start, *end), expected)):
                matches.append(row["entity_id"])
    base.require(len(matches) == 1, "expected exactly one axis edge")
    return matches[0]


def verify_holes(faces):
    centers = []
    for face in faces:
        if face["surface_kind"] == "cylinder":
            cylinder = face["surface_geometry"]["cylinder"]
            x, y, _ = cylinder["axis_point_mm"]
            centers.append((x, y))
            base.near(cylinder["radius_mm"], 2, "hole radius changed")
            base.near(abs(cylinder["axis_direction"][2]), 1, "hole axis tilted")
            base.near(face["area_mm2"], 16 * math.pi, "hole wall area changed")
    base.require(len(centers) == 3, "expected the seed hole and two pattern holes")
    for (x, y), (expected_x, expected_y) in zip(sorted(centers), (
        (-27.0980762113533, -3.97372055837117),
        (-21.9737205583712, -6.90192378864668),
        (-19, -12),
    )):
        base.near(x, expected_x, "hole X changed")
        base.near(y, expected_y, "hole Y changed")


class CircularSmoke(linear["PatternSmoke"]):
    operation = "circular-pattern"
    pattern_type = "CirPattern"
    seed_xy = (-19, -12)
    pitch_option = "--pitch-deg"
    pitch_key = "pitch_deg"
    pitch = 30
    axis_match_key = "axis_matches"
    find_axis = staticmethod(axis_edge)
    check_holes = staticmethod(verify_holes)


if __name__ == "__main__":
    linear["main"](CircularSmoke)
