# Check plate view outlines offline

Use Python 3.9+ on a successful worker JSON from the
[plate view diagnostic](drawing-view-preflight.md). Run from the repository
root. The second command adds one hypothetical shift to the same report.

```sh
p=refusal/evidence/view-reader/worker.json
python -I scripts/dev/check-drawing-layout.py "$p"
python -I scripts/dev/check-drawing-layout.py "$p" --translate "Drawing View3" -50 0
```

The script reads one file and prints JSON on stdout. It shares the
[view comparison](drawing-view-comparison.md) checks for original identity,
generator or read-only stage, sheet units, names and roles. Pass the full
worker report including each view's `outline`. A generator records pre-save
geometry. A reader measures the original drawing. A reopen measures the saved
copy. The script uses reported digests without opening the CAD files.

## Reading a result

* `width_mm` and `height_mm` come from sheet properties at zero-based indices
  5 and 6. Inputs are meters in sheet coordinates. View scale has already
  been applied to the outline.
* Under `observed`, each `outline_mm` is [left, bottom, right, top]. The
  paper spans [0, width] × [0, height]. Negative `edge_clearance_mm` values
  identify overruns, enumerated in `outside_edges`. Exactly flush is inside.
* Each unordered pair has a shortest Euclidean distance between the closed
  rectangles. For a diagonal separation this is the corner-to-corner distance.
  Both edge or corner contact (`touching`) and positive-area intersection
  (`overlapping`) give zero. Only positive-area intersection sets
  `any_overlap`. `minimum_pair_gap_mm` is null for a lone view.
* `hypothetical` is present only for a requested translation. The tool adds
  the two signed millimeter offsets to one exact named rectangle, holds every
  other outline fixed and repeats the measurements. No tolerance or minimum
  acceptable gap is assumed. Tiny nonzero differences can reflect input
  precision.

Exit 0 means measurements are available, including layouts with overlaps or
overruns. Invalid input, missing observations, unknown names or multiple
translations return 2 without a partial report. The tool cannot assess model
entity intersections, annotation collisions, margins, title block clearance
or printability. It ignores native constraints for the hypothetical geometry.
Derived or aligned views may resist a move or move together in SOLIDWORKS.
No CAD command runs and no permission to move a view is inferred.

## Checks against archived workers

[Run 48998737128](https://github.com/YJBeetle/SWCLI/actions/runs/48998737128)
provided the [outlines](../../tests/data/drawing-outlines-48998737128.json)
paired by case and view name with the [worker excerpts](../../tests/data/drawing-view-48998737128.json).
The three views fit within 297 × 210 mm. The nearest pair is about 37.6 mm
apart. Moving Drawing View3 left 50 mm in the example would overlap Drawing
View1. This is a synthetic rectangle shift only. On the independent single
view, a 1 mm rightward shift matches the saved copy's measured outline to
within 0.000000001 mm. That observation is specific to this fixture.
