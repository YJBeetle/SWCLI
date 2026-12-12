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

## Private concentric alignment probe

The list result contract permits one anti-aligned coincident mate. It does not
admit anti-aligned concentric mates. The read adapter rejects that combination
both in MateGroup and in the component GetMates cross-check. Neither public
gate changes here. The historical [native37 face census](../verification/assembly-mates-mate37-complete-readonly-success-2026-11-15.md)
and the separate anti-aligned plane read do not verify reversed cylinders.

On the owning STA, call `scripts/ci/gate_support/concentric_mate_inventory.py`
with two distinct saved assembly copies. One must contain a single aligned
concentric mate and the other a single anti-aligned concentric mate. Use the
same source part bytes, configuration and source cylinder on both copies.
Each assembly needs two distinct instances, one fixed and one floating, with
one unambiguous cylindrical face on each. Rotation must be unlocked. Confirm expected
paths, file hashes and instance names independently before opening.

1. With the active assembly and source already clean and actually read-only,
   call `observe(app, document, assembly_path=asm, source_path=part,
   expected_stamp=stamp, configuration=config, component_names=(fixed, floating),
   expected_alignment=alignment)`. Use the explicit value `aligned` or
   `anti-aligned`. Save the JSON observation and retain the private witness
   in memory. No COM objects are returned.
2. Close both documents under the external supervisor and record the empty
   catalog. Reopen the very same copies read-only and supply their independently
   read new stamp plus `previous=witness`. Verify the previous feature and
   each exact assembly-context face against the new native census. Persistent
   reference bytes are resolved rather than compared for byte stability.
   The probe cannot prove that the caller closed or reopened a document.
3. Run `compare_controls(aligned, anti)` on the two second observations. Check
   the signed axis dot products (+1 and −1) and radial separation alongside
   the three native mate observations. Signs only apply to these matching
   source cylinders. Capture final file hashes, native call traces, cleanup
   and numeric CAD and worker exits separately. Exercise a stale stamp and
   swapped component identities without making any CAD writes.

The portable controls in `tests/test_concentric_mate_inventory.py` simulate
native objects. The [Windows controls and public sheet results](../verification/public-modeling-sheets-2026-12-12.md) include both alignments. Before any
public read change, review the two native inventory paths and result schema,
then verify CLI, SDK and MCP reads and their refusal cases. No alignment write
or suppression path is authorized by this diagnostic.
