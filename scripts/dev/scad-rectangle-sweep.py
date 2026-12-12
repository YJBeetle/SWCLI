"""Compare an explicit list of named rectangle variants against the source defaults offline."""

import argparse
import json
from pathlib import Path
import runpy
import sys

DEV = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.insert(0, str(DEV.parents[1] / "src"))

from swcli._model_metrics import rectangle_boss
from swcli.sdk import check_batch, parse_batch_plan

# Only load this fixed sibling converter. Neither input is Python or an import path.
converter = runpy.run_path(str(DEV / "scad-rectangle-batch.py"))
MAX_SOURCE = converter["MAX_BYTES"]
MAX_VARIANTS = 64
MAX_BYTES = 64 * 1024


class _Object(list):
    """Keep key pairs until we know which variant contains a duplicate."""


class _Number(str):
    """Keep the original token for the converter's decimal round-trip check."""


def _fields(raw):
    if type(raw) is not _Object:
        raise ValueError("expected a JSON object")
    result = {}
    for key, value in raw:
        if key in result:
            raise ValueError(f"duplicate key {ascii(key)}")
        result[key] = value
    return result


def _estimate(plan):
    steps = parse_batch_plan(plan)
    checked = check_batch(steps)
    sketch, boss = steps
    if (sketch.operation, boss.operation) != ("sketch.rectangle", "feature.extrude"):
        raise ValueError("expected a rectangle and referenced extrusion")
    metrics = rectangle_boss(**sketch.parameters, depth_mm=boss.parameters["depth_mm"])
    return dict(plan=plan, batch_check=checked, estimate=metrics)


def _delta(values, baseline):
    result = {key: values[key] - baseline[key]
              for key in ("section_area_mm2", "volume_mm3", "surface_area_mm2")}
    result["centroid_mm"] = {axis: values["centroid_mm"][axis] - baseline["centroid_mm"][axis]
                             for axis in "xyz"}
    return result


def compare(source: bytes, variants: bytes, *, unit: str):
    if len(variants) > MAX_BYTES:
        raise ValueError(f"variants exceed {MAX_BYTES} bytes")
    try:
        plan = converter["compile_batch"](source, unit=unit)
        declarations = source.rstrip().split(b";")[:-2]
        defaults = converter["_constants"](declarations, ())
        if not defaults:
            raise ValueError("declare at least one named constant")
        baseline = _estimate(plan)
    except ValueError as exc:
        raise ValueError(f"baseline: {exc}") from exc
    baseline["parameters"] = {name.decode("ascii"): value for name, value in defaults.items()}
    rows = json.loads(variants.decode("utf-8-sig"), object_pairs_hook=_Object,
                      parse_int=_Number, parse_float=_Number, parse_constant=_Number)
    if type(rows) is not list or not 1 <= len(rows) <= MAX_VARIANTS:
        raise ValueError(f"expected a list of 1 to {MAX_VARIANTS} variants")

    seen = set()
    results = []
    for index, raw in enumerate(rows, 1):
        where = f"variant {index}"
        try:
            row = _fields(raw)
            name = row.get("name")
            if (type(name) is not str or not 1 <= len(name) <= 64
                    or name != name.strip() or not name.isprintable()):
                raise ValueError("expected a printable name of 1 to 64 characters without outer spaces")
            where += f" ({name})"
            if name in seen:
                raise ValueError("duplicate variant name")
            seen.add(name)
            if set(row) != {"name", "parameters"}:
                raise ValueError("expected only name and parameters")
            overrides = _fields(row["parameters"])
            if not 1 <= len(overrides) <= 3:
                raise ValueError("expected 1 to 3 overrides")
            params = baseline["parameters"].copy()
            definitions = []
            for key, value in overrides.items():
                if key not in baseline["parameters"]:
                    raise ValueError(f"unknown parameter {ascii(key)}")
                if type(value) is not _Number:
                    raise ValueError(f"{key}: expected a JSON number")
                definition = f"{key}={value}"
                try:
                    # Validate each token before converting to float or combining overrides.
                    resolved = converter["_constants"](declarations, [definition])
                    params[key] = resolved[key.encode("ascii")]
                except ValueError as exc:
                    raise ValueError(f"{key}: {exc}") from exc
                definitions.append(definition)
            where += " [" + ", ".join(overrides) + "]"
            plan = converter["compile_batch"](source, unit=unit, overrides=definitions)
            outcome = _estimate(plan)
            results.append(dict(name=name, parameters=params, **outcome,
                                delta=_delta(outcome["estimate"], baseline["estimate"])))
        except ValueError as exc:
            raise ValueError(f"{where}: {exc}") from exc
    return dict(action="scad.rectangle-sweep", offline=True, executed=False, measured=False,
                unit=unit, baseline=baseline, variants=results)


def _read(path, limit):
    if path == "-":
        return sys.stdin.buffer.read(limit + 1)
    with Path(path).open("rb") as stream:
        return stream.read(limit + 1)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--unit", choices=["mm"], required=True)
    parser.add_argument("source", help="restricted parameterized SCAD file or -")
    parser.add_argument("variants", nargs="?", default="-", help="UTF-8 JSON list (default stdin)")
    args = parser.parse_args(argv)
    if args.source == args.variants == "-":
        parser.error("only one input may use stdin")
    try:
        report = compare(_read(args.source, MAX_SOURCE), _read(args.variants, MAX_BYTES), unit=args.unit)
        output = json.dumps(report, allow_nan=False, indent=2)
    except (ValueError, TypeError, OverflowError, RecursionError, OSError) as exc:
        print(f"Cannot compare rectangle variants: {exc}", file=sys.stderr)
        return 2
    print(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
