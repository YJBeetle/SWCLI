"""Fixed two-line specimen. Inputs and solved geometry are in front sketch millimetres."""
import math


CREATE = "sketch.line-constraints"
INSPECT = "sketch.line-constraints-inspect"
SEEDS = {"horizontal": ((2., 3., 0.), (12., 4., 0.)),
         "vertical": ((22., 13., 0.), (23., 24., 0.))}
KINDS = {"horizontal": 4, "vertical": 5}
FILTERS = {"swAll": 0, "swDangling": 1, "swOverDefining": 2, "swExternal": 3}
SOLVED = {"horizontal": (SEEDS["horizontal"][0], (2 + math.sqrt(101), 3., 0.)),
          "vertical": (SEEDS["vertical"][0], (22., 13 + math.sqrt(122), 0.))}
TOL = 1e-6


def check_lines(result):
    for role, expected in SOLVED.items():
        for key, point in zip(("start_mm", "end_mm"), expected):
            values = [result[role][key][axis] for axis in "xyz"]
            if (any(type(x) not in (int, float) or not math.isfinite(x) for x in values)
                    or math.dist(values, point) > TOL):
                raise ValueError(f"{role} line differs from the supported solved endpoints")
