# Inspect, move or scale one right view

On native Windows with an owned, hidden SOLIDWORKS 33.5.0 host, a session
can insert one right view of a freshly generated drilled plate, read its
position, then choose **one edit**. Move shifts the view by +1 mm along
sheet X. Scale changes the view from inherited 2:1 to independent 1:1
and keeps the sheet at 2:1. Coordinates and outlines are in meters.
Each edit rebuilds and verifies the drawing in memory.
Save it separately under a new path to retain the original.

## Generate the pair

Use an empty daemon, the same endpoint and one explicit session for the entire
sequence. Run each line as `swcli --session plate-demo … --json`. Stop on any
failure. Substitute the returned document IDs (`document.document_id`),
sketch IDs (`sketch.sketch_id`), lease (`lease.lease_id`) and current stamps
(`document.update_stamp`). Use absolute local paths. The filenames are free.
The tested template for the private trial was the installation's
`data/templates/gb.drwdot`.

```text
document create --type part
sketch rectangle --plane front --width-mm 40 --height-mm 30 --document PART
feature extrude RECTANGLE --depth-mm 8 --document PART
sketch circle --plane front --center-x-mm -8 --center-y-mm -3 --radius-mm 2 --document PART
feature cut-extrude FIRST_CIRCLE --through-all --document PART
sketch circle --plane front --center-x-mm 10 --center-y-mm 5 --radius-mm 3 --document PART
feature cut-extrude SECOND_CIRCLE --through-all --document PART
document save-as PART_PATH --document PART
document close --document PART
document open PART_PATH --read-only --mode resolved
document create --type drawing --template TEMPLATE_PATH --projection third-angle
document lease acquire --document DRAWING --ttl-seconds 600
drawing view insert REOPENED_PART --document DRAWING --lease LEASE --if-update-stamp BLANK_STAMP
document save-as ORIGINAL_PATH --document DRAWING --lease LEASE
drawing view position REOPENED_PART --document DRAWING --lease LEASE --if-update-stamp SAVED_STAMP
drawing view move REOPENED_PART --sheet "SHEET" --view "VIEW" --snapshot-id SNAPSHOT --document DRAWING --lease LEASE --if-update-stamp SAVED_STAMP
document save-as NEW_PATH --document DRAWING --lease LEASE
document close --document DRAWING --lease LEASE
```

To scale the view, replace the `drawing view move` line above with this command.

```text
drawing view scale REOPENED_PART --sheet "SHEET" --view "VIEW" --snapshot-id SNAPSHOT --document DRAWING --lease LEASE --if-update-stamp SAVED_STAMP
```

Scale takes no ratio parameter. It writes `ScaleDecimal` once, rebuilds,
and verifies a view center of (148.5, 125) mm and an outline of
(140.3, 105.8, 156.7, 144.2) mm. On success, `scale_ratio` is `[1, 1]`
and both `use_sheet_scale` and `use_parent_scale` are false. The same
values must be present in a read-only position query after saving and
reopening. The [private scale trial](../verification/drawing-view-scale-trial.md)
records the reference geometry and native behavior.

Use the exact `sheet`, `view` and `snapshot_id` from the last position
response. A new position request replaces the ticket, which expires after 120
seconds and is tied to this lease and pair. Avoid intervening commands.
Close the source if still open. To check the saved output in a fresh daemon,
open the part then the new drawing with `--mode resolved --read-only`, acquire
a drawing lease and use `drawing view position` with the new IDs and stamp.
Matching read-only pairs return no ticket. Geometry alone cannot prove their
creation history or authorize edits.

SDK methods are `client.drawing.view.insert`, `.position`, `.move` and `.scale`.
All take keyword arguments `source_document_id`, `document_id`, `lease_id`
and `expected_update_stamp`. Move and scale also take `sheet`, `view` and
`snapshot_id`. MCP tool `execute` uses `drawing.view.insert`,
`drawing.view.position`, `drawing.view.move` or `drawing.view.scale` as the operation.
Pass `source_document_id` and any edit fields in `parameters`, with session,
document, lease and stamp in the request context.

## Boundaries and verification

The active single-sheet A4 drawing must be blank before insertion.
Before the single creation call, the worker reads
[GetModelViewNames](https://help.solidworks.com/2024/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IModelDoc2~GetModelViewNames.html)
from the paired part. It requires exactly one occurrence of either
`*Right` or `*右视` across the entire list. It verifies the right and front
[standard rotations](https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IModelDoc2~GetStandardViewRotation.html)
using IDs 4 and 1. It passes the exact returned name without translating,
indexing by position or retrying. Trace records include the matching
standard names and both rotations and exclude user-defined names.

The read-only Chinese VM probe for product `7c1e4d3e` observed `*右视`
and both expected rotations. Its `GetNamedViewRotation` returned nine
zeros for each of ten names, so this operation does not use that getter.
The probe archive SHA-256 was
`e38f63d7b2f95bf0394bfbb58b88f1f2d651f31ad97e1eacdfb52aafdb422b92`.
The probe did not insert or move a view.

The initial selection must be empty. In
[run 49016811463](https://github.com/YJBeetle/SWCLI/actions/runs/49016811463)
insertion and rebuild returned, but the final empty-selection check failed.
That trace did not identify the selected item. Only during insertion into
this new blank drawing, the worker can deselect one automatically selected
[drawing view](https://help.solidworks.com/2026/english/api/swconst/SolidWorks.Interop.swconst~SolidWorks.Interop.swconst.swSelectType_e.html)
after confirming its native identity matches the newly returned view.
It uses [DeSelect2](https://help.solidworks.com/2012/english/api/sldworksapi/solidworks.interop.sldworks~solidworks.interop.sldworks.iselectionmgr~deselect2.html)
for the single index and rechecks the selection and view. No other selection
is cleared by the view commands.

After insertion, the only model view must be independent, unlocked,
unaligned and loaded from the same clean read-only part and configuration.
The worker checks sheet and view identities, scale inheritance (2:1 from
the sheet), selection, overlays, margins, title strip, file fingerprints,
position, outline and transform. It refuses ordinary three-view layouts.
Arbitrary scale ratios or offsets, changing references and editing a loaded writable
drawing are outside this operation. A native attempt consumes the write
opportunity even if the return is uncertain. On failure inspect `mutation`
and the live document before deciding whether to discard changes.

The [private native trial](https://github.com/YJBeetle/SWCLI/actions/runs/48998737128)
observed X changing from 0.1485 to 0.1495, while the transform translation
changed from 0.1565 to 0.1575 and the stamp stayed 103. It also demonstrated
the three-view refusal. This trial used a separate private driver.
For the public sequence use an idle Windows x64 runner with CPython 3.14,
the installed wheel with MCP dependencies and pywin32, and a fresh output.

```powershell
python -I -B scripts/ci/verify-drawing-view-public.py --output "$env:RUNNER_TEMP/public-view-move"
```

The writer uses the CLI for edits and all three interfaces for queries.
Only a successful writer with natural CAD and daemon exits of 0 permits
the independent reader. The reader checks the saved view, unchanged files
and rejection of the three-view query. Preserve the output directory and,
if interrupted, its sibling `public-view-move-reader`.

## Public scale verification

[The first hosted attempt](https://github.com/YJBeetle/SWCLI/actions/runs/49111848543)
stopped before CAD startup because the runner defaulted to Python 3.12.10.
[Run 49121007476](https://github.com/YJBeetle/SWCLI/actions/runs/49121007476)
selected CPython 3.14 x64 before installing the wheel. Its dedicated trial
used commit `da353b3bcaf3e17884904772a0c8071dee822606`. Only the workflow
differs from the product candidate `0584c1882e30330609fb8de96316e967813ac8d6`.

CLI, SDK and MCP each changed a generated right view from inherited 2:1 to
independent 1:1. The sheet remained at 2:1. The trace contains three scale
writes. Each stale request was refused. A fresh CAD instance checked the
saved drawings read-only. Both CAD instances and both daemons exited with
code 0 without forced cleanup. This covers the dedicated scale step only.
The trial archive (artifact 16680440065) has SHA-256
`4dc63290768e79e0bbe8b8b1284e1213ec0a0e1e96ecc73bce60667ccd818bc5`.

Before moving or scaling, the daemon checks the position lock and drawing
update stamp again after matching the native view and sheet to the ticket.
A late lock or stamp change rejects the edit before the setter. Read the
current state and obtain a fresh snapshot before planning another edit.
