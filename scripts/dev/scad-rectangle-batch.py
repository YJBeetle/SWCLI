"""Private offline experiment mapping one centered OpenSCAD prism to a batch."""

import argparse
from decimal import Decimal
import json
import math
import re
import sys

MAX_BYTES = 4096
_NUMBER = rb"[0-9]+(?:\.[0-9]+)?"
_NAME = rb"[A-Za-z][A-Za-z0-9_]{0,31}"
_VALUE = rb"(?:" + _NUMBER + rb"|" + _NAME + rb")"
_DEFINITION = re.compile(rb"\s*(" + _NAME + rb")\s*=\s*(" + _NUMBER + rb")\s*")
_RESERVED = set(b"true false undef if else for let each assert echo intersection_for module function "
                b"include use assign square linear_extrude".split())

# Keep token boundaries intact. Removing whitespace first would accept e.g. "1 0".
_PRISM = re.compile(
    rb"\s*linear_extrude\s*\(\s*height\s*=\s*(?P<depth>" + _VALUE + rb")\s*\)"
    rb"\s*square\s*\(\s*\[\s*(?P<width>" + _VALUE + rb")\s*,\s*"
    rb"(?P<height>" + _VALUE + rb")\s*\]\s*,\s*center\s*=\s*true\s*\)\s*;\s*"
)


def _mm(token):
    value = float(token)
    if not math.isfinite(value) or value / 2000 <= 0:
        raise ValueError("expected a positive dimension representable in native units")
    if Decimal(str(value)) != Decimal(token.decode("ascii")):
        raise ValueError("dimension loses precision in the JSON number round trip")
    return value


def _constants(declarations, overrides):
    values = {}
    for declaration in declarations:
        match = _DEFINITION.fullmatch(declaration)
        if not match or match[1] in _RESERVED:
            raise ValueError("expected a named millimeter constant with a decimal literal")
        name, token = match.groups()
        if name in values:
            raise ValueError("duplicate constant: " + name.decode("ascii"))
        values[name] = _mm(token)

    seen = set()
    for override in overrides:
        if not isinstance(override, str) or len(override) > MAX_BYTES or not override.isascii():
            raise ValueError("expected ASCII NAME=VALUE, at most 4096 bytes")
        match = _DEFINITION.fullmatch(override.encode("ascii"))
        if not match or match[1] not in values:
            raise ValueError("expected NAME=VALUE for a declared constant")
        name, token = match.groups()
        if name in seen:
            raise ValueError("duplicate override: " + name.decode("ascii"))
        seen.add(name)
        values[name] = _mm(token)
    return values


def compile_batch(source: bytes, *, unit: str, overrides=()):
    if unit != "mm":
        raise ValueError("one source unit must equal one millimeter")
    if len(source) > MAX_BYTES:
        raise ValueError("source exceeds 4096 bytes")
    statements = source.rstrip().split(b";")
    if not 2 <= len(statements) <= 5 or statements[-1]:
        raise ValueError("expected up to three declarations and one terminated extrusion")
    constants = _constants(statements[:-2], overrides)
    match = _PRISM.fullmatch(statements[-2] + b";")
    if not match:
        raise ValueError("expected only linear_extrude(height=D) square([W,H],center=true);")
    dimensions = {}
    used = set()
    for key, token in match.groupdict().items():
        if token in constants:
            used.add(token)
            dimensions[key] = constants[token]
        elif token[:1].isdigit():
            dimensions[key] = _mm(token)
        else:
            raise ValueError("undefined constant: " + token.decode("ascii"))
    if used != constants.keys():
        raise ValueError("all constants must be used in the extrusion")
    return [
        {"operation": "sketch.rectangle", "parameters": {
            "plane": "front", "width_mm": dimensions["width"], "height_mm": dimensions["height"],
        }},
        {"operation": "feature.extrude", "parameters": {
            "sketch_id": {"$ref": {"step": 1, "field": "sketch.sketch_id"}},
            "depth_mm": dimensions["depth"],
        }},
    ]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--unit", choices=["mm"], required=True, help="declare the source length unit")
    parser.add_argument("-D", "--define", action="append", default=[], metavar="NAME=VALUE",
                        help="override a declared millimeter constant once")
    args = parser.parse_args(argv)
    try:
        plan = compile_batch(sys.stdin.buffer.read(MAX_BYTES + 1), unit=args.unit, overrides=args.define)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(plan, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
