"""Geometric planning only. Callers must separately establish relation ownership."""

import math

from .polygon_geometry import TOLERANCE_MM as TOL, _cross, _point_segment_distance


def _number(value):
    if type(value) not in (float, int) or not -1e6 <= value <= 1e6:
        raise ValueError("expected bounded millimeter coordinate")
    return float(value)


def _xy(point):
    if abs(_number(point["z"])) > TOL:
        raise ValueError("expected sketch-local XY coordinates")
    return _number(point["x"]), _number(point["y"])


def _distance(point, a, b):
    return math.dist(point, a) if a == b else _point_segment_distance(point, a, b)


def _clearance(a, b, edge):
    if edge["kind"] == "line":
        c, d = _xy(edge["start_mm"]), _xy(edge["end_mm"])
        if math.dist(c, d) <= 2*TOL:
            raise ValueError("degenerate profile line")
        if (_cross(a, b, c) * _cross(a, b, d) < 0
                and _cross(c, d, a) * _cross(c, d, b) < 0):
            return 0.
        return min(_distance(a, c, d), _distance(b, c, d),
                   _distance(c, a, b), _distance(d, a, b))
    if edge["kind"] != "arc" or edge["complete_circle"] is not False:
        raise ValueError("unsupported boundary")
    center = _xy(edge["center_mm"])
    radius = _number(edge["radius_mm"])
    if radius <= TOL:
        raise ValueError("degenerate profile arc")
    # The range of distances along the path is continuous. Conservatively
    # include the entire supporting circle, even beyond the trimmed arc.
    nearest = _distance(center, a, b)
    farthest = max(math.dist(center, a), math.dist(center, b))
    return max(0., nearest - radius, radius - farthest)


def pitch_frames(rows, *, from_xy, to_xy):
    """Predict anchor/upper-left/lower-right/upper-right before, after X and after Y.

    Requires a complete, validated planar profile snapshot. This checks the
    intended path, not the trajectory of an unconstrained native solver.
    """
    circles, edges = [], []
    for row in rows:
        g = row["geometry"]
        if g["kind"] == "arc" and g["complete_circle"] is True:
            circles.append((_xy(g["center_mm"]), _number(g["radius_mm"])))
        else:
            edges.append(g)
    if len(circles) != 4 or not edges:
        raise ValueError("expected a bounded four-circle profile")
    radii = [r for _, r in circles]
    radius = max(radii)
    if min(radii) <= TOL or radius - min(radii) > TOL:
        raise ValueError("expected equal positive radii")
    x = min(p[0] for p, _ in circles)
    y = min(p[1] for p, _ in circles)
    dx, dy = map(_number, from_xy)
    width, height = (dx, dy) if to_xy is None else map(_number, to_xy)
    if min(dx, dy, width, height) <= 2*radius + 2*TOL:
        raise ValueError("insufficient hole spacing")
    if to_xy is not None and max(abs(width-dx), abs(height-dy)) <= TOL:
        raise ValueError("no pitch change")
    frames = [((x, y), (x, y+h), (x+w, y), (x+w, y+h))
              for w, h in ((dx, dy), (width, dy), (width, height))]
    if any(sum(math.dist(p, q) <= TOL for q, _ in circles) != 1 for p in frames[0]):
        raise ValueError("initial centers do not match pitch")
    for before, after in zip(frames, frames[1:]):
        for a, b in zip(before, after):
            if any(_clearance(a, b, edge) <= radius + 2*TOL for edge in edges):
                raise ValueError("hole path touches profile")
    return frames


def axes(values):
    """Reject approximate no-ops, including a tiny edit hidden by a larger one."""
    result = []
    for axis in ("x", "y"):
        old = _number(values["from_" + axis + "_mm"])
        new = _number(values["pitch_" + axis + "_mm"])
        if not 0.01 <= min(old, new) <= max(old, new) <= 10000:
            raise ValueError("pitch outside supported range")
        if old != new:
            if abs(old - new) <= TOL:
                raise ValueError("ambiguous pitch change")
            result.append(axis)
    if not result:
        raise ValueError("no pitch change")
    return result


def validate_receipt(result):
    attempted, completed = result["attempted_axes"], result["completed_axes"]
    if (result["may_have_changed"] != bool(attempted) or attempted not in ([], ["x"], ["y"], ["x", "y"])
            or completed != attempted[:len(completed)] or len(attempted) - len(completed) > 1):
        raise ValueError("inconsistent pitch progress")
    if result["ok"]:
        if (completed != axes(result) or attempted != completed or result["cleanup_errors"]
                or len(set(result["drivers"])) != 2 or not all(s.strip() for s in result["drivers"])
                or not result["configuration"].strip() or result["document"]["type"] != 1
                or not result["document"]["active"]):
            raise ValueError("incomplete pitch edit")
        _verify_centers(result)


def validate_initial_pitch(values):
    if not all(0.01 <= _number(values[key]) <= 10000 for key in ("pitch_x_mm", "pitch_y_mm")):
        raise ValueError("expected current pitch in millimeters")


def validate_creation(result):
    align, dims = result["added_alignments"], result["added_dimensions"]
    if (dims and align != 4) or ((align or dims) and not result["may_have_changed"]):
        raise ValueError("inconsistent pitch creation progress")
    if result["ok"]:
        validate_initial_pitch(result)
        if (dims != 4 or result["cleanup_errors"] or not result["configuration"].strip()
                or len(set(result["drivers"])) != 2 or not all(s.strip() for s in result["drivers"])
                or result["document"]["type"] != 1 or not result["document"]["active"]):
            raise ValueError("incomplete pitch creation")
        _verify_centers(result)


def _verify_centers(result):
    x, y = result["centers_mm"][0]
    w, h = result["pitch_x_mm"], result["pitch_y_mm"]
    if (min(x, y) <= 0 or min(w, h) <= result["diameter_mm"] + 2*TOL
            or any(math.dist(p, q) > TOL for p, q in zip(result["centers_mm"],
                 ((x, y), (x, y+h), (x+w, y), (x+w, y+h))))):
        raise ValueError("wrong pitch geometry")


GRID_ROLES = ("width", "center_x", "height", "center_y", "diameter")


def grid_steps(values):
    """Shrink before moving, enlarge only after both axes have settled."""
    steps = []
    for axis, role in (("x", "width"), ("y", "height"), ("diameter", "diameter")):
        before = _number(values["from_" + axis + "_mm"])
        after = _number(values["diameter_mm" if axis == "diameter" else "pitch_" + axis + "_mm"])
        if not 0.01 <= min(before, after) <= max(before, after) <= 10000:
            raise ValueError("grid dimension outside supported range")
        if before == after:
            continue
        if abs(after-before) <= (TOL if axis == "diameter" else 2*TOL):
            raise ValueError("ambiguous grid change")
        if axis == "diameter":
            steps.insert(0 if after < before else len(steps), role)
        else:
            steps.extend((role, "center_" + axis))
    if not steps:
        raise ValueError("no grid change")
    return steps


def grid_plan(rows, values):
    """All intended intermediate states, including temporary center offsets."""
    rows = list(rows)
    w, h, d = (values["from_" + key + "_mm"] for key in ("x", "y", "diameter"))
    steps = grid_steps(values)
    frame = pitch_frames(rows, from_xy=(w, h), to_xy=None)[0]
    x, y = frame[0]
    cx, cy = x + w/2, y + h/2
    edges = []
    for row in rows:
        g = row["geometry"]
        if g.get("complete_circle"):
            if abs(2*g["radius_mm"] - d) > TOL:
                raise ValueError("unexpected initial grid diameter")
        else:
            edges.append(g)
    plan = []
    for role in steps:
        before, old = frame, d
        if role == "width":
            target = w = values["pitch_x_mm"]
        elif role == "height":
            target = h = values["pitch_y_mm"]
        elif role == "center_x":
            target = x = cx - w/2
        elif role == "center_y":
            target = y = cy - h/2
        else:
            target = d = values["diameter_mm"]
        if min(x, y) <= TOL or min(w, h) <= d + 2*TOL:
            raise ValueError("grid leaves positive quadrant or holes touch")
        frame = ((x, y), (x, y+h), (x+w, y), (x+w, y+h))
        for a, b in zip(before, frame):
            if any(_clearance(a, b, edge) <= max(old, d)/2 + 3*TOL for edge in edges):
                raise ValueError("intermediate grid path touches profile")
        plan.append((role, target, frame, d))
    return plan


def validate_grid(result):
    steps = grid_steps(result)
    attempted, done = result["attempted_steps"], result["completed_steps"]
    if (result["may_have_changed"] != bool(attempted) or attempted != steps[:len(attempted)]
            or done != attempted[:len(done)] or len(attempted)-len(done) > 1):
        raise ValueError("inconsistent grid progress")
    if result["ok"]:
        if (abs(result["measured_diameter_mm"] - result["diameter_mm"]) > TOL
                or done != steps or result["cleanup_errors"] or not result["configuration"].strip()
                or result["document"]["type"] != 1 or not result["document"]["active"]
                or any(not name.strip() for name in result["drivers"])):
            raise ValueError("incomplete grid edit")
        _verify_centers(result)
        a, _, _, b = result["centers_mm"]
        if math.dist([(u+v)/2 for u, v in zip(a, b)], result["original_center_mm"]) > TOL:
            raise ValueError("grid center changed")
