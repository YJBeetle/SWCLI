"""Bounded numeric policy for plans, not a SOLIDWORKS feasibility claim.

No transport, paths, live context or receipts. Decoded objects cannot preserve
original JSON tokens; only decode_plan_json can check those tokens.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
import json
import math

from ._model_metrics import capsule_boss, mixed_boss, polygon_boss, rectangle_boss
from ._plan_geometry import MAX_MM as MAX_MM, _dimension, _point, check_arc_envelope
from .contour_geometry import validate_public_contour

MAX_PLAN_BYTES = 1024 * 1024


def decode_plan_json(raw: object) -> object:
    """Decode bounded UTF-8 JSON without silent float token rounding.

    Integers remain exact Python integers (including update stamps). Geometry
    checks separately require their representation in native units to be exact.
    Decimal spelling, trailing zeros and exponents need not be canonical.
    """
    if not isinstance(raw, (bytes, str)):
        raise ValueError("expected UTF-8 JSON bytes or text")
    try:
        encoded = raw.encode("utf-8") if isinstance(raw, str) else raw
        if len(encoded) > MAX_PLAN_BYTES:
            raise ValueError("batch plan exceeds 1 MiB")

        def pairs(items):
            result = {}
            for key, value in items:
                if key in result:
                    raise ValueError("duplicate JSON key: " + repr(key))
                result[key] = value
            return result

        def constant(token):
            raise ValueError("non-finite JSON value: " + token)

        def number(token):
            value = float(token)
            original = Decimal(token)
            if not math.isfinite(value) or not original.is_finite():
                raise ValueError("JSON numbers must be finite")
            if original != Decimal(str(value)):
                raise ValueError("batch number changes value on JSON float round-trip")
            return value

        plan = json.loads(encoded.decode("utf-8-sig"), object_pairs_hook=pairs,
                          parse_constant=constant, parse_float=number)
        # Reject escaped unpaired surrogates, including those in property text.
        json.dumps(plan, ensure_ascii=False, allow_nan=False).encode("utf-8")
        return plan
    except (InvalidOperation, UnicodeError, OverflowError, RecursionError) as exc:
        raise ValueError("expected finite UTF-8 JSON batch steps") from exc


def validate_model_geometry(operation: str, parameters: dict, depth_mm: object) -> None:
    """Require schema/shape validation first; check the complete supported boss.

    Keep nominal analytic geometry nondegenerate; never reorder, heal, infer
    units, widen the supported profile family or grant native authorization.
    """
    _dimension(depth_mm, "depth_mm")
    if operation == "sketch.rectangle":
        _dimension(parameters["width_mm"], "width_mm")
        _dimension(parameters["height_mm"], "height_mm")
        metrics = rectangle_boss(**parameters, depth_mm=depth_mm)
    elif operation == "sketch.polygon":
        for index, point in enumerate(parameters["vertices_mm"]):
            _point(point, f"vertices_mm[{index}]")
        metrics = polygon_boss(**parameters, depth_mm=depth_mm)
    elif operation == "sketch.contour" and ("profile" in parameters or "holes" in parameters):
        required = {"plane", "profile", "start_mm", "segments"}
        if set(parameters) not in (required, required | {"holes"}):
            raise ValueError("expected complete mixed contour parameters")
        metrics = mixed_boss(**parameters, depth_mm=depth_mm)
    elif operation == "sketch.contour":
        _point(parameters["start_mm"], "start_mm")
        for index, segment in enumerate(parameters["segments"]):
            _point(segment["end_mm"], f"segments[{index}].end_mm")
            if "center_mm" in segment:
                _point(segment["center_mm"], f"segments[{index}].center_mm")
        section = validate_public_contour(**parameters)
        for arc in section.segments:
            check_arc_envelope(arc, "capsule")
        metrics = capsule_boss(**parameters, depth_mm=depth_mm)
    else:
        raise ValueError("unsupported modeling plan geometry")
    for field in ("section_area_mm2", "volume_mm3", "surface_area_mm2"):
        if not math.isfinite(metrics[field]) or metrics[field] <= 0:
            raise ValueError(f"nonfinite or degenerate analytic {field}")
    if not all(math.isfinite(value) for value in metrics["centroid_mm"].values()):
        raise ValueError("nonfinite analytic centroid")
