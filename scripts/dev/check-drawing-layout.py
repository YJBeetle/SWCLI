"""Measure sheet-space view rectangles offline and optionally translate one rectangle."""

import argparse
from decimal import Decimal
from itertools import combinations
import json
from pathlib import Path
import runpy
import sys


# Keep exactly the same worker, unit and identity checks as the snapshot comparison.
snapshot = runpy.run_path(str(Path(__file__).with_name("compare-drawing-views.py")))
require = snapshot["require"]
number = snapshot["number"]


def mm(meters):
    return Decimal(str(number(meters))) * 1000


def measure(boxes, width, height):
    bounds = []
    for name, (left, bottom, right, top) in boxes.items():
        margins = dict(left=left, bottom=bottom, right=width - right, top=height - top)
        bounds.append({
            "view": name,
            "outline_mm": [left, bottom, right, top],
            "edge_clearance_mm": margins,
            "outside_edges": [edge for edge, value in margins.items() if value < 0],
        })
    pairs = []
    for (a, first), (b, second) in combinations(boxes.items(), 2):
        # Signed separation along each axis. Both must be negative for area overlap.
        dx, dy = (max(first[i], second[i]) - min(first[i + 2], second[i + 2])
                  for i in (0, 1))
        gap = (max(0, dx) ** 2 + max(0, dy) ** 2)
        relation = "separated" if gap else "touching" if max(dx, dy) == 0 else "overlapping"
        pairs.append({"views": [a, b], "relation": relation,
                      "gap_mm": Decimal(gap).sqrt()})
    return {
        "views": bounds,
        "pairs": pairs,
        "minimum_pair_gap_mm": min((pair["gap_mm"] for pair in pairs), default=None),
        "any_outside": any(row["outside_edges"] for row in bounds),
        "any_overlap": any(pair["relation"] == "overlapping" for pair in pairs),
    }


def layout(worker, move=None):
    (_, _, sheet_name), digest, views = snapshot["frame_from_worker"](worker)
    case = worker["case"]
    event = next(e for e in worker["events"] if e["event"] in snapshot["EVENTS"][case])
    field = {"generate": "result", "view-reader": "snapshot", "view-reopen": "frame"}[case]
    props = event[field]["sheet"]["properties"]
    require(isinstance(props, list) and len(props) == 8, "missing sheet properties")
    width, height = map(mm, props[5:7])
    require(min(width, height) > 0, "nonpositive sheet dimensions")
    roles = {row["role"] for row in views.values()}
    require(roles in ({"right"}, {"front", "right", "top"}), "incomplete plate inventory")
    if case == "generate":
        expected = 1 if event["event"] == "single-right-view" else 3
        require(len(views) == expected, "generator inventory mismatch")

    boxes = {}
    for name, row in views.items():
        outline = row["outline"]
        require(isinstance(outline, list) and len(outline) == 4, "expected four outline values")
        left, bottom, right, top = map(mm, outline)
        require(left < right and bottom < top, f"degenerate outline for {name!r}")
        boxes[name] = (left, bottom, right, top)

    report = {
        "scope": "axis-aligned sheet-space view outlines only",
        "not_assessed": ["model entities", "annotations", "printable area", "native move feasibility"],
        "case": case, "drawing_sha256": digest, "sheet": sheet_name,
        "width_mm": width, "height_mm": height,
        "observed": measure(boxes, width, height),
    }
    if move is not None:
        name, x, y = move
        require(name in boxes, "expected exact view name on the measured sheet")
        dx, dy = Decimal(str(number(x))), Decimal(str(number(y)))
        translated = tuple(v + d for v, d in zip(boxes[name], (dx, dy, dx, dy)))
        require(translated[2] - translated[0] == boxes[name][2] - boxes[name][0]
                and translated[3] - translated[1] == boxes[name][3] - boxes[name][1],
                "translation exceeds numeric precision")
        boxes[name] = translated
        report["hypothetical"] = {"view": name, "translation_mm": [dx, dy],
                                  **measure(boxes, width, height)}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("worker", type=Path)
    parser.add_argument("--translate", nargs=3, metavar=("VIEW", "DX_MM", "DY_MM"),
                        action="append", help="one exact view name and signed millimeter offsets")
    args = parser.parse_args()
    try:
        move = None
        if args.translate:
            require(len(args.translate) == 1, "only one translation is supported")
            name, dx, dy = args.translate[0]
            move = name, float(dx), float(dy)
        worker = json.loads(args.worker.read_text(encoding="utf-8-sig"),
                            object_pairs_hook=snapshot["unique_fields"])
        print(json.dumps(layout(worker, move), indent=2, default=float, allow_nan=False))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError) as exc:
        print(f"Cannot check drawing layout: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
