"""Native evidence for opt-in XYZ, domain and parameter-lock changes."""
import math
from typing import NamedTuple

from ..equation_curve import Equation, observe, require
from .windows import _com_value as read, _dispatch
from .windows_equation_guides import _circle
from .windows_feature_inspection import _integer, _same
from .windows_loft_sections import _intersect, _native_guide
from .windows_parametric import spline_parameters
from .windows_sketch_inspection import _feature_id, inspect_sketch_windows


class Evidence(NamedTuple):
    feature: object
    feature_id: int
    links: tuple
    hits: dict
    curve: dict


def same(app, a, b):
    return a is not None and b is not None and _same(app, a, b) and _same(app, b, a)


def selection(app, doc, target, kind, *, empty_ok=False):
    manager = read(doc, "SelectionManager")
    count = manager.GetSelectedObjectCount2(-1)
    require(type(count) is int, "unknown curve selection count")
    if empty_ok and count == 0:
        return
    require(count == 1 and _integer(manager.GetSelectedObjectType3(1, -1), "selection type") == kind
            and _integer(manager.GetSelectedObjectMark(1), "selection mark") == 0
            and same(app, manager.GetSelectedObject6(1, -1), target),
            "foreign or ambiguous curve selection")


def _station(equation, circle):
    x, y, z, radius = circle
    t = equation.parameter(1, y/1000)
    point = equation.point(t)
    require(abs(math.hypot(1000*point[0]-x, 1000*point[2]-z)-radius) <= 1e-6,
            "equation misses a loft section")
    return point


def _intersections(app, feature, curve, circles, equation, target):
    modeler, native, lo, hi = _native_guide(app, feature, curve)
    points = {}
    parameters = []
    for key, circle in sorted(circles.items(), key=lambda item: item[1][1]):
        expected = _station(equation, circle)
        require(math.dist(expected, _station(target, circle)) <= 1e-9, "would move a loft crossing")
        point, u = _intersect(modeler, native, [p for end in curve["endpoints_m"] for p in end], circle[1]/1000)
        require(lo <= u <= hi and math.dist(point, expected) <= 1e-9
                and math.dist(native.Evaluate2(u, 0)[:3], point) <= 1e-9, "native loft crossing differs")
        points[key] = point
        parameters.append(u)
    direction = 1 if equation.ends[1][1] > equation.ends[0][1] else -1
    require(all(direction*(b-a) > 0 for a, b in zip(parameters, parameters[1:])),
            "ambiguous section sequence")
    return points


def _dependencies(app, doc, frame, plan, feature, curve, equation, target):
    # Permit a free trailing sketch, or one guided cut and its downstream
    # circular pattern. Preserve ALL profile crossings, including interior ones.
    features = frame["features"]
    index = next(i for i, f in enumerate(features) if f["name"] == plan["sketch"])
    tail = features[index+1:]
    cuts = [f for f in tail if f["kind"] == "BlendCut"]
    if not cuts:
        require(all(f["kind"] == "3DProfileFeature" for f in tail), "unsupported curve consumer")
        return (), {}
    require(len(cuts) == 1 and all(f["kind"] in ("BlendCut", "CirPattern", "3DProfileFeature")
                                  and not f["suppressed"] and not f["rolled_back"] for f in tail),
            "unsupported guided cut tree")
    cut = cuts[0]
    loft = doc.FeatureByName(cut["name"])
    raw = read(loft, "GetParents")
    require(isinstance(raw, (list, tuple)) and 3 <= len(raw) <= 1000, "unknown loft parents")
    parents = [_dispatch(p) for p in raw]
    profiles = [p for p in parents if read(p, "GetTypeName2") == "ProfileFeature"]
    guides = [p for p in parents if read(p, "GetTypeName2") == "3DProfileFeature"]
    require(2 <= len(profiles) <= 8 and len(guides) in (1, 2)
            and sum(same(app, p, feature) for p in guides) == 1, "ambiguous guide ownership")
    circles = {_feature_id(p): _circle(inspect_sketch_windows(
        app=app, document=doc, sketch_feature=p, max_segments=1), {"name": cut["name"], "type": "BlendCut"})
        for p in profiles}
    require(len(circles) == len(profiles), "duplicate loft sections")
    ids = tuple(_feature_id(doc.FeatureByName(f["name"])) for f in tail if f["kind"] != "3DProfileFeature")
    sources = tuple(_feature_id(p) for p in guides)
    require(len(set((*ids, *sources, *circles))) == len(ids)+len(sources)+len(circles),
            "ambiguous downstream IDs")
    require((equation.ends[1][1]-equation.ends[0][1])*(target.ends[1][1]-target.ends[0][1]) > 0,
            "guide direction changed")
    hits = _intersections(app, feature, curve, circles, equation, target)
    return (ids, sources, circles), hits


def inspect_curve(app, doc, frame, plan, *, edited=False):
    curve, equation = observe(frame, plan, edited=edited)
    feature = doc.FeatureByName(plan["sketch"])
    require(read(feature, "GetTypeName2") == "3DProfileFeature" and read(feature, "Name") == plan["sketch"],
            "wrong equation sketch")
    sketch = read(feature, "GetSpecificFeature2")
    segments = read(sketch, "GetSketchSegments")
    require(isinstance(segments, (list, tuple)) and len(segments) == 1, "expected one sketch segment")
    segment = _dispatch(segments[0])
    require(read(segment, "GetType") == 3 and spline_parameters(segment) == curve,
            "native equation segment changed")
    target = equation if edited else Equation(plan["xyz"], plan["parameter_range"], frame["equations"])
    for locked, old, new in zip(plan["expected_locked"], equation.ends, target.ends):
        require(not locked or math.dist(old, new) <= 1e-9, "cannot move a locked endpoint")
    if not edited and plan["locked"] == plan["expected_locked"]:
        require(any(math.dist(a, b) > 1e-9 for a, b in zip(equation.stations, target.stations)),
                "no observable curve change")
    links, hits = _dependencies(app, doc, frame, plan, feature, curve, equation, target)
    return Evidence(feature, _feature_id(feature), links, hits, curve)


def verify(app, before, after, previous, current):
    old, old_id, links, hits, source = previous
    new, new_id, result, actual, target = current
    require(old_id == new_id and same(app, old, new) and links == result and hits.keys() == actual.keys()
            and all(math.dist(p, actual[key]) <= 1e-9 for key, p in hits.items()),
            "curve, section or downstream identity changed")
    require(before["equations"] == after["equations"] and after["update_stamp"] > before["update_stamp"],
            "equations changed or stamp failed to advance")

    def samples(c):
        return c["endpoints_m"] + c["domain_quartiles_m"]

    moved = max(math.dist(a, b) for a, b in zip(samples(source), samples(target)))
    if source["locked"] == target["locked"]:
        require(moved > 1e-9, "native curve samples did not change")
    else:
        require(moved <= 1e-9 and abs(source["length_m"]-target["length_m"]) <= 1e-9,
                "lock edit changed native geometry")
    name = read(new, "Name")

    def layout(frame):
        return [{k: v for k, v in f.items() if k != "equation_curves" or f["name"] != name}
                for f in frame["features"]]
    require(layout(before) == layout(after), "another curve or feature changed")
