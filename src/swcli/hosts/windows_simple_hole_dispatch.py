"""H8 IFace2 dispatch, grounded in the read-only 2026-12-13 r4 original.

The body face wrapper is not assumed to expose IFace2 methods correctly. Keep
selection/identity on the original face, but explicitly QI and flag the closest
point METHOD on a fresh dynamic wrapper. No generic wrapper fallback.
"""
from ..simple_hole import require
from .native_trace import native_call
from .windows_entity_geometry import _numbers

IFACE2_IID = "{4A8BA4D8-DA25-4B75-8E2D-4922B74D81ED}"


def bind_closest_point(face, evidence, stage="simple-hole-face"):
    import pythoncom
    from pywintypes import IID
    from win32com.client.dynamic import DumbDispatch

    raw = native_call(stage, "QueryInterface(IFace2)", lambda:
                     DumbDispatch(face)._oleobj_.QueryInterface(IID(IFACE2_IID), pythoncom.IID_IDispatch))
    require(raw is not None, "IFace2 QueryInterface unavailable")
    evidence["face_query_interface"] = True
    native_face = DumbDispatch(raw)
    native_face._FlagAsMethod("GetClosestPointOn")
    evidence["closest_point_method_dispatch"] = True
    return native_face


def closest_point(face, point, evidence):
    native_face = bind_closest_point(face, evidence)
    values = native_call("simple-hole-face", "IFace2.GetClosestPointOn", lambda: native_face.GetClosestPointOn(*point))
    # Actual r4 return: (X,Y,Z,U,V). UV is parametric, not another XYZ or mm.
    values = _numbers(values, 5, "IFace2 closest point XYZ(m)/UV(native)")
    evidence["closest_point_xyz_m_uv_native"] = values
    return values[:3]
