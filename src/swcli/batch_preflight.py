"""Bounded numeric policy for plans, not a SOLIDWORKS feasibility claim.

No transport, paths, live context or receipts. Decoded objects cannot preserve
original JSON tokens; only decode_plan_json can check those tokens.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from fractions import Fraction
import json
import math

from ._model_metrics import capsule_boss, polygon_boss, rectangle_boss
from .contour_geometry import validate_public_contour
from .polygon_geometry import TOLERANCE_MM

MAX_PLAN_BYTES = 1024 * 1024
MAX_MM = 1e6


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


def _millimetres(value: object, label: str) -> float:
    if type(value) not in (int, float):
        raise ValueError(f"{label} must be numeric (not bool or text)")
    try:
        number = float(value)
    except OverflowError as exc:
        raise ValueError(f"{label} is outside the numeric range") from exc
    if not math.isfinite(number) or number != value:
        raise ValueError(f"{label} cannot be represented without numeric loss")
    if abs(number) > MAX_MM:
        raise ValueError(f"{label} must be within +/- 1e6 mm working domain")
    native = number / 1000
    if number and not native:
        raise ValueError(f"{label}: nonzero millimetres underflow in metres")
    if math.ulp(native) * 1000 > TOLERANCE_MM:
        raise ValueError(f"{label}: native units cannot resolve the observation tolerance")
    return number


def _dimension(value: object, label: str) -> float:
    number = _millimetres(value, label)
    if number <= 2 * TOLERANCE_MM:
        raise ValueError(f"{label} must be within (2e-6, 1e6] mm")
    return number


def _point(point, label):
    for axis in ("x", "y"):
        _millimetres(point[axis], f"{label}.{axis}")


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
    elif operation == "sketch.contour":
        if "profile" in parameters or "holes" in parameters:
            raise ValueError("mixed contours are not supported by capsule batch estimates")
        _point(parameters["start_mm"], "start_mm")
        for index, segment in enumerate(parameters["segments"]):
            _point(segment["end_mm"], f"segments[{index}].end_mm")
            if "center_mm" in segment:
                _point(segment["center_mm"], f"segments[{index}].center_mm")
        section = validate_public_contour(**parameters)
        # Check full circle envelopes conservatively, not just arc endpoints.
        # Compare exact decimal squared distances: hypot() can round a slightly
        # oversized radius down to the boundary. Both endpoints matter when
        # their radii differ within the existing contour observation tolerance.
        for arc in section.segments:
            if arc.center is not None:
                center = tuple(Fraction(str(value)) for value in arc.center)
                radius_squared = max(sum((Fraction(str(value)) - origin) ** 2
                                         for value, origin in zip(point, center))
                                     for point in (arc.start, arc.end))
                for coordinate in center:
                    room = int(MAX_MM) - abs(coordinate)
                    if room < 0 or radius_squared > room ** 2:
                        raise ValueError("capsule arc envelope exceeds +/- 1e6 mm working domain")
        metrics = capsule_boss(**parameters, depth_mm=depth_mm)
    else:
        raise ValueError("unsupported modeling plan geometry")
    for field in ("section_area_mm2", "volume_mm3", "surface_area_mm2"):
        if not math.isfinite(metrics[field]) or metrics[field] <= 0:
            raise ValueError(f"nonfinite or degenerate analytic {field}")
    if not all(math.isfinite(value) for value in metrics["centroid_mm"].values()):
        raise ValueError("nonfinite analytic centroid")
