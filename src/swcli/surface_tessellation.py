"""Face-local display triangles in part-model mm. No accuracy guarantee."""

import math

from .entity_contracts import _object
from .multibody_reference_contracts import _array


TRIANGLE_LIMIT = 8192
STATUS = ("complete", "empty", "page-limit", "count-unavailable", "triangles-unavailable",
          "count-mismatch", "invalid-coordinate", "degenerate")
_COUNT = {"type": "integer", "minimum": 0, "maximum": TRIANGLE_LIMIT}
_POINT = _array({"type": "number", "minimum": -1e9, "maximum": 1e9}, 3, 3)


def schema(body_index, face_index, page_limit):
    row = _object({
        "body_index": body_index, "face_index": face_index,
        "status": {"type": "string", "enum": list(STATUS)},
        "triangles_mm": _array(_array(_POINT, 3, 3), 0, TRIANGLE_LIMIT),
    })
    row["properties"].update({
        "native_triangle_count": {"type": "integer", "minimum": 0, "maximum": 2147483647},
        "native_value_count": {"type": "integer", "minimum": 0},
        "detail": {"type": "string", "minLength": 1, "maxLength": 512},
        "mesh_area_mm2": {"type": "number", "exclusiveMinimum": 0},
        "area_delta_mm2": {"type": "number"},
    })
    return _object({
        "source": {"type": "string", "const": "IFace2.GetTessTriangles"},
        "coordinate_system": {"type": "string", "const": "part-model"},
        "unit": {"type": "string", "const": "mm"},
        "accuracy": {"type": "string", "const": "display-no-error-bound"},
        "triangle_limit": {"type": "integer", "const": TRIANGLE_LIMIT},
        "triangle_count": _COUNT, "page_complete": {"type": "boolean"},
        "omitted_face_count": {"type": "integer", "minimum": 0, "maximum": page_limit},
        "faces": _array(row, 0, page_limit),
    })


def triangle_area(triangle):
    a, b, c = triangle
    x, y, z = (v - u for u, v in zip(a, b))
    i, j, k = (v - u for u, v in zip(a, c))
    return math.hypot(y*k-z*j, z*i-x*k, x*j-y*i) / 2


def validate(mesh, faces):
    total = omitted = 0
    if len(mesh["faces"]) != len(faces):
        raise ValueError("missing tessellation face report")
    for row, face in zip(mesh["faces"], faces):
        if any(type(row[key]) is not int or row[key] != face[key] for key in ("body_index", "face_index")):
            raise ValueError("tessellation source face mismatch")
        status, triangles = row["status"], row["triangles_mm"]
        count = row.get("native_triangle_count")
        if (("native_triangle_count" in row) != (status != "count-unavailable")
                or (count is not None and type(count) is not int)):
            raise ValueError("invalid native triangle count")
        if count is not None and ((status == "empty") != (count == 0)
                                 or (status == "page-limit") != (count > TRIANGLE_LIMIT - total)):
            raise ValueError("inconsistent native triangle budget")
        has_values = status in ("complete", "count-mismatch", "degenerate", "invalid-coordinate")
        if has_values != ("native_value_count" in row) or (has_values and (
                type(row["native_value_count"]) is not int
                or (row["native_value_count"] != count * 9) != (status == "count-mismatch"))):
            raise ValueError("inconsistent native triangle payload length")
        if ("detail" in row) != (status in ("count-unavailable", "triangles-unavailable")):
            raise ValueError("missing or unexpected tessellation error")
        if status != "complete":
            if triangles or {"mesh_area_mm2", "area_delta_mm2"} & row.keys():
                raise ValueError("partial face mesh is not allowed")
            omitted += 1
            continue
        if count != len(triangles):
            raise ValueError("incomplete face triangulation")
        areas = [triangle_area(t) for t in triangles]
        if any(not math.isfinite(a) or a <= 0 for a in areas):
            raise ValueError("invalid triangle area")
        area = math.fsum(areas)
        # Different supported Python runtimes can round hypot by one ulp.
        if (not math.isclose(area, row["mesh_area_mm2"], rel_tol=1e-12)
                or row["mesh_area_mm2"] - face["face"]["area_mm2"] != row["area_delta_mm2"]):
            raise ValueError("tessellation area differs")
        total += count
    if (type(mesh["triangle_count"]) is not int or mesh["triangle_count"] != total
            or type(mesh["omitted_face_count"]) is not int or mesh["omitted_face_count"] != omitted
            or mesh["page_complete"] is not (omitted == 0)):
        raise ValueError("inconsistent tessellation summary")
