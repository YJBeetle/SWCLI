"""Convert one literal, implicitly closed OpenSCAD polygon extrusion offline."""

import argparse
from decimal import Decimal
import json
import math
from pathlib import Path
import re
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from swcli._model_metrics import polygon_boss
from swcli.polygon_geometry import MAX_VERTICES
from swcli.sdk import check_batch, parse_batch_plan


MAX_BYTES = 4096
_NUMBER = rb"(-?[0-9]+(?:\.[0-9]+)?)"
_HEAD = re.compile(rb"\s*linear_extrude\s*\(\s*height\s*=\s*" + _NUMBER +
                   rb"\s*\)\s*polygon\s*\(\s*points\s*=\s*\[")
_POINT = re.compile(rb"\s*\[\s*" + _NUMBER + rb"\s*,\s*" + _NUMBER + rb"\s*\]\s*(,|\])")
_TAIL = re.compile(rb"\s*\)\s*;\s*")


def _mm(token):
    value = float(token)
    if (not math.isfinite(value) or Decimal(str(value)) != Decimal(token.decode("ascii"))
            or (value and value / 1000 == 0)):
        raise ValueError("dimension loses precision in JSON or underflows in native units")
    return int(value) if value.is_integer() else value


def compile_batch(source: bytes, *, unit: str):
    if unit != "mm":
        raise ValueError("expected millimeter source units")
    if len(source) > MAX_BYTES:
        raise ValueError("source exceeds 4096 bytes")
    head = _HEAD.match(source)
    if not head:
        raise ValueError("expected linear_extrude(height=D) polygon(points=[[X,Y],...]);")
    depth = _mm(head[1])
    pos = head.end()
    vertices = []
    # Consume a separator with every pair. A comma always requires another point.
    while True:
        if len(vertices) == MAX_VERTICES:
            raise ValueError(f"expected at most {MAX_VERTICES} vertices")
        point = _POINT.match(source, pos)
        if not point:
            raise ValueError("expected a literal [X,Y] point")
        vertices.append(dict(x=_mm(point[1]), y=_mm(point[2])))
        pos = point.end()
        if point[3] == b"]":
            break
    if not _TAIL.fullmatch(source, pos):
        raise ValueError("expected only the end of the polygon statement")

    profile = dict(plane="front", vertices_mm=vertices)
    # Reuse the estimator's depth bounds and simple-cycle checks without repairs.
    polygon_boss(**profile, depth_mm=depth)
    plan = [
        dict(operation="sketch.polygon", parameters=profile),
        dict(operation="feature.extrude", parameters={
            "sketch_id": {"$ref": {"step": 1, "field": "sketch.sketch_id"}}, "depth_mm": depth,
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
