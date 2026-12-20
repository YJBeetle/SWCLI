"""Estimate an isolated front-plane boss from a checked batch, without execution."""

import argparse
import json
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from swcli._model_metrics import capsule_boss, mixed_boss, polygon_boss, rectangle_boss
from swcli.cli import _read_batch
from swcli.sdk import check_batch


def estimate(plan):
    # Read exactly once. Use batch-check's strict parser, with no path translation.
    steps = _read_batch(argparse.Namespace(command="batch-check", plan=plan, request_id=None))
    check = check_batch(steps)
    operations = [step.operation for step in steps]
    estimators = {"sketch.rectangle": rectangle_boss, "sketch.polygon": polygon_boss,
                  "sketch.contour": mixed_boss if steps[0].parameters.get("profile") == "mixed" else capsule_boss}
    estimator = estimators.get(operations[0])
    if estimator is None or operations[1:2] != ["feature.extrude"]:
        raise ValueError("expected a front rectangle, polygon, capsule or mixed contour and its referenced extrusion")
    metrics = estimator(**steps[0].parameters, depth_mm=steps[1].parameters["depth_mm"])
    return {
        "action": "batch.estimate",
        "offline": True,
        "executed": False,
        "measured": False,
        "batch_check": check,
        "estimate": metrics,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", nargs="?", default="-", help="UTF-8 batch JSON path or - for stdin")
    args = parser.parse_args(argv)
    try:
        output = json.dumps(estimate(args.plan), allow_nan=False)
    except (ValueError, TypeError, OverflowError, RecursionError, OSError) as exc:
        print(f"Cannot estimate batch: {exc}", file=sys.stderr)
        return 2
    print(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
