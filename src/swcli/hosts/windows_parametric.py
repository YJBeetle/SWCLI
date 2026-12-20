"""Opt-in observations for the active configuration of a native part."""
import math

from .windows import _com_value as read, _dispatch
from .native_trace import native_call


def _numbers(values, count):
    if len(values) != count or any(type(v) not in (float, int) or not math.isfinite(v) for v in values):
        raise ValueError("invalid native parametric coordinates")
    return list(values)


def _flag(value):
    if type(value) is not bool:
        raise ValueError("invalid native state flag")
    return value


def state(document):
    config = read(read(document, "ConfigurationManager"), "ActiveConfiguration")
    return (read(config, "Name"), read(document, "GetUpdateStamp"), _flag(read(document, "GetSaveFlag")))


def equations(manager):
    count = read(manager, "GetCount")
    if type(count) is not int or not 0 <= count <= 10000:
        raise ValueError("invalid equation count")
    rows = []
    for index in range(count):
        def prop(member, vt, name):
            return native_call("read", name, lambda: manager._oleobj_.InvokeTypes(
                member, 0, 2, (vt, 0), ((3, 1),), index))
        expression = prop(8, 8, "Equation")
        value = prop(7, 5, "Value")
        rows.append(dict(index=index, expression=expression, value=_numbers([value], 1)[0],
                         global_variable=_flag(prop(22, 11, "GlobalVariable")),
                         configuration_option=manager.GetConfigurationOption(index)))
    return rows


def _outputs(obj, member, types, name):
    # IDispatch method with [out] arguments and a VARIANT_BOOL return.
    return native_call("read", name, lambda: obj.InvokeTypes(
        member, 0, 1, (11, 0), tuple((vt | 16384, 2) for vt in types)))


def spline_parameters(segment):
    import pythoncom
    spline = segment._oleobj_.QueryInterface(
        pythoncom.MakeIID("{83A33DCB-27C5-11CE-BFD4-00400513BB57}"), pythoncom.IID_IDispatch)
    result = _outputs(spline, 24, (8, 8, 8, 5, 5, 11, 5, 5, 5, 11, 11), "GetEquationParameters2")
    ok, x, y, z, start, end, angle, rotation, dx, dy, lock_start, lock_end = result
    if not _flag(ok):
        return None
    # Variable expressions may return a zero parameter span. Evaluate the
    # actual curve domain independently of the equation editor's limits.
    curve = read(segment, "GetCurve")
    success, lo, hi, _, _ = _outputs(curve._oleobj_, 44, (5, 5, 11, 11), "GetEndParams")
    if not _flag(success):
        raise ValueError("curve domain unavailable")
    lo, hi = _numbers([lo, hi], 2)
    if hi <= lo:
        raise ValueError("invalid native curve domain")

    def point(u):
        return _numbers(curve.Evaluate2(u, 0)[:3], 3)

    points = [point(lo), point(hi)]
    # Native curve parameters need not match equation t or arc length.
    interior = [point(lo + (hi - lo) * fraction) for fraction in (.25, .5, .75)]
    return dict(segment_id=list(read(segment, "GetID")), xyz=[x, y, z],
                parameter_range=_numbers([start, end], 2), angle_range=_flag(angle),
                rotation_and_offsets=_numbers([rotation, dx, dy], 3),
                locked=[_flag(lock_start), _flag(lock_end)], endpoints_m=points, domain_quartiles_m=interior,
                length_m=_numbers([read(segment, "GetLength")], 1)[0])


def equation_curves(sketch):
    raw = read(sketch, "GetSketchSegments")
    if not isinstance(raw, (tuple, list)):
        raise ValueError("unavailable 3D sketch segments")
    curves = []
    for value in raw:
        segment = _dispatch(value)
        if read(segment, "GetType") == 3:
            params = spline_parameters(segment)
            if params is not None:
                curves.append(params)
    return curves


def observe_feature(feature, index):
    item = dict(index=index, name=read(feature, "Name"), kind=read(feature, "GetTypeName2"),
                rolled_back=_flag(read(feature, "IsRolledBack")),
                suppressed=_flag(read(feature, "IsSuppressed")))
    if item["kind"] == "3DProfileFeature" and not (item["rolled_back"] or item["suppressed"]):
        sketch = read(feature, "GetSpecificFeature2")
        item["equation_curves"] = equation_curves(sketch)
    return item


def snapshot(document, before, features, truncated):
    rows = equations(read(document, "GetEquationMgr"))
    if state(document) != before:
        raise ValueError("document changed during parametric inspection")
    first = next((f["index"] for f in features if f["rolled_back"]), None)
    return dict(configuration=before[0], update_stamp=before[1], equations=rows, features=features,
                first_rolled_back_index=first,
                scope="truncated" if truncated else "rolled_back" if first is not None else "tree_end")
