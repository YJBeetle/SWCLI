# Compare generated drawing views offline

Run this developer tool with Python 3.9 or later and the worker JSON files from
the [plate preflight](drawing-view-preflight.md). It needs only the standard
library. It reads both reports and writes JSON to stdout. No CAD process,
network, original drawing or output directory is required.

```sh
e=single/evidence
python -I scripts/dev/compare-drawing-views.py "$e/generate/worker.json" "$e/view-reader/worker.json"
python -I scripts/dev/compare-drawing-views.py "$e/view-reader/worker.json" "$e/view-reopen/worker.json"
e=refusal/evidence
python -I scripts/dev/compare-drawing-views.py "$e/generate/worker.json" "$e/view-reader/worker.json"
```

Each argument must identify one completed worker. The generator supplies the
pre-save frame from `three-standard-views` or `single-right-view`. The reader
supplies `view-preflight.snapshot`. The independent reopen supplies
`moved-read-only.frame` and a matching moved-artifact digest. A writer's
in-memory frame is ineligible.

The comparison uses the original drawing filename and SHA-256 plus the exact
sheet name. A saved copy can have a different digest when it carries the same
original identity. The tool matches views by exact name and requires a unique
matching orientation role, independent of array order. It rejects missing or
extra views, ambiguous labels, unresolved base links, cycles, invalid units
and inconsistent ratios. It never pairs views by proximity. Inputs are limited
to the named plate workflow and its single sheet. The digest values come from
the reports. Verify the artifact chain separately before relying on them.

* `delta_mm` gives signed after-minus-before sheet X and Y in millimeters.
* `changes` lists before and after values for changed scale pairs, model paths,
  referenced configurations and observed constraints. Paths compare literally.
  A path difference can reflect a relocated fixture. The tool does not inspect
  model contents or infer whether two paths point to the same file.
* `base` is the parent view name or null for a measured independent view.
  `dependent_count`, native type, alignment code, position lock, sheet and
  parent scale flags, and decimal scale come from the two read-only stages.
  `unobserved` lists fields absent from the generator. Missing observations
  cannot establish stability or change.

Exit 0 means the comparison was possible, including when differences exist.
Exit 2 reports invalid input on stderr without a partial comparison. This
report gives no permission to edit a view and does not certify a CAD exit,
drawing geometry, annotation layout or print readiness.

## Regression evidence

[Run 48998737128](https://github.com/YJBeetle/SWCLI/actions/runs/48998737128)
supplied five worker reports. The [test excerpts](../../tests/data/drawing-view-48998737128.json)
preserve the input fields used here and the SHA-256 of each full worker file.
The generator-to-reader comparisons measured zero displacement and no change
in scale pair or source reference for both the single view and all three
standard views. The refusal case contributes only its successful generation
and read stages. For the independent single-view reopen, Drawing View1 moved
by `[1.0, 0.0]` mm with no other reported changes. Changes to constraints,
scale and references in the unit tests are synthetic.
