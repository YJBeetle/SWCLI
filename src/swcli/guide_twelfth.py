"""Pure checks for the fixed quartic-to-degree-12 ring and its bulge edit. No host dispatch."""
import math


BEFORE = ('2.7+"bulge"*t*(1-t)*(1-t*(1-t))', '30*t', '0*t')
AFTER = ('2.7+"bulge"*t*(1-t)*(1-0.03*(4*t*(1-t))^5)', '30*t', '0*t')
END_M = 1e-9
INTERIOR_M = 5e-7


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _number(x):
    return type(x) in (float, int) and math.isfinite(x)


def _point(p):
    _require(isinstance(p, (list, tuple)) and len(p) == 3 and all(map(_number, p)),
             "expected finite native XYZ")
    return list(p)


def _segment(ids):
    return isinstance(ids, list) and len(ids) == 2 and all(type(i) is int for i in ids)


def matches_plan(data):
    """Match operation parameters only, without document/lease context."""
    return (isinstance(data, dict) and set(data) == {"configuration", "sketch", "segment_id", "expected_xyz", "xyz"}
            and all(isinstance(data[k], str) and data[k].strip() for k in ("configuration", "sketch"))
            and _segment(data["segment_id"]) and data["expected_xyz"] == list(BEFORE) and data["xyz"] == list(AFTER))


def point_m(t, *, edited, bulge=2):
    """Expanded formulas independent of the user-visible expression strings."""
    _require(type(edited) is bool and _number(t) and 0 <= t <= 1, "invalid guide parameter")
    _require(bulge == 2 or (edited and bulge == 1.5), "invalid guide amplitude")
    if edited:
        power = math.fsum((-1)**k * math.comb(6, k) * t**(6+k) for k in range(7))
        x = 2.7 + bulge*(t - t*t - 30.72*power)
    else:
        x = 2.7 + 2*(t - 2*t*t + 2*t**3 - t**4)
    return [x/1000, .03*t, 0.]


def _check_point(p, edited, bulge, endpoint=None):
    # Fitted endpoint Y may be slightly outside [0, .03]. Test it against
    # the known section rather than clamping t recovered from an interior Y.
    t = endpoint if endpoint is not None else p[1] / .03
    limit = END_M if endpoint is not None or not edited else INTERIOR_M
    _require(math.dist(p, point_m(t, edited=edited, bulge=bulge)) <= limit, "guide profile differs")
    return t


def verify_curve(curve, equations, segment_id, *, edited, bulge=2):
    """Validate one diagnostic equation curve and its complete equation table."""
    _require(type(edited) is bool and isinstance(equations, list) and len(equations) == 1,
             "expected one ring equation")
    row = equations[0]
    literals = ('"bulge"= 2',) if bulge == 2 else ('"bulge" = 1.5', '"bulge"= 1.5')
    _require(row["global_variable"] is True and row["expression"] in literals
             and _number(row["value"]) and row["value"] == bulge and type(row["index"]) is int and row["index"] == 0
             and type(row["configuration_option"]) is int and row["configuration_option"] == 2,
             "expected original all-configuration bulge literal")
    _require(_segment(segment_id) and _segment(curve["segment_id"]) and curve["segment_id"] == segment_id
             and curve["xyz"] == list(AFTER if edited else BEFORE), "wrong guide segment or expression")
    _require(curve["angle_range"] is False and _point(curve["rotation_and_offsets"]) == [0., 0., 0.]
             and curve["parameter_range"] == [0., 1.] and all(map(_number, curve["parameter_range"]))
             and len(curve["locked"]) == 2 and all(v is False for v in curve["locked"])
             and _number(curve["length_m"]) and curve["length_m"] > 0, "unsupported guide state")
    start, end = curve["endpoints_m"]
    _check_point(_point(start), edited, bulge, 0.)
    _check_point(_point(end), edited, bulge, 1.)
    a, b, c = (_check_point(_point(p), edited, bulge) for p in curve["domain_quartiles_m"])
    _require(0 < a < b < c < 1, "invalid native guide quartiles")


def verify_transition(before, after, equations_before, equations_after, segment_id):
    verify_curve(before, equations_before, segment_id, edited=False)
    verify_curve(after, equations_after, segment_id, edited=True)
    _require(equations_before == equations_after and before["length_m"] < after["length_m"]
             and all(math.dist(a, b) <= END_M for a, b in zip(before["endpoints_m"], after["endpoints_m"])),
             "guide variable, length or endpoint mismatch")


def sample_native(evaluate, lo, hi, *, edited, bulge=2):
    """Invert Y on the current native domain. evaluate(u, 0) returns XYZ first."""
    _require(type(edited) is bool and _number(lo) and _number(hi) and lo < hi and math.isfinite(hi-lo),
             "invalid native guide domain")

    def at(u, endpoint=None):
        p = _point(evaluate(u, 0)[:3])
        return _check_point(p, edited, bulge, endpoint), p

    first, last = at(lo, 0.), at(hi, 1.)
    n = 8 if edited else 4
    rows = []
    for i in range(n+1):
        target = i/n
        a, b, left, right = lo, hi, first, last
        for _ in range(54):
            if min(abs(left[0]-target), abs(right[0]-target)) <= 1e-10:
                break
            u = a + (b-a)/2
            mid = at(u)
            _require(left[0] < mid[0] < right[0], "non-increasing guide sample")
            if mid[0] < target:
                a, left = u, mid
            else:
                b, right = u, mid
        u, (t, p) = min(((a, left), (b, right)), key=lambda pair: abs(pair[1][0]-target))
        limit = INTERIOR_M if edited and 0 < i < n else END_M
        _require(abs(t-target) <= 1e-10 and math.dist(p, point_m(target, edited=edited, bulge=bulge)) <= limit,
                 "missing guide station")
        rows.append(dict(target=target, u=u, t=t, point_m=p))
    return rows
