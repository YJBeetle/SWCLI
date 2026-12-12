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

A separate `--view-move-trial` switch on `diagnose-drawing-exit-x64.py`
replaces `--view-preflight` in the first command. There is no workflow or
public operation enabling it. Use two new directories for every run. It
creates a new part and drawing, runs the original read-only study, then
requires both supervised workers and both CAD exits to succeed. A failed
phase stops the sequence. The move worker replays those two receipts and
checks all three position targets. A scale-only refusal does not authorize
or require changing scale.

The sole target is the generated right view, shifted right by 1 mm.
The trial requires an unobstructed landscape A4 sheet. Its conservative
test reserves the bottom 55 mm, 10 mm around the other edges and over
2 mm between the swept outline and other views. These are fixture policy
values. They do not establish printable margins for a real drawing.
A title block, named sheet format, annotations, tables, OLE objects,
pictures, sheet or format sketch geometry or an unreadable required
property blocks this experiment. There is no removal of geometry, breaking
of alignments or unlocking to make the trial pass.

The worker records the intent before one position property put, calls
EditRebuild3, checks the shift, transformed origin, outlines, unchanged
siblings, references and scale modes, and attempts one native SaveAs3 to
`drilled-plate-right-1mm.SLDDRW`. A fourth isolated CAD process must
reopen the new drawing resolved and genuinely read-only and repeat the
checks. Original hashes must match throughout. Review `matrix.json` and
each phase's worker, supervisor, admission and stderr logs. A preflight
rejection must have no move put or moved save intent. A put exception is
ambiguous and is never retried. The earlier generator saves remain separate.
The existing standalone two-phase auditor is used for the prerequisite
receipts only. The four-phase experiment has no native result yet.
