"""Get display triangles only from each identity-checked traversal face."""
import math

from ..surface_tessellation import TRIANGLE_LIMIT, triangle_area
from .native_trace import native_call


def _invoke(face, name, result, types=(), *args):
    # GetNextFace may return DumbDispatch. Bind to this IFace2 directly and
    # make exactly one method invocation, including for zero-argument counts.
    raw = face._oleobj_
    member = native_call("surface-tessellation", "GetIDsOfNames." + name, lambda: raw.GetIDsOfNames(name))
    if type(member) is not int or member < 0:
        raise ValueError("invalid IFace2 member " + name)
    return native_call("surface-tessellation", "IFace2." + name,
                       lambda: raw.InvokeTypes(member, 0, 1, (result, 0), types, *args))


def _read(face, area, remaining):
    row = dict(triangles_mm=[])
    try:
        count = _invoke(face, "GetTessTriangleCount", 3)  # VT_I4
        if type(count) is not int or not 0 <= count <= 2147483647:
            raise ValueError("invalid native triangle count: " + repr(count)[:80])
        row["native_triangle_count"] = count
        if count == 0:
            return dict(row, status="empty")
        if count > remaining:
            return dict(row, status="page-limit")
        # VT_VARIANT, [in] VT_BOOL NoConversion=True keeps system metres.
        raw = _invoke(face, "GetTessTriangles", 12, ((11, 1),), True)
        if not isinstance(raw, (list, tuple)):
            raise ValueError("unexpected triangle payload type " + type(raw).__name__)
    except Exception as exc:
        status = "triangles-unavailable" if "native_triangle_count" in row else "count-unavailable"
        return dict(row, status=status, detail=f"{type(exc).__name__}: {exc}"[:512])
    row["native_value_count"] = len(raw)
    if len(raw) != count * 9:
        return dict(row, status="count-mismatch")
    if any(type(v) not in (int, float) or not -1e6 <= v <= 1e6 for v in raw):
        return dict(row, status="invalid-coordinate")
    mm = [v * 1000.0 for v in raw]
    triangles = [[mm[j:j+3] for j in range(i, i+9, 3)] for i in range(0, len(mm), 9)]
    areas = [triangle_area(t) for t in triangles]
    if min(areas) <= 0:
        return dict(row, status="degenerate")
    measured = math.fsum(areas)
    row.update(status="complete", triangles_mm=triangles, mesh_area_mm2=measured, area_delta_mm2=measured-area)
    return row


def observe(candidates, descriptors):
    rows = []
    count = omitted = 0
    if len(candidates) != len(descriptors):
        raise ValueError("tessellation traversal mismatch")
    for (b, i, face), descriptor in zip(candidates, descriptors):
        if (b, i) != (descriptor["body_index"], descriptor["face_index"]):
            raise ValueError("tessellation binding mismatch")
        row = _read(face, descriptor["face"]["area_mm2"], TRIANGLE_LIMIT-count)
        rows.append(dict(row, body_index=b, face_index=i))
        count += len(row["triangles_mm"])
        omitted += int(row["status"] != "complete")
    return dict(source="IFace2.GetTessTriangles", coordinate_system="part-model", unit="mm",
                accuracy="display-no-error-bound", triangle_limit=TRIANGLE_LIMIT,
                page_complete=omitted == 0, triangle_count=count, omitted_face_count=omitted, faces=rows)
