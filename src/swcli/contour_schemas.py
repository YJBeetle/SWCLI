"""Sketch-local line and arc requests and solved native observations."""


from .polygon_geometry import TOLERANCE_MM
from .sketch_loops import MAX_LOOPS, MAX_SEGMENTS


def _record(**fields):
    return dict(type="object", properties=fields, required=list(fields), additionalProperties=False)


_NUMBER = {"type": "number"}
_COORD = dict(type="number", minimum=-1e6, maximum=1e6)
POINT = _record(x=_COORD, y=_COORD)
_LINE = _record(kind=dict(type="string", enum=["line"]), end_mm=POINT)
_ARC = _record(kind=dict(type="string", enum=["arc"]), end_mm=POINT,
               center_mm=POINT, direction=dict(type="string", enum=["ccw", "cw"]))
_ARC3 = _record(kind=dict(type="string", enum=["arc3"]), through_mm=POINT, end_mm=POINT)
SEGMENTS = dict(type="array", minItems=2, maxItems=64, items={"anyOf": [_LINE, _ARC, _ARC3]})
HOLES = dict(type="array", minItems=1, maxItems=16,
             items=_record(center_mm=POINT, radius_mm=dict(type="number", exclusiveMinimum=0, maximum=1e6)))
PROFILE = dict(type="string", enum=["mixed"])
DIMENSIONS = _record(unit={"const": "millimeter"}, start_mm=POINT, segments=SEGMENTS,
                     signed_area_mm2=_NUMBER,
                     perimeter_mm=dict(type="number", exclusiveMinimum=0))
DIMENSIONS["properties"]["profile"] = PROFILE
DIMENSIONS["properties"]["holes"] = HOLES
_XY = dict(type="array", minItems=2, maxItems=2, items=_NUMBER)
_LENGTH = dict(type="number", exclusiveMinimum=0)
_RAW_LINE = _record(kind={"const": 0}, start_mm=_XY, end_mm=_XY, length_mm=_LENGTH)
_RAW_ARC = _record(kind={"const": 1}, start_mm=_XY, end_mm=_XY, length_mm=_LENGTH,
                   center_mm=_XY, radius_mm=_LENGTH, rotation={"type": "integer", "enum": [-1, 1]})
PROOF = _record(passed={"const": True}, native_closed={"const": True},
                absolute_tolerance_mm={"const": TOLERANCE_MM},
                segments=dict(type="array", minItems=2, maxItems=64, items={"anyOf": [_RAW_LINE, _RAW_ARC]}))
PROOF["properties"]["holes"] = dict(type="array", minItems=1, maxItems=16,
                                    items=_record(center_mm=_XY, radius_mm=_LENGTH))

_LOOP = _record(start_mm=POINT, segments=SEGMENTS)
_LOOP["properties"]["holes"] = HOLES
LOOPS = dict(type="array", minItems=1, maxItems=MAX_LOOPS, items=_LOOP)
LOOP_DIMENSIONS = _record(unit={"const": "millimeter"}, loops=LOOPS, area_mm2=_LENGTH, perimeter_mm=_LENGTH)
_INDEX = dict(type="integer", minimum=0, maximum=MAX_SEGMENTS - 1)
_MATCH = _record(segment_indices=dict(type="array", minItems=2, maxItems=64, items=_INDEX),
                 hole_indices=dict(type="array", maxItems=16, items=_INDEX))
LOOP_PROOF = _record(
    passed={"const": True}, native_closed={"const": True}, absolute_tolerance_mm={"const": TOLERANCE_MM},
    segments=dict(PROOF["properties"]["segments"], maxItems=MAX_SEGMENTS),
    holes=dict(PROOF["properties"]["holes"], minItems=0, maxItems=MAX_SEGMENTS),
    loops=dict(type="array", minItems=1, maxItems=MAX_LOOPS, items=_MATCH),
)
