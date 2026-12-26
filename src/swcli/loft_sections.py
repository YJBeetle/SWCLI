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


def validate_crossings(profiles, crossings, endpoints_m, *, dual=False):
    """Allow native profile order to run either way along the same bounded curve."""
    _check((2 if dual else 3) <= len(profiles) <= MAX_SECTIONS and len(set(profiles)) == len(profiles)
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
    dual = "guides" in scope
    if dual:
        _check("guide" not in scope and "guide_intersections" not in scope
               and len(scope["guides"]) == 2 and len({g["name"] for g in scope["guides"]}) == 2,
               "expected two distinct guides")
    elif len(profiles) == 2:
        _check("guide_intersections" not in scope, "unexpected guide intersections")
        return
    members = [feat for feat in frame["features"] if feat["name"] in profiles]
    _check(len(members) == len(profiles) and {f["name"] for f in members} == set(profiles)
           and all(f["kind"] == "ProfileFeature" and not (f["suppressed"] or f["rolled_back"])
                   for f in members), "unavailable loft section")
    guides = scope["guides"] if dual else [dict(name=scope["guide"], intersections=scope["guide_intersections"])]
    for guide in guides:
        matches = [feat for feat in frame["features"] if feat["name"] == guide["name"]]
        _check(len(matches) == 1 and matches[0]["kind"] == "3DProfileFeature"
               and not (matches[0]["rolled_back"] or matches[0]["suppressed"])
               and len(matches[0].get("equation_curves", [])) == 1 and guide["name"] not in profiles,
               "unavailable loft guide")
        validate_crossings(profiles, guide["intersections"],
                           matches[0]["equation_curves"][0]["endpoints_m"], dual=dual)
    if dual:
        for a, b in zip(*(guide["intersections"] for guide in guides)):
            _check(a["center_mm"] == b["center_mm"] and a["radius_mm"] == b["radius_mm"]
                   and math.dist(a["point_mm"], b["point_mm"]) > 2 * TOL_MM,
                   "guides must cross the same sections at distinct points")


def validate_empty_context(result):
    """A restored zero-count observation is never proof of scope membership."""
    scope = result["loft_scope"]
    order = scope["empty_scope_rollback_order"]
    profiles = scope["profiles"]
    _check(not result["ok"] and not scope["identity_verified"] and scope["released"]
           and not result["cleanup_errors"] and result["attempted"] and result["may_have_changed"]
           and result["completed"] == ["AccessSelections", "ReleaseSelectionAccess"]
           and result["error"]["type"] == "ValueError"
           and result["error"]["message"] == "expected one explicitly scoped loft body",
           "expected a restored explicit scope refusal")
    _check(all(type(i) is int for i in order) and sorted(order) == list(range(scope["solid_count"]))
           and {"stamp_during", "stamp_after", "diagnostics_before"} <= scope.keys()
           and {"parametric", "document", "diagnostics", "needs_rebuild"} <= result.keys()
           and not {"matches_rollback_body", "matches_tree_end_body", "scope_reference_status"} & scope.keys(),
           "invalid rollback evidence for an empty scope")
    for prefix, allowed in (("passive_", (-1, 0)), ("", (0,))):
        count = scope[prefix + "body_count"]
        _check(scope[prefix + "explicit"] and not scope[prefix + "auto_select"]
               and type(count) is int and count in allowed, "not an explicit zero-count observation")
    _check(2 <= len(set(profiles)) == len(profiles) <= MAX_SECTIONS and all(profiles)
           and ("guides" in scope or scope["guide"] and scope["guide"] not in profiles),
           "missing or ambiguous loft sources")
