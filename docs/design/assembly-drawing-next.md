# Assembly and drawing editing after v0.2.10

Inventory from OPERATION_CATALOG at 20aaceba. Check daemon capabilities before use.
The following 12 assembly and 15 drawing operations describe the protocol surface.
Support for any particular document depends on the operation's own guards.

| Area | Existing operations, relative to the area prefix | Next evidence |
| --- | --- | --- |
| assembly | add-component, targets.list, targets.validate, reference-snapshot, reference-compare | Compare repeated component instances before permitting a position edit. |
| assembly.mates | list, targets, create, edit, delete, configurations, suppression-targets, suppress | Separate anti-aligned concentric observation from any proposal to write alignment. |
| drawing | standard-views, detail, detail-create, detail-label-set, section, section-create | Enumerate sheets without switching them before selecting a view by sheet. |
| drawing.bom | list, insert, edit | Prove target identity across sheets before expanding cell edits. |
| drawing.hole-table | inspect, insert | Determine the sheet and parent view without guessed names. |
| drawing.revision-table | inspect, insert, edit, print-pdf | Keep sheet-specific printing distinct from exporting the whole drawing. |

## First drawing probe

The private function in `scripts/ci/gate_support/drawing_sheet_inventory.py`
takes an already open, active, clean read-only drawing on its owning STA.
Pass its approved native path and independently observed update stamp.
It reads the current sheet identity and ordered names twice. It never activates
another sheet. Its local limits are 256 sheets and 256 characters per name.

On Windows, compare an ordinary one-sheet copy with a three-sheet copy whose
second sheet is active. Check native tab order independently, including Unicode
names. Verify document path, stamp, active sheet, save flag and file hashes
before and after observation. Record application exit separately. Reject a stale
stamp, a background document and a writable document without changing state.
A successful list provides no guarantee that tables render in PDF output.

## First assembly probe to plan

The list result contract permits one anti-aligned coincident mate. It does not
admit anti-aligned concentric mates. Use two independently identified cylindrical
faces on a saved pair of components. Compare an aligned control with an
anti-aligned specimen in the same configuration. Require endpoint ownership,
axis direction in assembly coordinates, native alignment and stable component
identity across read-only reopen. Retain a negative control with swapped or
ambiguous component identities. Do not generalize the existing coincident
exception or expose an alignment write from a read-only result.
