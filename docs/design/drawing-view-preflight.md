# Generated plate view preflight

This opt-in diagnostic studies position and scale on the same generated A4
third-angle plate used by the x64 drawing exit control. It adds no public
operation, workflow dispatch, view setter, or drawing save in the reader.

Use an idle native AMD64 Windows runner with SOLIDWORKS 33.5.0, CPython 3.14
and the matching installed SWCLI wheel and pywin32. The existing supervisor
requires `RUNNER_ARCH=X64` and records `GITHUB_SHA` from the runner. Supply
absolute paths to the installed executable and trusted A4 template. Both
destinations must be new sibling directories under an existing private root.

```powershell
python -E -s scripts/ci/diagnose-drawing-exit-x64.py --view-preflight `
  --expected-image "$image" --drawing-template "$template" `
  --fixtures "$root\plate" --output "$root\view-evidence"
```

1. The generator creates and saves a new plate and drawing. Its worker and
   retained CAD handle must both exit successfully before the reader starts.
2. A fresh owned process opens both files resolved and read-only. It checks
   the active drawing, sheet, stamp, part identity and configuration, and
   compares the three named orientations with the generator. Two inventories
   must agree in values and native identities. The worker also exercises a
   stale stamp and an off-sheet position for each view.
3. Inspect `view-reader/worker.json` events `view-read` and `view-preflight`.
   Absolute targets are a 1 mm rightward move and a separate 90% scale
   relative to each current view. Positions and outlines use sheet meters.
   The target calculations run in memory. An empty `blocked_by` only means
   that the measured constraints and estimated rectangle passed this screen.
   A changed scale can affect annotations and actual view margins. No test
   here certifies printable margins, title-block clearance or persistence.
4. Check the after-close fixture digests, per-case `supervisor.json` and
   `matrix.json`. An observed frame can contain blocked targets. A nonzero
   exit remains a failed run even with a complete frame.

The screen conservatively blocks derived views, base views with dependents,
locked positions and any [alignment restrictions](https://help.solidworks.com/2025/english/api/swconst/SolidWorks.Interop.swconst~SolidWorks.Interop.swconst.swViewAlignment_e.html).
It also blocks scaling when inherited. Numeric equality with the sheet
ratio alone does not establish [UseSheetScale](https://help.solidworks.com/2021/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IView~UseSheetScale.html).

## Hosted full job

For a reviewed manual run on main, insert the steps in
`scripts/ci/windows/hosted-view.steps.yml` after the wheel install in
`solidworks-e2e`. Keep the exact workflow_dispatch, branch and full-profile
conditions. The fragment selects x64 CPython 3.14 without altering PATH,
creates an unactivated venv outside the upload root and installs the single
package-job wheel. The existing full interpreter can be 3.12. The wrapper
uses the installation's `data/templates/gb.drwdot`, verifies the loaded
packages and checks every installed wheel payload under `swcli/`.

Verify the source run and original ZIP digest separately. Extract
`swcli-v03-view-RUN_ID` into a fresh directory and retain the matching
`swcli-dist` wheel outside it. Use the auditor from the reviewed checkout.

```powershell
python -I -B scripts/ci/audit-drawing-view.py $extracted --head $commit --wheel $wheel --run-id $runId
```

The audit checks the two workers, CAD identity and exits, call boundaries,
fixture hashes, six target calculations and refusals. The reader writes
diagnostics only. The result does not authorize view editing.

## Private generated-only move trial (offline preparation)

For these private controls replace `--view-preflight` in the first command
with exactly one switch below. Use new evidence and fixture directories
for each run. Neither switch is exposed by a workflow or public operation.

* `--view-move-trial` keeps the three standard views as a refusal control.
  It evaluates the position targets, including alignment, dependencies,
  overlap and swept clearance. Even a clean three-view plan cannot open
  the drawing for writing. Expect a failed trial with the first rejection.
* `--view-single-move` generates one independent `*Right` view on a new
  drawing using [CreateDrawViewFromModelView3](https://help.solidworks.com/2020/English/api/sldworksapi/SOLIDWORKS.Interop.sldworks~SOLIDWORKS.Interop.sldworks.IDrawingDoc~CreateDrawViewFromModelView3.html)
  at (148.5, 125) mm. The worker verifies right orientation, reference
  identity and configuration, no parent or dependents, unlocked position
  and [no alignment restrictions](https://help.solidworks.com/2025/english/api/swconst/SolidWorks.Interop.swconst~SolidWorks.Interop.swconst.swViewAlignment_e.html).
  It never breaks dependencies, unlocks the view or changes scale.

The move worker requires successful generation and read-only observation
in separate supervised CAD processes, including successful native exits.
It checks both receipts and raw field types before opening a writable
drawing. A scale-only refusal is recorded separately. Repeated observations
must agree on actual scale and the original inheritance flags.

Only the single right view may move, by 1 mm to the right. The entire
swept outline must clear the bottom 55 mm and the other edges by 10 mm
on landscape A4. These distances are conservative fixture policy.
[GetProperties2](https://help.solidworks.com/2018/english/api/sldworksapi/solidworks.interop.sldworks~solidworks.interop.sldworks.isheet~getproperties2.html)
must report [swDwgTemplateNone](https://help.solidworks.com/2025/English/api/swconst/SolidWorks.Interop.swconst~SolidWorks.Interop.swconst.swDwgTemplates_e.html)
at index 1, with no available format and only an empty path or `*.drt`.
Title blocks, annotations, tables, OLE objects, pictures, sheet or format
sketch geometry and unreadable required properties block the trial.

The worker records the intent before one position property put, calls
EditRebuild3, checks the 1 mm X increments in Position and transform
translation separately, verifies the outline, references and scale modes,
and attempts one native SaveAs3 to
`drilled-plate-right-1mm.SLDDRW`. A fourth isolated CAD process must
reopen the new drawing resolved and genuinely read-only and repeat the
checks. Original hashes must match throughout. Review `matrix.json` and
each phase's worker, supervisor, admission and stderr logs. A preflight
rejection must have no move put or moved save intent. A put exception is
ambiguous and is never retried. The earlier generator saves remain separate.
For the temporary hosted `codex/v03-parallel-x64` experiment, use trusted
checkout code to replay each extracted control with its exact package job
wheel, commit and run ID. The auditor does not import code from the artifact.

```powershell
foreach ($control in @("refusal", "single")) {
  python -I -B scripts/ci/audit-drawing-view-move.py "$root\$control" `
    --control $control --head $head --wheel $wheel --run-id $runId
  if ($LASTEXITCODE) { throw "View audit failed for $control" }
}
```

The refusal requires a specific reconstructed dependency or alignment
block, no document opened in the move phase, no put, no moved save,
a failed worker and outer status 1, and three natural CAD exits of 0.
Its audit result preserves `native_matrix_success=false`. An unrelated
error cannot qualify. The positive case requires four successful phases,
one put, one rebuild, one new native save and a fresh read-only reopen.
The audit checks the trace, raw observations and independent file digests.
Both private controls ran on Windows x64 in
[run 48998737128](https://github.com/YJBeetle/SWCLI/actions/runs/48998737128).
The [public commands](drawing-view-public.md) have their own verification
entry point and use same-session generation for edits.
