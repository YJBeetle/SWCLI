"""Ordered native guide intersections for circles and convex line loops on Top offsets."""
import math

from ..guided_loft import require
from ..revolve_geometry import STANDARD_REVOLVE_FRAMES
from .native_trace import native_call
from .windows import _com_value as read
from .windows_loft_scope import same
from .windows_loft_sections import _intersect, _native_guide
from .windows_parametric import _numbers
from .windows_sketch_inspection import inspect_sketch_windows

EPS = 1e-6  # millimeters


def _polygon(lines):
    """Only accept a single closed, strictly convex polygon. Reject ambiguous joins."""
    def point(p):
        x, y, z = _numbers([p[k] for k in "xyz"], 3)
        require(abs(z) <= EPS, "non-planar line")
        return (x, -y)

    edges = [(point(g["start_mm"]), point(g["end_mm"])) for g in lines]
    require(3 <= len(edges) <= 32 and all(math.dist(a, b) > EPS for a, b in edges),
            "expected nondegenerate line edges")
    vertices = list(edges.pop())
    while edges:
        matches = [(i, other) for i, edge in enumerate(edges) for p, other in (edge, edge[::-1])
                   if math.dist(p, vertices[-1]) <= EPS]
        require(len(matches) == 1, "section has gaps or multiple loops")
        index, end = matches[0]
        vertices.append(end)
        edges.pop(index)
    require(math.dist(vertices.pop(), vertices[0]) <= EPS, "open profile")
    signs = set()
    for i, a in enumerate(vertices):
        b = vertices[i-1]
        for j, p in enumerate(vertices):
            if j not in (i, (i-1) % len(vertices)):
                signed = ((b[0]-a[0])*(p[1]-a[1]) - (b[1]-a[1])*(p[0]-a[0])) / math.dist(a, b)
                require(abs(signed) > EPS, "collinear or repeated profile points")
                signs.add(signed > 0)
    require(len(signs) == 1, "expected a strictly convex profile")
    return vertices


def section(observation):
    require(observation["ok"] and observation["geometry_complete"] and not observation["editing"]
            and observation["unit"] == "millimeter" and observation["coordinate_system"] == "sketch-local",
            "incomplete section")
    transform = _numbers(observation["model_to_sketch_transform"], 16)
    require(all(abs(a-b) <= 1e-12 for i, (a, b) in enumerate(zip(transform, STANDARD_REVOLVE_FRAMES["top"]))
                if i != 11), "only parallel Top sections are supported")
    y = -1000*transform[11]
    require(all(s["construction"] is False for s in observation["segments"]), "construction geometry")
    geometry = [s["geometry"] for s in observation["segments"]]
    if len(geometry) == 1 and geometry[0]["kind"] == "arc":
        arc = geometry[0]
        x, v, z = _numbers([arc["center_mm"][k] for k in "xyz"], 3)
        radius, = _numbers([arc["radius_mm"]], 1)
        require(abs(z) <= EPS and arc["complete_circle"] is True and radius > EPS, "expected full circle")
        return y, (x, -v, radius)
    require(all(g["kind"] == "line" for g in geometry), "unsupported section segments")
    return y, _polygon(geometry)


def _on(shape, p):
    if isinstance(shape, tuple):
        return abs(math.dist(shape[:2], p) - shape[2]) <= EPS
    for i, a in enumerate(shape):
        b = shape[i-1]
        u = sum((x-y)*(z-y) for x, y, z in zip(p, a, b)) / math.dist(a, b)**2
        nearest = [x + min(1., max(0., u))*(y-x) for x, y in zip(a, b)]
        if math.dist(nearest, p) <= EPS:
            return True
    return False


def intersections(app, handle, equation, layout):
    modeler, curve, lo, hi = _native_guide(app, handle, equation)
    start, end = equation["endpoints_m"]
    reverse = (end[1] < start[1]) != (layout[-1][0] < layout[0][0])
    hits, previous = [], None
    for y, shape in layout:
        p, t = _intersect(modeler, curve, [*start, *end], y / 1000)
        require(lo <= t <= hi and (previous is None or (previous > t if reverse else previous < t)),
                "guide parameter out of order")
        if not hits or len(hits) == len(layout)-1:
            first = (not hits) != reverse
            require(abs(t - (lo if first else hi)) <= (hi-lo)*1e-10
                    and math.dist(p, start if first else end)*1000 <= EPS, "guide end misses section")
        evaluated = native_call("guided-loft", "ICurve.Evaluate2", lambda: curve.Evaluate2(t, 0))
        x, h, z = [v*1000 for v in p]
        require(math.dist(_numbers(evaluated[:3], 3), p)*1000 <= EPS and abs(h-y) <= EPS
                and _on(shape, (x, z)), "guide misses section boundary")
        hits.append(p)
        previous = t
    return hits


def _check_guides(layout, tracks):
    """Compare cyclic order at the sections only. Never reorder native selections."""
    require(all(len(track) == len(layout) for track in tracks), "incomplete guide intersections")
    baseline = None
    for (_, shape), hits in zip(layout, zip(*tracks)):
        points = [(x*1000, z*1000) for x, _, z in hits]
        require(all(math.dist(a, b) > EPS for i, a in enumerate(points) for b in points[:i]),
                "coincident guide intersections")
        if len(points) < 3:
            continue
        # For a strictly convex section, polar order about an interior point
        # is perimeter order, independent of the sketch's edge enumeration.
        if isinstance(shape, tuple):
            cx, cz, _ = shape
        else:
            cx, cz = (math.fsum(axis)/len(shape) for axis in zip(*shape))
        angles = [math.atan2(z-cz, x-cx) for x, z in points]
        require(len(set(angles)) == len(angles), "ambiguous guide order")
        order = sorted(range(len(points)), key=angles.__getitem__)
        first = order.index(0)
        cycle = order[first:] + order[:first]
        require(baseline is None or cycle == baseline, "guide order changes between sections")
        baseline = cycle


def sources(app, doc, frame, plan):
    def resolve(name, kind):
        matches = [f for f in frame["features"] if f["name"] == name]
        require(len(matches) == 1, "missing or ambiguous source " + name)
        item = matches[0]
        feature = doc.FeatureByName(name)
        require(item["kind"] == kind and not item["suppressed"] and not item["rolled_back"]
                and read(feature, "Name") == name and read(feature, "GetTypeName2") == kind
                and read(feature, "GetOwnerFeature") is None, "inactive or consumed source " + name)
        return feature, item

    sections, layout, guides, tracks = [], [], [], []
    for name in plan["profiles"]:
        feature, _ = resolve(name, "ProfileFeature")
        sections.append(feature)
        layout.append(section(inspect_sketch_windows(app=app, document=doc, sketch_feature=feature,
                                                       max_segments=32)))
    delta = [b[0]-a[0] for a, b in zip(layout, layout[1:])]
    require(all(v > EPS for v in delta) or all(v < -EPS for v in delta), "unordered section planes")
    for name in plan["guides"]:
        feature, item = resolve(name, "3DProfileFeature")
        require(len(item["equation_curves"]) == 1, "expected one 3D equation guide per sketch")
        equation, = item["equation_curves"]
        tracks.append(intersections(app, feature, equation, layout))
        guides.append(feature)
    _check_guides(layout, tracks)
    handles = sections + guides
    require(all(not same(app, a, b) for i, a in enumerate(handles) for b in handles[:i]),
            "duplicate native sources")
    return sections, guides, [point for track in tracks for point in track]
