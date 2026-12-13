"""Resolve named millimetre constants in one restricted two-hole plate, offline."""

import argparse
from decimal import Decimal
import json
from pathlib import Path
import re
import runpy
import sys

DEV = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.insert(0, str(DEV.parents[1] / "src"))

# Only these repository scripts are loaded. Source and overrides are untrusted data.
rectangle = runpy.run_path(str(DEV / "scad-rectangle-batch.py"))
plate = runpy.run_path(str(DEV / "scad-plate.py"))
MAX_BYTES = plate["MAX_BYTES"]
MAX_CONSTANTS = 16
_RESERVED = {b"difference", b"translate", b"cube", b"cylinder"}

# Extend only numeric slots. Keep exactly the original token boundaries, call
# order, flags and punctuation. Re-parse the resolved bytes with the original.
_VALUE = rb"(-?(?:" + rectangle["_NUMBER"] + rb"|" + rectangle["_NAME"] + rb"))"
_TEMPLATE = re.compile(plate["_PLATE"].pattern.replace(plate["_NUMBER"], _VALUE))


def compile_plate(source: bytes, *, unit: str, overrides=()):
    if len(source) > MAX_BYTES:
        raise ValueError(f"source exceeds {MAX_BYTES} bytes")
    # Exactly three terminated statements inside difference, after declarations.
    parts = source.split(b";")
    declarations = parts[:-4]
    if not 1 <= len(declarations) <= MAX_CONSTANTS:
        raise ValueError(f"expected 1 to {MAX_CONSTANTS} declarations before difference")
    constants = rectangle["_constants"](declarations, ())
    if constants.keys() & _RESERVED:
        raise ValueError("plate module names cannot be used as constants")
    body = b";".join(parts[-4:])
    match = _TEMPLATE.fullmatch(body)
    if not match:
        raise ValueError("expected a centered cube minus two translated cylinders")
    default = _resolve(match, constants, unit)
    if not overrides:
        return default
    return _resolve(match, rectangle["_constants"](declarations, overrides), unit)


def _resolve(match, constants, unit):
    body = match.string
    used = set()
    resolved = bytearray()
    cursor = 0
    for index, token in enumerate(match.groups(), 1):
        if token in (b"true", b"false"):
            continue
        name = token.lstrip(b"-")
        if name[:1].isdigit():
            continue
        if name not in constants:
            raise ValueError("undefined constant: " + name.decode("ascii"))
        used.add(name)
        start, end = match.span(index)
        resolved.extend(body[cursor:start])
        if token.startswith(b"-"):
            resolved.extend(b"-")
        # _constants verified the original decimal round trip. Expand any
        # exponent in the float's spelling to the converter's literal syntax.
        resolved.extend(format(Decimal(str(constants[name])), "f").encode("ascii"))
        cursor = end
    resolved.extend(body[cursor:])
    if used != constants.keys():
        raise ValueError("unused constant: " + min(constants.keys() - used).decode("ascii"))
    return plate["compile_plate"](bytes(resolved), unit=unit)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--unit", required=True, choices=["mm"])
    parser.add_argument("-D", "--define", action="append", default=[], metavar="NAME=VALUE",
                        help="override one declared positive millimetre constant once")
    args = parser.parse_args(argv)
    try:
        params = compile_plate(sys.stdin.buffer.read(MAX_BYTES + 1),
                               unit=args.unit, overrides=args.define)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(params, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
