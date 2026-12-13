"""Driving dimension on the horizontal segment of the generated two-line sketch."""
import math

from . import line_constraints


CREATE = "sketch.line-length"
INSPECT = "sketch.line-length-inspect"
LENGTH_MM = 11.
INITIAL_MM = math.sqrt(101)
_END = line_constraints.SOLVED["horizontal"][1]
SOLVED = {
    "horizontal": ((_END[0] - LENGTH_MM, 3., 0.), _END),
    "vertical": line_constraints.SOLVED["vertical"],
}


def check_length(result):
    if result["driving"] is not True:
        raise ValueError("expected a driving horizontal dimension")
    for key, target in (("length_mm", LENGTH_MM), ("initial_length_mm", INITIAL_MM)):
        if key == "initial_length_mm" and key not in result:
            continue
        value = result[key]
        if (type(value) not in (int, float) or not math.isfinite(value)
                or abs(value - target) > line_constraints.TOL):
            raise ValueError(f"unexpected {key}")
    for role, expected in SOLVED.items():
        for key, point in zip(("start_mm", "end_mm"), expected):
            values = [result[role][key][axis] for axis in "xyz"]
            if (any(type(x) not in (int, float) or not math.isfinite(x) for x in values)
                    or math.dist(values, point) > line_constraints.TOL):
                raise ValueError(f"{role} line differs from the dimensioned endpoints")
