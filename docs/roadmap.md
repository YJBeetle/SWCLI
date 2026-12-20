# Product roadmap

See the [current handoff](status.md), [operation inventory](operations.zh-CN.md)
and [release history](roadmap-history.md#建模里程碑与验收索引). The running daemon
determines which operations an installed client can use.

## Product focus

Expose reusable SOLIDWORKS operations through the CLI, Python SDK and MCP.
Prioritize steps that still require callers to use COM directly. Preserve
native measurements, units, object identity, state changes and failure details.
Distinguish measured values from derived estimates. Callers choose search
strategies, optimization objectives and engineering tolerances. Use parts
such as gears and hubs as regression fixtures and document any fixture limits.
See the [modeling priorities](modeling-roadmap.zh-CN.md#产品定位与取舍).

## Native modeling roadmap

A [mixed-contour plan](design/batch-mixed.md) can create a sketch and extrude it.
For an existing sketch, a plan can [select material by a local point](design/batch-references.md#select-one-material-profile-by-a-point)
or [edit linked holes and refresh the profile](design/batch-references.md#edit-linked-holes-before-extrusion)
before extrusion. Both plans can [save in place](design/batch-references.md#save-a-profile-plan)
when the part already has a path. The [next milestone](modeling-roadmap.zh-CN.md#当前进度)
brings independent read-only verification into the plan. Today the caller
arranges that check in a fresh session.

| Area | Open work |
| --- | --- |
| Sketches and solids | Support more sketch planes, editable constraints and profile-based additions or cuts on existing solids. |
| Existing parts | Extend [parameter editing](modeling-roadmap.zh-CN.md#已有零件编辑优先项), handle multiple loft guides and verify explicit scope repair without silently adding bodies. |
| Assemblies | Test anti-aligned concentric writes and more complex mate-driven motion. Trace interference back to source faces and report sampling limits. |
| Drawings | Verify sheet reordering, dimension attachment and reference stability after view or model changes. |

## Tooling priorities

- Keep ordinary and recovery publication on the same artifact-source checks,
  including publish-only retries. Do not replace successful CAD gates with mocks.
- Keep SDK, MCP and skills aligned when the operation catalog changes.
- Extend the supported [batch references](design/batch-references.md) while
  preserving per-step receipts and stopping on failure. Completed native writes
  remain in effect if a later step fails.
- Keep existing-host guards and PID confirmation when reconnecting to one
  of several instances. Test manual tray interaction separately from controller tests.
- Add progress and cancellation to longer host batches. Preserve the first
  failure and report partial writes. Exercise document switches during edits.
- Check exported files after linked updates to parts, assemblies and drawings.

## SOLIDWORKS version baseline

Target **SOLIDWORKS 2025**. Expand the version matrix only for a concrete
need. Record the host, service pack and native revision for each feature.
Tests on 2025 SP5 (33.5.0) do not qualify every service pack or Windows/Wine
host. See [release compatibility declarations](tag-releases.md#compatibility-declarations).

## Acceptance boundaries

Unit/type checks, native functional tests and published assets are separate
claims. A failed operation can leave partial geometry. Do not imply automatic
rollback or repeat a native write merely to recover delivery. Keep previous
version evidence unchanged. A Wine-specific issue does not block Windows
publication unless traced to shared SWCLI code.

### GLB export

Keep native assembly export and content checks. Revisit part coverage when
SOLIDWORKS produces a valid binary payload for the failing part. See the
[part export investigation](roadmap-history.md#glb-part-export-investigation).

### Document properties

Track unverified settings in the [page inventory](design/document-properties-coverage.md).
The [verified groups](design/document-preferences-batch.md) cover only part
of the Document Properties UI. Verify additional groups independently.
