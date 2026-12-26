"""Read a bounded equation guide at each parallel section plane."""
import math

from ..loft_sections import TOL_MM, validate_crossings
from .native_trace import native_call
from .windows import _com_value as read, _dispatch
from .windows_parametric import _numbers, _outputs, spline_parameters


def _require(test, error):
    if not test:
        raise ValueError(error)


def _intersect(modeler, curve, bounds, y_m, *, plane_frame=None):
    import pythoncom
    from win32com.client import VARIANT
    from win32com.client.dynamic import DumbDispatch

    def doubles(values):
        return VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, tuple(values))

    # A transient plane in model coordinates. Do not insert a reference feature.
    origin, normal, axis = plane_frame or ((0., y_m, 0.), (0., 1., 0.), (1., 0., 0.))
    plane = native_call("loft-scope", "IModeler.CreatePlanarSurface2",
                        lambda: modeler.CreatePlanarSurface2(
                            doubles(origin), doubles(normal), doubles(axis)))
    _require(plane is not None, "section plane unavailable")
    surface = DumbDispatch(plane._oleobj_)
    surface._FlagAsMethod("IntersectCurve2")
    outputs = [VARIANT(pythoncom.VT_BYREF | pythoncom.VT_VARIANT, None) for _ in range(3)]
    ok = native_call("loft-scope", "ISurface.IntersectCurve2",
                     lambda: surface.IntersectCurve2(curve, doubles(bounds), *outputs))
    point, parameter, uv = (v.value for v in outputs)
    _require(ok is True and all(isinstance(v, (tuple, list)) and len(v) == n
                                for v, n in ((point, 3), (parameter, 1), (uv, 2))),
             "expected one native intersection with section plane")
    _numbers(uv, 2)
    return _numbers(point, 3), _numbers(parameter, 1)[0]


def _native_guide(app, guide, expected):
    from win32com.client.dynamic import DumbDispatch

    sketch = read(guide, "GetSpecificFeature2")
    segments = read(sketch, "GetSketchSegments")
    _require(isinstance(segments, (tuple, list)) and len(segments) == 1, "ambiguous loft guide segments")
    segment = _dispatch(segments[0])
    _require(read(segment, "GetType") == 3 and spline_parameters(segment) == expected, "guide changed")
    curve = read(segment, "GetCurve")
    ok, start, end, closed, periodic = _outputs(curve._oleobj_, 44, (5, 5, 11, 11), "GetEndParams")
    lo, hi = _numbers([start, end], 2)
    _require(ok is True and closed is False and periodic is False and hi > lo, "unsupported guide domain")
    modeler = DumbDispatch(read(app, "GetModeler")._oleobj_)
    modeler._FlagAsMethod("CreatePlanarSurface2")
    return modeler, curve, lo, hi


def crossings(app, guide, expected, names, circles):
    """Order parallel planes along the guide before selection access changes the tree."""
    modeler, curve, lo, hi = _native_guide(app, guide, expected)
    start, end = expected["endpoints_m"]
    ordered = sorted(circles, key=lambda i: circles[i][1], reverse=start[1] > end[1])
    rows = []
    for i in ordered:
        x, y, z, radius = circles[i]
        # CurveBound takes the ordered endpoint pair. A guide can double
        # back onto its first or last plane even when both ends match.
        point, parameter = _intersect(modeler, curve, [*start, *end], y / 1000)
        if i in (ordered[0], ordered[-1]):
            limit = lo if i == ordered[0] else hi
            _require(lo <= parameter <= hi and abs(parameter - limit) <= (hi - lo) * 1e-10,
                     "end section does not intersect at the guide limit")
        else:
            _require(lo < parameter < hi, "intersection outside guide domain")
        actual = native_call("loft-scope", "ICurve.Evaluate2", lambda: curve.Evaluate2(parameter, 0))
        _require(math.dist(_numbers(actual[:3], 3), point) * 1000 <= TOL_MM,
                 "native guide point and parameter disagree")
        rows.append(dict(profile=names[i], parameter=parameter, point_mm=[v * 1000 for v in point],
                         center_mm=[x, y, z], radius_mm=radius))
    validate_crossings([r["profile"] for r in rows], rows, expected["endpoints_m"], dual=len(rows) == 2)
    return rows
