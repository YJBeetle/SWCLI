"""G19 fixed-input binary perpendicular candidate; never an arbitrary sketch editor."""
import math

CREATE = "sketch.perpendicular-lines"
INSPECT = "sketch.perpendicular-lines-inspect"
OPERATIONS = (CREATE, INSPECT)
SEEDS = {"line_a": ((2., 3., 0.), (12., 4., 0.)),
         "line_b": ((22., 13., 0.), (23., 24., 0.))}
KIND = 8
TOL_MM = 1e-6
COS_TOL = 1e-8
MAX_MOVE_MM = 5.
FILTERS = {"swAll": 0, "swDangling": 1, "swOverDefining": 2, "swExternal": 3}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def points_valid(points):
    require(len(points) == 2 and all(len(p) == 3 for p in points), "expected two 3D endpoints")
    require(all(type(x) in (int, float) and math.isfinite(x) and abs(x) <= 1000
                for p in points for x in p), "invalid endpoint coordinate")
    require(all(abs(p[2]) <= TOL_MM for p in points) and math.dist(*points) > TOL_MM,
            "nonplanar or degenerate line")


def points_match(first, second, tolerance=TOL_MM):
    return any(all(math.dist(a, b) <= tolerance for a, b in zip(first, order))
               for order in (second, second[::-1]))


def classify(points, *, solved):
    points_valid(points)
    roles = [role for role, seed in SEEDS.items()
             if points_match(points, seed, MAX_MOVE_MM if solved else TOL_MM)]
    require(len(roles) == 1, "line outside unique fixed-seed envelope")
    return roles[0]


def residual(lines):
    for points in lines:
        points_valid(points)
    require(len(lines) == 2, "expected exactly two lines")
    vectors = [[b - a for a, b in zip(*points)] for points in lines]
    lengths = [math.hypot(*v) for v in vectors]
    return abs(math.fsum((a / lengths[0]) * (b / lengths[1]) for a, b in zip(*vectors)))


def check_result(name, result):
    """Cross-field checks in addition to JSON schema; geometry alone is insufficient."""
    lines = []
    for role in SEEDS:
        points = [[result[role][key][axis] for axis in "xyz"] for key in ("start_mm", "end_mm")]
        require(classify(points, solved=True) == role, "wrong fixed-seed line role")
        lines.append(points)
    value = residual(lines)
    require(value <= COS_TOL and type(result["perpendicular_residual"]) in (int, float)
            and math.isfinite(result["perpendicular_residual"])
            and abs(result["perpendicular_residual"] - value) <= 1e-12,
            "unsolved or inconsistent perpendicular residual")
    writing = name == CREATE
    doc = result["document"]
    require(result["modification_may_have_happened"] is writing and not result.get("warnings")
            and not result.get("cleanup_errors") and doc["type"] == 1 and doc["active"] is True
            and doc.get("document_id") and type(result["update_stamp"]) is int
            and doc["update_stamp"] == result["update_stamp"]
            and (not writing or (doc["path"] == "" and doc["modified"] is True)),
            "inconsistent perpendicular document or mutation")
    require(result["native_verified"] is False and result["full_acceptance_eligible"] is False,
            "runtime observation is not native acceptance certification")
