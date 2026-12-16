"""Prepare public two-hole plate arguments and analytic estimates offline."""

import argparse
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from swcli._model_metrics import two_hole_plate
from swcli.cli import _strict_json
from swcli.operation_schemas import validate_operation_request
from swcli.two_hole_plate import OPERATION


MAX_BYTES = 1024 * 1024


def _checked_float(token):
    value = float(token)
    try:
        original = Decimal(token)
    except InvalidOperation as exc:
        raise ValueError("plate number is outside the decimal range") from exc
    if not original.is_finite() or original != Decimal(str(value)):
        raise ValueError("plate number changes value on JSON float round-trip")
    if original and value / 1000 == 0:
        raise ValueError("nonzero millimetre value underflows in metres")
    return value


def symmetric_parameters(values):
    """Expand a centered pattern without rounding a design dimension to fit."""
    fields = {"width_mm", "height_mm", "pitch_mm", "diameter_mm", "depth_mm"}
    if set(values) != fields or any(type(v) not in (int, float) or not 0 < v <= 200
                                    for v in values.values()):
        raise ValueError("expected five positive plate dimensions in millimetres")

    def half(key):
        value = values[key]
        return _checked_float(str(Decimal(str(value)) / 2))

    x, y = half("width_mm"), half("height_mm")
    center, radius = half("pitch_mm"), half("diameter_mm")
    return dict(plane="front", lower_left_mm=dict(x=-x, y=-y), upper_right_mm=dict(x=x, y=y),
                holes=[dict(center_mm=dict(x=c, y=0), radius_mm=radius) for c in (center, -center)],
                depth_mm=values["depth_mm"])


def plan_plate(raw, *, symmetric=False):
    if len(raw) > MAX_BYTES:
        raise ValueError("plate parameters exceed 1 MiB")
    text = raw.decode("utf-8-sig")
    params = _strict_json(text)
    # Re-read original tokens before rounded coordinates can pass a boundary check.
    json.loads(text, parse_float=_checked_float)
    if not isinstance(params, dict):
        raise ValueError("expected one feature.two-hole-plate parameters object")
    if symmetric:
        params = symmetric_parameters(params)
    # Validate with format-only context. No live credentials are accepted or emitted.
    validate_operation_request(OPERATION, params, document_id="d-000000",
                               lease_id="l-000000000000", expected_update_stamp=0)
    estimate = two_hole_plate(**params)
    argv = ["feature", "two-hole-plate", "--plane", params["plane"]]
    for field in ("lower_left_mm", "upper_right_mm", "holes", "depth_mm"):
        argv.extend(["--" + field.replace("_", "-"), json.dumps(params[field], allow_nan=False)])
    return {
        "offline": True, "executed": False, "measured": False,
        "operation": OPERATION, "parameters": params, "cli_args": argv,
        "estimate": estimate,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parameters", nargs="?", default="-", help="UTF-8 JSON path or - for stdin")
    parser.add_argument("--symmetric", action="store_true", help="use centered width, height, pitch, diameter and depth in mm")
    args = parser.parse_args(argv)
    try:
        if args.parameters == "-":
            raw = sys.stdin.buffer.read(MAX_BYTES + 1)
        else:
            with open(args.parameters, "rb") as stream:
                raw = stream.read(MAX_BYTES + 1)
        output = json.dumps(plan_plate(raw, symmetric=args.symmetric), allow_nan=False)
    except (ValueError, TypeError, OverflowError, RecursionError, OSError) as exc:
        print(f"Cannot plan plate: {exc}", file=sys.stderr)
        return 2
    print(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
