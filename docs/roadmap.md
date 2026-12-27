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
when the part already has a path. The v0.6.0 SDK can also
[open and verify the saved part in a second host](design/batch-references.md#verify-a-saved-profile)
as the last step of that plan. The caller supplies an independent empty host.
A failed readback preserves the save receipt.

[Verification by scenario](verification/modeling-progress.md) covers the 21 recent
modeling and analysis tasks. Each entry links to the tested inputs and lists
important limits. The [operation inventory](operations.zh-CN.md) describes the
v0.6.1 interfaces. Check the running daemon before using them.

| Area | Current scope and limits |
| --- | --- |
| Sketches and solids | Edit planar elements, apply a verified relation and add or cut selected material on one solid. See [constraint checks](verification/constraints-130.md). |
| Existing parts | [Edit parameters, loft inputs and feature scope](modeling-roadmap.zh-CN.md#已有零件编辑优先项). Validate the active configuration and the selected body before applying an edit. |
| Assemblies | [Inspect reference coverage](verification/assembly-reference-diagnostics.md) for the active configuration and a named pair before scanning. [Drive a distance mate with a concentric guide](verification/mechanism-130.md) or scan temporary solids. Sampled clearances cannot rule out contact between samples. |
| Drawings | [Sheet order](verification/drawing-sheet-reorder-159.md) survived readback. [Horizontal dimension checks](verification/drawing-dimension-130.md) included an obscured edge. The [shutdown comparison](verification/drawing-shutdown-215.md) records the default exit failure and the temporary configuration used for a clean exit. |

## Tooling priorities

- Keep ordinary and recovery publication on the same artifact-source checks,
  including publish-only retries. Do not replace successful CAD gates with mocks.
- Keep SDK, MCP and skills aligned when the operation catalog changes.
- Extend the supported [batch references](design/batch-references.md) while
  preserving per-step receipts and stopping on failure. Completed native writes
  remain in effect if a later step fails.
- Keep existing-host guards and PID confirmation when reconnecting to one
  of several instances. Test manual tray interaction separately from controller tests.
- [Batch progress and cancellation](design/batch-progress.md) run at step
  boundaries in the v0.6.1 CLI and SDK. Exercise document switches
  and long-running individual operations separately.
- Compare [drafting defaults](design/drafting-audit.md) across documents
  before applying changes. Keep per-document errors and the foreground state.
- [Offline upgrades](cli-update.md#离线更新) have been exercised on Windows
  and macOS. Keep both checksum digests independent of the transfer directory.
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
