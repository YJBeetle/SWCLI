"""Map a two-circle OpenSCAD hull to a nominal horizontal capsule, without tessellation."""

import argparse
from fractions import Fraction
import json
from pathlib import Path
import re
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from swcli._model_metrics import capsule_boss
from swcli.sdk import check_batch, parse_batch_plan


MAX_BYTES = 4096
_NUMBER = rb"(-?[0-9]+(?:\.[0-9]+)?)"
_CIRCLE = (rb"translate\s*\(\s*\[\s*" + _NUMBER + rb"\s*,\s*" + _NUMBER + rb"\s*\]\s*\)"
           rb"\s*circle\s*\(\s*r\s*=\s*" + _NUMBER + rb"\s*\)\s*;\s*")
_CAPSULE = re.compile(rb"\s*linear_extrude\s*\(\s*height\s*=\s*" + _NUMBER +
                      rb"\s*\)\s*hull\s*\(\s*\)\s*\{\s*" + _CIRCLE * 2 + rb"\}\s*")


def _mm(value):
    if abs(value) > 1_000_000:
        raise ValueError("dimension outside +/- 1e6 mm")
    number = float(value)
    if Fraction(str(number)) != value or (number and number / 1000 == 0):
        raise ValueError("dimension loses precision in JSON or underflows in native units")
    return number


def compile_batch(source: bytes, *, unit: str):
    if unit != "mm":
        raise ValueError("expected millimeter source units")
    if len(source) > MAX_BYTES:
        raise ValueError("source exceeds 4096 bytes")
    match = _CAPSULE.fullmatch(source)
    if not match:
        raise ValueError("expected one linear_extrude over a hull of two translated circle(r=...) statements")
    # Compare source decimals and derive tangent coordinates before rounding to floats.
    depth, x1, y1, r1, x2, y2, r2 = (Fraction(token.decode("ascii")) for token in match.groups())
    if r1 != r2 or r1 <= 0 or y1 != y2 or x1 == x2:
        raise ValueError("expected equal positive radii and distinct horizontally aligned centers")
    left, right = sorted((_mm(x1), _mm(x2)))
    middle = _mm(y1)
    _mm(r1)
    bottom, top = _mm(y1 - r1), _mm(y1 + r1)
    depth_mm = _mm(depth)

    # Preserve the nominal circles as true arcs, regardless of hull child order.
    profile = dict(plane="front", start_mm=dict(x=left, y=bottom), segments=[
        dict(kind="line", end_mm=dict(x=right, y=bottom)),
        dict(kind="arc", center_mm=dict(x=right, y=middle), end_mm=dict(x=right, y=top), direction="ccw"),
        dict(kind="line", end_mm=dict(x=left, y=top)),
        dict(kind="arc", center_mm=dict(x=left, y=middle), end_mm=dict(x=left, y=bottom), direction="ccw"),
    ])
    capsule_boss(**profile, depth_mm=depth_mm)
    plan = [
        dict(operation="sketch.contour", parameters=profile),
        dict(operation="feature.extrude", parameters={
            "sketch_id": {"$ref": {"step": 1, "field": "sketch.sketch_id"}}, "depth_mm": depth_mm,
        }),
    ]
    check_batch(parse_batch_plan(plan))
    return plan


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--unit", choices=["mm"], required=True)
    args = parser.parse_args(argv)
    try:
        plan = compile_batch(sys.stdin.buffer.read(MAX_BYTES + 1), unit=args.unit)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(plan, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
