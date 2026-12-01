"""Public Windows CLI acceptance of the fixed circular pattern and native roundtrip."""

import argparse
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


def verify_holes(faces, expected):
    centers = []
    for face in faces:
        if face["surface_kind"] == "cylinder":
            cylinder = face["surface_geometry"]["cylinder"]
            x, y, _ = cylinder["axis_point_mm"]
            centers.append((x, y))
            base.near(cylinder["radius_mm"], 2, "hole radius changed")
            base.near(abs(cylinder["axis_direction"][2]), 1, "hole axis tilted")
            base.near(face["area_mm2"], 16 * math.pi, "hole wall area changed")
    base.require(len(centers) == len(expected), "unexpected number of seed and pattern holes")
    for (x, y), (expected_x, expected_y) in zip(sorted(centers), expected):
        base.near(x, expected_x, "hole X changed")
        base.near(y, expected_y, "hole Y changed")


class CircularSmoke(linear["PatternSmoke"]):
    operation = "circular-pattern"
    pattern_type = "CirPattern"
    seed_xy = (-19, -12)
    pitch_option = "--pitch-deg"
    pitch_key = "pitch_deg"
    pitch = 30
    total_instances = 3
    negative_pairs = ((30, 2), (45, 3), (37, 2), (34, 3), (45, 4))
    replay_create = True
    expected_centers = (
        (-27.0980762113533, -3.97372055837117),
        (-21.9737205583712, -6.90192378864668),
        (-19, -12),
    )
    axis_match_key = "axis_matches"
    find_axis = staticmethod(axis_edge)
    def check_holes(self, faces):
        verify_holes(faces, self.expected_centers)


class Circular45Smoke(CircularSmoke):
    pitch = 45
    total_instances = 2
    expected_centers = ((-30 + 4 * math.sqrt(2), -15 + 7 * math.sqrt(2)), (-19, -12))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--fixture", default="30x3", choices=("30x3", "45x2"))
    options, remaining = parser.parse_known_args()
    linear["main"](Circular45Smoke if options.fixture == "45x2" else CircularSmoke, remaining)
