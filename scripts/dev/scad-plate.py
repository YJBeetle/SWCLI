"""Read a restricted OpenSCAD difference and emit nominal circular plate parameters offline."""

import argparse
from fractions import Fraction
import json
import math
from pathlib import Path
import re
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from swcli.two_hole_plate import validate


MAX_BYTES = 4096
# Whitespace is allowed between tokens only. Every number is a literal.
_NUMBER = rb"(-?[0-9]+(?:\.[0-9]+)?)"
_TRANSLATE = rb"translate\s*\(\s*\[\s*" + rb"\s*,\s*".join([_NUMBER] * 3) + rb"\s*\]\s*\)\s*"
_BOX = (_TRANSLATE + rb"cube\s*\(\s*\[\s*" + rb"\s*,\s*".join([_NUMBER] * 3)
        + rb"\s*\]\s*,\s*center\s*=\s*true\s*\)\s*;\s*")
_HOLE = (_TRANSLATE + rb"cylinder\s*\(\s*h\s*=\s*" + _NUMBER + rb"\s*,\s*r\s*=\s*" + _NUMBER
         + rb"\s*,\s*center\s*=\s*(true|false)\s*\)\s*;\s*")
_PLATE = re.compile(rb"\s*difference\s*\(\s*\)\s*\{\s*" + _BOX + _HOLE * 2 + rb"\}\s*")


def _number(value):
    try:
        result = float(value)
    except OverflowError as exc:
        raise ValueError("number out of range") from exc
    if not math.isfinite(result) or Fraction(str(result)) != value or (value and not result / 1000):
        raise ValueError("length loses precision in JSON or underflows in metres")
    return result


def _length(token):
    value = Fraction(token.decode("ascii"))
    _number(value)
    return value


def _hole(tokens, depth):
    x, y, z, height, radius = map(_length, tokens[:5])
    bottom = z - height / 2 if tokens[5] == b"true" else z
    if bottom > 0 or bottom + height < depth:
        raise ValueError("each +Z cylinder must span the full plate thickness")
    return dict(center_mm=dict(x=_number(x), y=_number(y)), radius_mm=_number(radius))


def compile_plate(source: bytes, *, unit: str):
    if unit != "mm":
        raise ValueError("one source unit must equal one millimeter")
    if len(source) > MAX_BYTES:
        raise ValueError("source exceeds 4096 bytes")
    match = _PLATE.fullmatch(source)
    if not match:
        raise ValueError("expected a difference of a translated centered cube and two translated cylinders")
    tokens = match.groups()
    x, y, z, width, height, depth = map(_length, tokens[:6])
    if x or y or depth <= 0 or 2 * z != depth:
        raise ValueError("expected an XY-centered plate from Z=0 to positive Z=depth")
    holes = [_hole(tokens[i:i + 6], depth) for i in (6, 12)]
    # Subtracting the same two bores in reverse order gives the same geometry.
    holes.sort(key=lambda h: (h["center_mm"]["x"], h["center_mm"]["y"]), reverse=True)
    params = dict(plane="front", depth_mm=_number(depth), holes=holes,
                  lower_left_mm=dict(x=_number(-width / 2), y=_number(-height / 2)),
                  upper_right_mm=dict(x=_number(width / 2), y=_number(height / 2)))
    validate(**params)
    return params


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--unit", required=True, choices=["mm"], help="declare the source length unit")
    args = parser.parse_args(argv)
    try:
        params = compile_plate(sys.stdin.buffer.read(MAX_BYTES + 1), unit=args.unit)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(params, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
