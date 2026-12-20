# Product roadmap

Capabilities from the running daemon remain authoritative. Historical increment
plans and their acceptance boundaries are preserved in [roadmap history](roadmap-history.md).
Release details belong in [versioned release notes](releases/).

## Product focus

Expose reusable SOLIDWORKS operations through the CLI, Python SDK and MCP.
Prioritize steps that still require callers to use COM directly. Preserve
native measurements, units, object identity, state changes and failure details.
Distinguish measured values from derived estimates. Callers choose search
strategies, optimization objectives and engineering tolerances. Use parts
such as gears and hubs as regression fixtures and document any fixture limits.
See the [modeling priorities](modeling-roadmap.zh-CN.md#产品定位与取舍).

## Progress through v0.5.0

The [v0.5.0 inventory](https://github.com/YJBeetle/SWCLI/blob/v0.5.0/docs/operations.zh-CN.md)
lists 209 SDK operations and 197 direct CLI commands. The
[development inventory](operations.zh-CN.md) adds `sketch.loops` and
`feature.extrude-profile`, bringing the totals to 211 and 199. Sheet reordering
still accepts only an unchanged order. See the [implementation roadmap](modeling-roadmap.zh-CN.md)
for the clients and native cases verified for each operation.

- [v0.3.2](releases/v0.3.2.md) strengthened parameter checks and document
  lookup. A [project regression](verification/assembly-batch.md) covers a
  part change, assembly and drawing updates, and STEP, PDF and DWG exports.
- [v0.4.0](verification/scope-040.md) delivered the core of stages 1 and 2,
  including bounded edits of existing parts and isolated previews.
- [v0.5.0](https://github.com/YJBeetle/SWCLI/releases/tag/v0.5.0) adds virtual interference scans,
  distance observations, independent mate solves and more saved-feature edits.
  A two-sided cycle check found 120 sampled poses with overlap on one side
  only. A clear sample does not certify the interval around it. See the
  [verification record](verification/scope-050.md) for native cases by client.
- In development, a [mixed-contour plan](design/batch-mixed.md) connects
  sketch creation to extrusion. The CLI and SDK parts were saved and measured
  in fresh sessions. Selecting a material profile and refreshing its references
  after an edit still require separate calls.

## SOLIDWORKS version baseline

- Current development and acceptance target **SOLIDWORKS 2025**. Other major
  versions are outside the current workstream: do not add compatibility paths,
  run version-matrix validation, or advertise support for them without a new
  concrete requirement.
- Consider other versions only when there is an explicit user need. An API's
  introduction version does not establish a SWCLI supported-version floor.
- Record the tested service pack and native revision for each release and
  feature. Current new-feature proofs commonly use 2025 SP5 / revision 33.5.0;
  that does not qualify every 2025 service pack or every Windows/Wine host.
- Release notes must identify verified hosts and feature-specific restrictions.
  See [release compatibility declarations](tag-releases.md#compatibility-declarations).

## Implemented tooling

- CLI and MCP share explicit daemon lifecycle management; no implicit SW startup.
- MCP exposes short tool names, schema discovery, bounded image/file attachments
  and optional workspace upload/download tools.
- Windows tray supports status, protected shutdown and hiding the icon; Wine
  defaults to no tray. Background startup and status probes avoid consoles.
- Certificate-verified TLS and token-file authentication protect daemon transport.
  Workspace transfers use bounded chunks, hashes, atomic publication and explicit
  overwrite/resume. Shared tokens are not multi-user authorization.
- The typed Python SDK, published in 0.2.4, is generated from operation schemas
  and preserves sessions, leases, CAS, native refusals and uncertain outcomes.
- Native Windows tag CI gates publication of original packages. DockerSW/MacSW
  validate their own delivery independently.

## Tooling priorities

- Keep ordinary and recovery publication on the same artifact-source checks,
  including publish-only retries. Do not replace successful CAD gates with mocks.
- Keep SDK, MCP and skills aligned when the operation catalog changes.
- Extend the supported [batch references](design/batch-references.md) while
  preserving per-step receipts and stopping on failure. Completed native writes
  remain in effect if a later step fails.
- Keep existing-host guards and PID confirmation when reconnecting to one
  of several instances. Test manual tray interaction separately from controller tests.

## SOLIDWORKS API workstream

Document option coverage (including fonts and drafting standards), stronger
entity/topology references, assembly and drawing editing belong to the separate
native API workstream. Add capabilities only with request/result schemas,
context guards and appropriate real Windows verification.

The goal is to let people and agents create, inspect and edit native SOLIDWORKS
features through the CLI, Python SDK and MCP. Use OpenSCAD as a reference for
identifying missing modeling operations. An automatic importer is optional.
Prioritize editable sketches, dimensions and features over new parser syntax.
The public protocol does not accept arbitrary COM calls or Python programs.

## Native modeling roadmap

The [existing-part editing priorities](modeling-roadmap.zh-CN.md#已有零件编辑优先项)
include equations, global variables, 3D equation curves and rollback-aware
diagnostics. [Synthetic two-configuration parts](verification/parametric-edits.md)
exercise rebuilds, downstream failures and reopening. Editing arbitrary
imported feature trees or automatically repairing a failed loft remains open.

[中文进度与下一步](modeling-roadmap.zh-CN.md)

These stages can overlap. **Public** denotes a supported operation on the
development branch within the linked limits. **Trial** denotes an observed
native behavior with no public operation for that case. **Offline** tools
can prepare or check plans without opening SOLIDWORKS. Check the running
daemon for operations available in an installed release.

| Stage | Delivered scope | Remaining work |
| --- | --- | --- |
| 1 · Initial operations and native trials | [Hole centers, a capsule and sheet operations](verification/public-modeling-sheets-2026-12-12.md). The development SDK also [reads concentric alignment](verification/concentric-alignment.md) for two instances of the same part. | Anti-aligned concentric writes remain closed. |
| 2 · Editable parts | [Line constraints](design/line-constraints.md) and [bounded depth edits](design/feature-depth-editing.md). Development builds support [a first boss from one profile](verification/profile-extrusion.md) and [diameter edits within one outline](verification/mixed-contours.md#只联动一个外环内的圆孔). A [three-section loft](verification/parametric-diagnostics.md#三截面与双实体实测) was checked against one of two bodies. | Add or remove material on existing solids by profile. Verify multiple guides and explicit scope repair. |
| 2 · Assemblies and drawings | [Component transforms after reopening](https://github.com/YJBeetle/SWCLI/actions/runs/49087616358), [right-view movement or scale](design/drawing-view-public.md) and [projected views after a source depth change](verification/projected-follow.md#修改源件深度). | Extend mate editing and [dimension attachment](design/drawing-dimension-candidate.md) to more references. |
| 3 · Plan execution | [Step references](design/batch-references.md), [offline validation](design/batch-check.md), [sketch previews](design/batch-sketch-preview.md), [plate planning](design/plan-plate.md) and [mixed-contour extrusion](design/batch-mixed.md). | Bind a profile by its geometry and include post-edit inspection and reopening in a single plan. |

For each new operation, document the supported inputs and refusal cases.
Verify the public clients on Windows, check the saved result where applicable
and record CI results separately. Update this table and the linked
evidence when scope changes. Releases are a separate decision.

## Acceptance boundaries

Unit/type checks, native functional tests and published assets are separate
claims. A failed operation can leave partial geometry; do not imply automatic
rollback or repeat a native write merely to recover delivery. Keep previous
version evidence unchanged. A Wine-specific issue does not block Windows
publication unless traced to shared SWCLI code.

### GLB export

Use the native SOLIDWORKS GLB exporter and retain content validation. GLB
acceptance covers assembly fixtures. In one SOLIDWORKS 2025 SP5 cylinder
reproduction, both the installed CLI and the SOLIDWORKS Save As dialog produced
a GLB declaring a 9,360-byte buffer with an empty BIN chunk. Content validation
rejects the incomplete file and preserves any existing destination. Revisit
part coverage when native SOLIDWORKS produces a valid part GLB.

Keep `.gltf` plus its external `.bin` as a fallback design option. For one
reproduced part, the external buffer contained the full mesh and repacking it
into a GLB preserved the geometry and imported in Blender. The original glTF
also needed its GBK-encoded buffer URI normalized to UTF-8. Adoption would
require an explicit conversion path with verified buffer lengths, mesh data and
materials. This option is deferred. The current series uses native GLB.

## Current bounded Document Properties batch

The existing series includes overall annotation font (seven writable fields), grid/virtual-sharp/plane display (ten model fields, five drawing fields), and 36 GB-to-named-standard round trips on the verified native 2025 SP5 host. See [batch scope](design/document-preferences-batch.md) and [page inventory](design/document-properties-coverage.md). These groups do not complete the whole Document Properties UI. Units, table defaults, STEP, assembly mates and modern API migration remain under separate evidence review. Finish this existing series before version freeze and owner publication approval; do not open another expansion.
