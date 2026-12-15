"""Fixed S14 sample checks shared by the Windows collector and offline replay."""
import math

from .sweep_cut import AFTER_VOLUME, BASE_VOLUME, REMOVED_VOLUME, near, number, verify_volume

DESIGN_RADIAL_MM = 0.003
FIT_MM = 0.0001
VOLUME_MM3 = 0.25
AREA_FRACTION = 0.0005
CIRCUMFERENCE = 6 * math.pi
OPENING_AREA = 9 * math.pi


def analyze_outlet(edge):
    """Separate center displacement from sampled radial errors on the X=30 port."""
    samples = edge["samples"]
    if len(samples) != 129 or type(edge["is_circle"]) is not bool:
        raise ValueError("expected the full outlet census")
    points = []
    for sample in samples:
        x, y, z = sample["xyz_mm"]
        if not all(type(v) in (int, float) and math.isfinite(v) for v in (x, y, z)):
            raise ValueError("invalid point")
        if abs(x - 30) > 1e-6 or not 1 < math.hypot(y - 50, z) < 5:
            raise ValueError("point outside the outlet neighborhood")
        points.append((y - 50, z))
    if math.dist(points[0], points.pop()) > 1e-6:
        raise ValueError("open sample loop")
    angles = [math.atan2(z, y) for y, z in points]
    turns = [math.remainder(b - a, math.tau)
             for a, b in zip(angles, angles[1:] + angles[:1])]
    if (not all(0 < abs(step) < math.pi / 8 for step in turns)
            or not math.isclose(abs(math.fsum(turns)), math.tau)
            or any(step * turns[0] <= 0 for step in turns)):
        raise ValueError("expected one complete ordered circuit")

    # Solve the centered least squares system for y²+z² = 2ay+2bz+c.
    def mean(values):
        return math.fsum(values) / len(values)

    def centered(values):
        avg = mean(values)
        return [v - avg for v in values]

    def dot(u, v):
        return math.fsum(i * j for i, j in zip(u, v))

    ys, zs = zip(*points)
    squares = [y*y + z*z for y, z in points]
    u, v, w = map(centered, (ys, zs, squares))
    uu, uv, vv, uw, vw = dot(u, u), dot(u, v), dot(v, v), dot(u, w), dot(v, w)
    det = uu * vv - uv * uv
    if det <= 1e-12 * uu * vv:
        raise ValueError("degenerate circle fit")
    a = (uw * vv - vw * uv) / (2 * det)
    b = (vw * uu - uw * uv) / (2 * det)
    radius = math.sqrt(mean(squares) - 2*a*mean(ys) - 2*b*mean(zs) + a*a + b*b)
    return dict(samples=len(points), native_circle=edge["is_circle"],
                center_offset_yz_mm=[a, b], fitted_radius_mm=radius,
                design_peak_mm=max(abs(math.sqrt(q) - 3) for q in squares),
                residual_peak_mm=max(abs(math.hypot(y-a, z-b) - radius) for y, z in points),
                native_acceptance=False)


def _check(ok, label):
    if not ok:
        raise ValueError(label)


def _numbers(row, count):
    _check(isinstance(row, (list, tuple)) and len(row) == count, "wrong vector shape")
    return tuple(number(x) for x in row)


def _integer(value, expected):
    return type(value) is int and value == expected


def _volume(mass, selected_count, *, modified=True):
    _check(_integer(mass["accuracy_requested"], 2) and _integer(mass["status"], 0)
           and mass["use_selected"] is False and _integer(mass["selection_after"], selected_count),
           "expected whole-document mass at accuracy 2")
    state = mass["after"]
    _check(mass["units"] == "documented metric; volume m3"
           and state["editing"] is False and state["foreground_present"] is True
           and state["modified"] is modified and type(state["update_stamp"]) is int
           and isinstance(state["configuration"], str) and state["configuration"],
           "unexpected document or unit")
    raw = _numbers(mass["raw"], 13)
    volume = raw[3] * 1e9
    _check(raw[12] == number(mass["reported_accuracy"]) == 2
           and raw[3] == number(mass["volume_m3"]) and volume == number(mass["volume_mm3"]),
           "inconsistent mass reading")
    return volume


def _rings(rings):
    _check(len(rings) == 2, "need analytic entry and tangent rings")
    locations = set()
    for ring in rings:
        x, y, z, nx, ny, nz, radius = _numbers(ring["params"], 7)
        _check(near(x*1000, 0) and near(z*1000, 0) and near(radius*1000, 3)
               and near(nx, 0) and near(abs(ny), 1) and near(nz, 0)
               and near(number(ring["high"]) - number(ring["low"]), math.tau)
               and near(number(ring["length"]) * 1000, CIRCUMFERENCE), "wrong analytic ring")
        locations.update(h for h in (0, 20) if near(y*1000, h))
    _check(locations == {0, 20}, "wrong ring locations")


def _port(port, outlet):
    flags = port["outer_flags"]
    _check(len(flags) == 2 and all(type(f) is bool for f in flags)
           and flags.count(True) == 1 and len(port["edges"]) == 1, "expected one opening")
    edge = port["edges"][0]
    _check(_integer(edge["kind"], 3004 if outlet else 3002) and edge["is_line"] is False
           and edge["is_circle"] is (not outlet) and type(edge["sense"]) is bool,
           "unexpected native edge type")
    a, b = _numbers(edge["edge_range"], 2)
    lo, hi = _numbers(edge["curve_range"], 2)
    _check(lo < hi and (lo, hi) == ((a, b) if edge["sense"] else (-b, -a)),
           "inconsistent trim interval")
    _check(near(edge["length_mm"], CIRCUMFERENCE, math.tau * FIT_MM if outlet else 1e-6),
           "wrong perimeter")
    samples = edge["samples"]
    _check(len(samples) == 129, "incomplete sample")
    points = []
    for i, sample in enumerate(samples):
        status = sample["packed_status"]
        expected = hi if i == 128 else lo + (hi-lo)*(i/128)
        _check(len(status) == 2 and _integer(status[0], 1)
               and type(status[1]) is int and number(sample["u"]) == expected, "invalid evaluation")
        x, y, z = _numbers(sample["xyz_mm"], 3)
        points.append((x, y, z))
        if outlet:
            _check(near(x, 30) and near(math.hypot(y-50, z), 3, DESIGN_RADIAL_MM),
                   "outlet design radius or plane")
        else:
            _check(near(y, 0) and near(math.hypot(x, z), 3), "entry radius or plane")
    for key, point in (("start_mm", points[0]), ("end_mm", points[-1])):
        _check(math.dist(_numbers(edge[key], 3), point) <= 1e-6, "native endpoint mismatch")
    if not outlet:
        # An analytic R3 circle's angle increments must match the parameter grid.
        _check(near(hi-lo, math.tau) and math.dist(points[0], points[-1]) <= 1e-6,
               "incomplete entry")
        angles = [math.atan2(z, x) for x, _, z in points]
        turns = [math.remainder(v-u, math.tau) for u, v in zip(angles, angles[1:])]
        _check(near(abs(math.fsum(turns)), math.tau)
               and all(near(abs(t), math.tau/128) for t in turns), "entry order")
        return
    stats = analyze_outlet(edge)
    _check(math.hypot(*stats["center_offset_yz_mm"]) <= DESIGN_RADIAL_MM
           and near(stats["fitted_radius_mm"], 3, FIT_MM)
           and stats["residual_peak_mm"] <= FIT_MM, "outlet center, size or form")
    return stats


def _faces(faces):
    # outward normal -> signed plane offset, uncut area and opening role
    planes = {(1, 0, 0): (30, 1200, "exit"), (-1, 0, 0): (10, 1200, None),
              (0, -1, 0): (0, 800, "entry"), (0, 1, 0): (60, 800, None),
              (0, 0, -1): (10, 2400, None), (0, 0, 1): (10, 2400, None)}
    walls = {True: CIRCUMFERENCE * 20, False: CIRCUMFERENCE * 15 * math.pi}
    errors = {}
    for face in faces:
        area = number(face["area_mm2"])
        cyl = face["cylinder"]
        _check(type(face["plane"]) is bool and type(cyl) is bool, "face class missing")
        if not face["plane"]:
            _check(cyl in walls and "role" not in face, "unexpected wall")
            ideal = walls.pop(cyl)
            _check(near(area, ideal, AREA_FRACTION * ideal if not cyl else 1e-6), "wall area")
            errors["straight" if cyl else "bend"] = area - ideal
            continue
        frame = face["frame"]
        normal = _numbers(frame["outward_normal"], 3)
        keys = [k for k in planes if math.dist(normal, k) <= 1e-9]
        _check(not cyl and len(keys) == 1, "unexpected plane")
        key = keys[0]
        offset, full, role = planes.pop(key)
        position = _numbers(frame["point_mm"], 3)
        surface = _numbers(frame["surface_normal"], 3)
        _check(min(math.dist(surface, key), math.dist(surface, tuple(-x for x in key))) <= 1e-9,
               "inconsistent surface normal")
        _check(near(math.fsum(a*b for a, b in zip(position, key)), offset)
               and face.get("role") == role, "wrong plane or role")
        ideal = full - OPENING_AREA if role else full
        _check(near(area, ideal, OPENING_AREA * AREA_FRACTION if role == "exit" else 1e-6),
               "end face area")
        if role:
            errors[role] = area - ideal
    _check(not planes and not walls, "incomplete surface census")
    return errors


def verify_before(before_mass, *, saved_stock=False):
    return verify_volume(_volume(before_mass, 2, modified=not saved_stock), BASE_VOLUME)


def _evaluate(census, rings, before_mass, after_mass, *, reopened, saved_stock=False):
    # A reopened file cannot provide a pre-cut mass. Never manufacture one.
    after = _volume(after_mass, 0, modified=not reopened)
    _check(near(after, AFTER_VOLUME, VOLUME_MM3), "volume outside budget")
    _check(census["initial"] == census["after"] == after_mass["after"], "observation state changed")
    removal_delta = None
    if not reopened:
        before = verify_before(before_mass, saved_stock=saved_stock)
        _check(near(before-after, REMOVED_VOLUME, VOLUME_MM3), "volume outside budget")
        _check(before_mass["after"]["configuration"] == census["initial"]["configuration"]
               and before_mass["after"]["update_stamp"] < census["initial"]["update_stamp"],
               "observation state changed")
        removal_delta = before-after-REMOVED_VOLUME
    _rings(rings)
    errors = _faces(census["faces"])
    _check(set(census["ports"]) == {"entry", "exit"}, "port census")
    _port(census["ports"]["entry"], False)
    outlet = _port(census["ports"]["exit"], True)
    return dict(sample_within_budget=True, native_acceptance=False, outlet=outlet,
                area_delta_mm2=errors, volume_mm3=after, volume_delta_mm3=after-AFTER_VOLUME,
                removal_delta_mm3=removal_delta)


def evaluate_sample(census, rings, before_mass, after_mass, *, saved_stock=False):
    """Full writer evidence. A missing before record is always a failure."""
    try:
        return _evaluate(census, rings, before_mass, after_mass, reopened=False, saved_stock=saved_stock)
    except (KeyError, TypeError, OverflowError) as exc:
        raise ValueError("incomplete or invalid sample evidence") from exc


def evaluate_reopened(census, rings, after_mass):
    """Geometry of a clean saved part only. The caller must check actual read-only mode."""
    return _evaluate(census, rings, None, after_mass, reopened=True)
