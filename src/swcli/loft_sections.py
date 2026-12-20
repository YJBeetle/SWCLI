"""Cross-check native plane intersections against circular sections in profile order."""
import math


MAX_SECTIONS = 8
TOL_MM = 1e-6


def _check(test, error):
    if not test:
        raise ValueError(error)


def _strict_order(values, tolerance=0.0):
    steps = [b - a for a, b in zip(values, values[1:])]
    return all(step > tolerance for step in steps) or all(step < -tolerance for step in steps)


def validate_crossings(profiles, crossings, endpoints_m):
    """Allow native profile order to run either way along the same bounded curve."""
    _check(3 <= len(profiles) <= MAX_SECTIONS and len(set(profiles)) == len(profiles)
           and all(profiles) and [row["profile"] for row in crossings] == profiles,
           "guide intersections do not match native profiles")
    for row in crossings:
        point, center, radius = row["point_mm"], row["center_mm"], row["radius_mm"]
        _check(len(point) == len(center) == 3 and radius > 0 and all(
            type(value) in (int, float) and math.isfinite(value)
            for value in (*point, *center, radius, row["parameter"])), "invalid section geometry")
        _check(abs(point[1] - center[1]) <= TOL_MM and
               abs(math.hypot(point[0] - center[0], point[2] - center[2]) - radius) <= TOL_MM,
               "guide misses circular section")
    _check(_strict_order([r["center_mm"][1] for r in crossings], 2 * TOL_MM)
           and _strict_order([r["parameter"] for r in crossings]),
           "inconsistent loft section or curve order")
    ends = [crossings[0], crossings[-1]]
    if ends[0]["parameter"] > ends[1]["parameter"]:
        ends.reverse()
    _check(len(endpoints_m) == 2 and all(
        math.dist(hit["point_mm"], [v * 1000 for v in end]) <= TOL_MM
        for hit, end in zip(ends, endpoints_m)), "guide endpoints differ")


def validate_scope_frame(scope, frame):
    profiles = scope["profiles"]
    if len(profiles) == 2:
        _check("guide_intersections" not in scope, "unexpected guide intersections")
        return
    members = [feat for feat in frame["features"] if feat["name"] in profiles]
    _check(len(members) == len(profiles) and {f["name"] for f in members} == set(profiles)
           and all(f["kind"] == "ProfileFeature" and not (f["suppressed"] or f["rolled_back"])
                   for f in members), "unavailable loft section")
    guides = [feat for feat in frame["features"] if feat["name"] == scope["guide"]]
    _check(len(guides) == 1 and guides[0]["kind"] == "3DProfileFeature"
           and not (guides[0]["rolled_back"] or guides[0]["suppressed"])
           and len(guides[0].get("equation_curves", [])) == 1 and scope["guide"] not in profiles,
           "unavailable loft guide")
    validate_crossings(profiles, scope["guide_intersections"], guides[0]["equation_curves"][0]["endpoints_m"])
