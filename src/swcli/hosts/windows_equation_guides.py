"""Passive checks for equation guides on two circular loft sections."""
import math
import re

from .. import guide_twelfth
from ..parametric_edits import BEND, QUARTIC_FACTOR
from ..revolve_geometry import STANDARD_REVOLVE_FRAMES
from .windows import _com_value as read, _dispatch
from .windows_feature_inspection import _same
from .windows_sketch_inspection import _feature_id, inspect_sketch_windows


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _circle(section, owner):
    sketch = section["sketch"]
    _require(section["ok"] and not section["editing"] and section["geometry_complete"]
             and section["unit"] == "millimeter" and section["coordinate_system"] == "sketch-local"
             and sketch["absorbed"] and sketch["owner"] == owner and len(section["segments"]) == 1,
             "unverified loft section")
    segment, = section["segments"]
    geometry = segment["geometry"]
    _require(segment["construction"] is False and geometry["kind"] == "arc"
             and geometry["complete_circle"] is True, "expected one circular loft section")
    transform = section["model_to_sketch_transform"]
    expected = list(STANDARD_REVOLVE_FRAMES["top"])
    expected[11] = transform[11]
    _require(len(transform) == 16 and all(abs(x-y) <= 1e-12 for x, y in zip(transform, expected)),
             "unsupported loft section frame")
    center = geometry["center_mm"]
    radius = geometry["radius_mm"]
    _require(abs(center["z"]) <= 1e-6 and math.isfinite(radius) and radius > 0, "invalid section circle")
    return center["x"], -1000 * transform[11], -center["y"], radius


def _bind_ends(points, circles):
    # GetParents order does not specify the profile order. Match by geometry.
    def on_section(point, circle):
        x, y, z, radius = circle
        return (abs(point[1]*1000 - y) <= 1e-6 and
                abs(math.hypot(point[0]*1000 - x, point[2]*1000 - z) - radius) <= 1e-6)

    hits = [[key for key, circle in circles.items() if on_section(p, circle)] for p in points]
    _require(len(circles) == len(hits) == 2 and all(len(row) == 1 for row in hits)
             and hits[0] != hits[1], "guide endpoints do not uniquely meet both sections")
    return tuple(row[0] for row in hits)


def _fixed_bend(curve, affected, *, quartic=False):
    _require(curve["parameter_range"] == [0., 1.] and not curve["angle_range"]
             and curve["rotation_and_offsets"] == [0., 0., 0.], "unsupported loft guide parameters")
    changed = [expr for expr in curve["xyz"]
               if any(v.casefold() in affected for v in re.findall(r'"([^"]+)"', expr))]
    if quartic:
        # Only the dedicated post-write proof can admit this expression.
        _require(len(changed) == 1 and changed[0].endswith(QUARTIC_FACTOR), "expected quartic guide")
        changed = [changed[0][:-len(QUARTIC_FACTOR)]]
    bend = BEND.fullmatch(changed[0]) if len(changed) == 1 else None
    _require(bend and 0 < float(bend[2] or 1) <= 10
             and any(re.fullmatch(r"-?[0-9]+(?:[.][0-9]+)?\*t", expr) and float(expr[:-2]) != 0
                     for expr in curve["xyz"]), "loft guide edit must preserve both endpoints")


def bindings(app, doc, frame, affected, sketch=None, *, scale_variable=None, quartic=False, twelfth=False):
    """Do not use AccessSelections here. Even releasing it changes the update stamp."""
    guides = {}
    result = {}
    for feature in frame["features"]:
        kind, name = feature["kind"], feature["name"]
        if kind == "3DProfileFeature":
            curves = feature.get("equation_curves", [])
            if name == sketch or any(v.casefold() in affected for c in curves for expr in c["xyz"]
                                      for v in re.findall(r'"([^"]+)"', expr)):
                guides[name] = curves
        if not guides or kind not in ("Blend", "BlendCut"):
            continue
        loft = doc.FeatureByName(name)
        parents = read(loft, "GetParents")
        _require(isinstance(parents, (list, tuple)) and 0 < len(parents) <= 1000,
                 "unreadable loft parents")
        typed = [(read(p, "GetTypeName2"), p) for p in map(_dispatch, parents)]
        sources = [p for k, p in typed if k == "3DProfileFeature"]
        for parent in sources:
            guide = read(parent, "Name")
            if guide not in guides:
                continue
            target = doc.FeatureByName(guide)
            _require(len(sources) == 1 and len(guides[guide]) == 1 and not feature["suppressed"]
                     and _same(app, parent, target) and _same(app, target, parent),
                     "ambiguous loft guide")
            curve, = guides[guide]
            _require(sketch is None or (scale_variable and kind == "BlendCut"),
                     "loft guide edit must preserve both endpoints")
            if twelfth:
                _require(sketch == guide and scale_variable == "bulge" and not quartic
                         and curve["xyz"] == list(guide_twelfth.AFTER), "expected measured degree-12 guide")
            else:
                _fixed_bend(curve, {scale_variable.casefold()} if scale_variable else affected,
                            quartic=quartic)
            profiles = [p for k, p in typed if k == "ProfileFeature"]
            _require(len(profiles) == 2, "expected two loft sections")
            circles = {_feature_id(p): _circle(inspect_sketch_windows(
                app=app, document=doc, sketch_feature=p, max_segments=1), {"name": name, "type": kind})
                for p in profiles}
            ends = _bind_ends(curve["endpoints_m"], circles)
            result[(_feature_id(loft), _feature_id(parent))] = (ends, circles)
    return result
