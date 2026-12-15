"""Read-only native collection for the fixed S14 geometry.

The owning transaction verifies the source sketches, feature definition and
scope. Nothing here selects, rebuilds, opens or saves a document.
"""
from __future__ import annotations

import math
import struct

from ..sweep_cut import SweepCutRejected, near, number, require
from ..sweep_cut_engineering import evaluate_reopened, evaluate_sample, verify_before
from .native_trace import native_call
from .windows import _com_value as get, _dispatch
from .windows_entity_geometry import _numbers, observe_surface_geometry
from .windows_feature_inspection import _same, _state


def _check(condition, message):
    require(condition, "SweepCutGeometryConflict", message)


def _same_pair(app, left, right):
    return left is not None and right is not None and _same(app, left, right) and _same(app, right, left)


def _array(value, limit, label):
    _check(isinstance(value, (tuple, list)) and 0 < len(value) <= limit
           and all(item is not None for item in value), label + " census")
    return [_dispatch(item) for item in value]


def _context(app, doc, count, readonly, *, saved_stock=False):
    state, edit, active = _state(app, doc)
    selected = get(doc, "SelectionManager").GetSelectedObjectCount2(-1)
    kind = get(doc, "GetType")
    _check(type(kind) is int and kind == 1 and edit is None and _same_pair(app, active, doc)
           and type(selected) is int and selected == count
           and get(doc, "IsOpenedReadOnly") is readonly and get(doc, "IsOpenedViewOnly") is False
           and state["modified"] is (not readonly and not saved_stock), "wrong part, selection or access mode")
    return state


def _check_body(app, doc, body):
    for kind in (-1, 0):
        current, = _array(doc.GetBodies2(kind, False), 1, "body")
        _check(_same_pair(app, body, current), "single body identity changed")


def _status():
    import pythoncom
    from win32com.client import VARIANT
    return VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, -2147483000)


def _measure(app, doc, count, readonly, *, saved_stock=False):
    initial = _context(app, doc, count, readonly, saved_stock=saved_stock)
    status = _status()
    ext = get(doc, "Extension")
    values = native_call("sweep-cut", "GetMassProperties2", lambda: ext.GetMassProperties2(2, status, False))
    _check(type(status.value) is int and status.value == 0, "mass status not OK")
    raw = _numbers(values, 13, "document mass properties")
    _check(raw[12] == 2, "mass accuracy mismatch")
    after = _context(app, doc, count, readonly, saved_stock=saved_stock)
    _check(after == initial, "mass observation changed document state")
    return dict(accuracy_requested=2, use_selected=False, units="documented metric; volume m3",
                status=status.value, raw=raw, volume_m3=raw[3], volume_mm3=raw[3]*1e9,
                reported_accuracy=raw[12], after=after, selection_after=count)


def before_mass(app, document, *, saved_stock=False):
    """Call once with both selected sources immediately before creating the cut."""
    try:
        result = _measure(app, document, 2, False, saved_stock=saved_stock)
        verify_before(result, saved_stock=saved_stock)
        return result
    except SweepCutRejected:
        raise
    except Exception as exc:
        raise SweepCutRejected("SweepCutGeometryConflict", "before mass: " + str(exc)) from exc


def _interval(params):
    low, high = _numbers([get(params, "UMinValue"), get(params, "UMaxValue")], 2, "trim interval")
    _check(low < high, "empty trim interval")
    return low, high


def _rings(body):
    rings = []
    for edge in _array(get(body, "GetEdges"), 64, "body edges"):
        curve = get(edge, "GetCurve")
        circle = get(curve, "IsCircle")
        _check(type(circle) is bool, "unknown edge class")
        if circle:
            low, high = _interval(get(edge, "GetCurveParams3"))
            rings.append(dict(params=_numbers(get(curve, "CircleParams"), 7, "circle"),
                              low=low, high=high, length=curve.GetLength3(low, high)))
    return rings


def _xyz(raw):
    return [v*1000 for v in _numbers(raw, 3, "curve point")]


def _sample(curve, u):
    raw = curve.Evaluate2(u, 0)
    _check(isinstance(raw, (tuple, list)) and len(raw) == 4 and type(raw[3]) is float,
           "Evaluate2 shape")
    # The last double contains two packed integers, not a numeric coordinate.
    flags = struct.unpack("<ii", struct.pack("<d", raw[3]))
    _check(flags[0] == 1, "Evaluate2 status")
    return dict(u=u, xyz_mm=_xyz(raw[:3]), packed_status=flags)


def _edge(edge):
    curve = get(edge, "GetCurve")
    params = get(edge, "GetCurveParams3")
    sense = get(params, "Sense")
    _check(type(sense) is bool, "unknown curve sense")
    low, high = original = _interval(params)
    if not sense:
        low, high = -high, -low
    row = dict(is_circle=get(curve, "IsCircle"), is_line=get(curve, "IsLine"),
               kind=get(params, "CurveType"), sense=sense, edge_range=original,
               curve_range=(low, high), start_mm=_xyz(get(params, "StartPoint")),
               end_mm=_xyz(get(params, "EndPoint")))
    row["samples"] = [_sample(curve, high if i == 128 else low + (high-low)*(i/128))
                      for i in range(129)]
    row["length_mm"] = number(curve.GetLength3(low, high))*1000
    return row


def _port(app, body, face):
    _check(_same_pair(app, body, get(face, "GetBody")), "wrong port body")
    loops = _array(get(face, "GetLoops"), 2, "port loops")
    flags = [get(loop, "IsOuter") for loop in loops]
    _check(len(flags) == 2 and all(type(f) is bool for f in flags)
           and flags.count(False) == 1, "expected one opening")
    edge, = _array(get(loops[flags.index(False)], "GetEdges"), 1, "inner edge")
    return dict(outer_flags=flags, edges=[_edge(edge)])


def _faces(app, body):
    ports = {}
    rows = []
    for face in _array(get(body, "GetFaces"), 8, "faces"):
        surface = get(face, "GetSurface")
        row = dict(plane=get(surface, "IsPlane"), cylinder=get(surface, "IsCylinder"),
                   area_mm2=number(get(face, "GetArea"))*1e6)
        rows.append(row)
        if row["plane"] is True:
            frame = row["frame"] = observe_surface_geometry(face, surface, "plane")["plane"]
            for role, normal, axis, offset in (("exit", (1, 0, 0), 0, 30), ("entry", (0, -1, 0), 1, 0)):
                if math.dist(frame["outward_normal"], normal) <= 1e-9:
                    _check(role not in ports and near(frame["point_mm"][axis], offset),
                           "unexpected port plane")
                    ports[role] = face
                    row["role"] = role
    _check(set(ports) == {"entry", "exit"}, "missing port plane")
    return rows, {role: _port(app, body, ports[role]) for role in ("exit", "entry")}


def verify_after(app, document, body, before, *, saved_stock=False):
    """Check rebuilt cut or, with before=None, a clean part reopened read-only."""
    readonly = before is None
    try:
        initial = _context(app, document, 0, readonly)
        _check_body(app, document, body)
        mass = _measure(app, document, 0, readonly)
        rings = native_call("sweep-cut", "section-circles", lambda: _rings(body))
        faces, ports = native_call("sweep-cut", "port-census", lambda: _faces(app, body))
        _check_body(app, document, body)
        census = dict(initial=initial, after=_context(app, document, 0, readonly),
                      ports=ports, faces=faces)
        result = (evaluate_reopened(census, rings, mass) if readonly
                  else evaluate_sample(census, rings, before, mass, saved_stock=saved_stock))
        outlet = result["outlet"]
        return dict(volume_mm3=result["volume_mm3"], volume_delta_mm3=result["volume_delta_mm3"],
                    design_peak_mm=outlet["design_peak_mm"], residual_peak_mm=outlet["residual_peak_mm"],
                    fitted_radius_mm=outlet["fitted_radius_mm"])
    except SweepCutRejected:
        raise
    except Exception as exc:
        raise SweepCutRejected("SweepCutGeometryConflict", "after geometry: " + str(exc)) from exc
