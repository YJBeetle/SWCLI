# Bounded persistent face/edge references

Development branch: `codex/swcli-topology-references`. No release/version change.
Native evidence is tracked separately in `WORK_HANDOFF.md`; portable tests alone
do not establish installed Windows acceptance.

## Public contract

- `entity.reference-create`: `entity_id`, optional `kind` (`face` default, `edge`).
- `entity.reference-resolve`: `reference` (opaque `swref1.` envelope, at most 262144 characters).
- Both use the existing optional `document_id` / `expected_update_stamp` context,
  forbid `lease_id`, and execute read-only in the existing resident COM worker.
  Another session's write lease does not forbid these reads. A reference grants
  no mutation authority; later writes retain all existing guards.
- CLI: `swcli entity reference-create e-xxxxxx --kind face --document d-xxxxxx --json > face.json`,
  then `swcli entity reference-resolve --reference-file face.json --document d-yyyyyy --json`.
  `--reference TOKEN` also exists for small tokens. The JSON file is read by the
  client, supports the CLI result or a protocol response's `result`, and is never
  opened by the daemon. File reads have a 524288-byte client limit.
- SDK: `client.entity.reference_create(...)`, `client.entity.reference_resolve(...)`.
  MCP: discover the two operation schemas with `capabilities`, then use `execute`
  with the same parameters/context. No direct COM public path is introduced.

## Identity and topology policy

Scope is a canonical absolute Windows `.SLDPRT` path, exact configuration name,
part document and exactly one solid body with no surface bodies. Both complete
face and edge sets must contain 1–64 entities. Unsaved parts, another path,
configuration mismatch, unsupported/over-limit topology, malformed envelopes and
uncertain native identity fail closed without publishing an entity or reference.

Creation requires a currently live short `e-*` handle, captures the complete
face/edge reference census and immediately proves each captured identity using
`GetObjectByPersistReference3` and `ISldWorks.IsSame`. Resolution never compares
reference byte strings as entity identity: it resolves each stored reference and
requires native status **integer zero**, exact current body/kind membership and
a bijection onto the complete current face/edge sets. Count changes, absent
objects, unknown/unwritten statuses, duplicate mappings and unresolved old
census members reject the entire operation. This intentionally also rejects a
surviving target when another part of its captured topology changed.

Successful resolution publishes fresh current observation geometry and a current
short `entity_id`, `native_status: 0`, `topology_verified: true`, and
`topology_policy: complete-face-edge-bijection`. `captured_update_stamp` remains
the original snapshot stamp; `document.update_stamp` is the current stamp. An
optional caller CAS checks the current stamp before traversal. Changed stamps or
configuration still permanently retire old short IDs under existing semantics.
Closing/reopening never revives an old ID; explicit persistent resolution can
issue another current ID after independently proving native identity.

Before/after observations check configuration, update stamp, modified/edit state,
foreground identity and document path across the entire operation. Geometry or
identity failure discards all usable output. The first native error is retained;
secondary final-state failures become warnings. The new operations do not select,
activate, save, rebuild, edit, retry a failed native call, or roll back CAD state.

This is **current native identity plus complete census correspondence**, not a
claim that all geometry, adjacency or past edit history is unchanged. A rebuild
or dimensional change can retain identity. Splits/merges that prevent a complete
unique census correspondence are rejected even if native resolution picks one
face. Unobserved delete/recreate histories with an indistinguishable final native
identity cannot be inferred. Saved path scope is not an immutable document UUID;
file copies/replacements, Save As, rename/move, assemblies, components, vertices,
surface/multiple bodies and arbitrary modeling edits carry no survival guarantee.
Tokens are opaque caller data, not signatures or authorization credentials.

## Official API and native calibration

Primary references:

- [Type Libraries](https://help.solidworks.com/2022/english/api/sldworksapiprogguide/overview/type_libraries.htm): load installed `sldworks.tlb` and `swconst.tlb` directly; a running IDispatch need not expose ITypeInfo.

- [Persistent Reference IDs](https://help.solidworks.com/2025/English/api/sldworksapiprogguide/Overview/Persistent_Reference_IDs.htm): model-local IDs can persist across sessions.
- [GetPersistReference3](https://help.solidworks.com/2025/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IModelDocExtension~GetPersistReference3.html): byte representations may change; they are not identity comparisons.
- [GetObjectByPersistReference3](https://help.solidworks.com/2025/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IModelDocExtension~GetObjectByPersistReference3.html): object and BYREF status; suppressed/deleted apply to topology.
- [swPersistReferencedObjectStates_e](https://help.solidworks.com/2025/english/api/swconst/SolidWorks.Interop.swconst~SolidWorks.Interop.swconst.swPersistReferencedObjectStates_e.html): bitmask OK=0, invalid=1, suppressed=2, deleted=4. Combined, unknown and malformed states fail closed; the raw integer is preserved as `native_status` when available.
- [DeleteSelection2](https://help.solidworks.com/2025/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IModelDocExtension~DeleteSelection2.html): used only to delete generated, owned calibration cuts, without prompting. Its absorbed-feature option comes from the actual swconst library.

Manual `native_topology_targeted=true`, `native_full=false` on this exact branch
runs two separately recorded groups with 600-second native/request budgets and
1800-second group budgets. The internal group reads actual installed swconst
enums and IModelDocExtension function signatures, creates hole/notch fixtures,
checks face splitting and merging, deletion state, rebuild, native save/reopen
and actual volumes/hashes. The public group uses CLI/SDK/MCP through one daemon,
verifies background reads under another session's write lease, CAS/cross-document
rejections, face/edge save/reopen identity and rejection after public cuts and
reopening the changed native output. Each group owns one host; there are no
within-group host replacements or failed CAD operation retries. Internal evidence
and targeted public proof remain ineligible for the full release gate.

The targeted concurrency group is unique to this profile and `github.ref`;
`cancel-in-progress` stays false. The default full/release concurrency group,
package/test prerequisites, PR secret boundary and tag publication gate remain.
A conflicting full+targeted selection fails before private input preparation.

## Observed native invalidation boundary

Run [42273663491](https://github.com/YJBeetle/SWCLI/actions/runs/42273663491)
(head `c097909fe0d929a853adce37fb2b98ceb83e6c24`) observed the generated
cylindrical face reference become **Invalid=1 with no object** after deleting its
owned cut. The original calibration's expectation of Deleted=4 failed and its
ZIP/trace/report remain retained. The subsequent fixture checks exact OK/native
identity immediately before the one deletion, then exact Invalid=1/NULL after,
followed by native volume, save/reopen and invalidation checks. This is an exact
observed fixture expectation, not a blanket acceptance of arbitrary nonzero
states. Deleted=4 and Suppressed=2 are official enum values but remain unobserved
native states in this calibration. Public resolution continues to accept only
integer zero and an exact complete census bijection.

## Split and merge candidate

The portable relation verifier checks a complete partition of one axis-aligned
rectangular planar face into two or more coplanar rectangles, with one optional
removed or restored rectangle. Bounds and the witness use the same exact integer
grid in the two axes orthogonal to the plane normal, ordered by X, Y, Z. Scope
includes the document, exact configuration, body identity, and the ordered
occurrence chain with the referenced configuration at each level.

A split returns all descendants and selects the one whose interior contains
the witness. A merge verifies the inverse coverage and returns the whole face
and the old member containing the witness. Boundary points, removed or restored
regions, overlapping interiors, gaps, duplicate member identities and scope
mismatches reject the relation. The result preserves the evaluated regions,
witness and scope so callers can inspect the decision.

The inputs require independently established native scope, complete trimmed
rectangular regions, and edit provenance for any removed or restored area.
The private Windows calibration supplies COM observations for the owned notch
fixture. Public resolve continues to require a complete native face/edge
bijection in its documented scope. The relation verifier is internal.

### Native receipt and offline replay

The [Windows artifact from run 46644002286](https://github.com/YJBeetle/SWCLI/actions/runs/46644002286/artifacts/15489745263)
contains `topology-targeted/internal/report.json` at
`ce21dc62789ffee90e84e76cc2f010dd3d446c83`. Its report SHA-256 is
`7c33a0905d4dd07d29b8d7b5dbd1344453c77675268d8027ec46f24560ed4507`.
Replay the original report using an installed SWCLI or `PYTHONPATH=src` from
the checkout.

```shell
python scripts/ci/replay-topology-face-relations.py PATH/TO/internal/report.json
```

The original and merged faces have X/Z bounds `[-20, 0, 20, 10]` mm at
Y = 15 mm. The descendants' bounds are `[-20, 0, -3, 10]` and
`[3, 0, 20, 10]`. The cut back has `[-3, 0, 3, 10]` at Y = 9 mm. Each
record includes four native edge endpoint pairs. Replay reconstructs a closed
loop from those pairs. It checks the recorded witness `(-10, 5)` and
reconstructs the rejected boundary witness `(-3, 5)` from the recorded
cut-back bounds. The report does not persist COM loop objects, edge ordering
or a native point-on-face call. The older nested assembly originals provide
occurrence identities and owner rejection receipts. They do not contain
trimmed loops or rebind witnesses for edited nested faces.

For a separately authorized Windows session, this private probe launches an
owned SOLIDWORKS host and creates, cuts and restores a fresh fixture under a
new output directory. Use a Windows environment with SWCLI and pywin32
installed. The library paths refer to the installed SOLIDWORKS type libraries.

```powershell
python -I scripts/ci/verify-topology-calibration.py --notch-only --output-dir C:\proof\notch-new --swconst "C:\Program Files\SOLIDWORKS\swconst.tlb"
```

The ordered-loop probe uses the same fixture and records the outer loop and
edge order returned by SOLIDWORKS. Its exact candidate was
`896fa73dab7c8326edbda354282f106397edd938`. Standard CI
[#46746743133](https://github.com/YJBeetle/SWCLI/actions/runs/46746743133) passed.
Native run [#46746743838](https://github.com/YJBeetle/SWCLI/actions/runs/46746743838)
exited at the ImDisk ISO mount step with code 1. Cleanup and evidence upload
succeeded. The [run artifact](https://github.com/YJBeetle/SWCLI/actions/runs/46746743838/artifacts/15540658588)
records the skipped topology probe.

The local Windows ticket `topology-notch-896fa73d-run1` passed on SOLIDWORKS
33.5.0. Its original ZIP SHA-256 is
`5f36762047e231ce439ad30ffce0ee4ba6df62625a4327879a7cecffffe2b4e8`.
Independent replay verified all five ordered outer loops, the split and merge
at `(-10, 5)` mm, and both refusals at `(-3, 5)` mm. Five existing
strict-reference resolutions rejected changed topology without returning
a bound entity. Worker, owned CAD and outer runner each exited 0 without
forced cleanup. This ticket covers the single-part fixture.

A separate private Windows ticket, `nested-preopen-7b29846-run1`, exercised
both archived part snapshots under one external subassembly with two leaves
of the same part and configuration. Explicitly opening the part, child
assembly and root assembly in dependency order preserved actual resolved,
clean, read-only, non-view-only state. Native identity checks matched the
child and both leaves to the preopened documents. Independent replay verified
four relations, four boundary refusals and four cross-leaf refusals. Both
CAD processes, the worker and the outer launcher exited zero. The source
snapshots and assembly fixture digests are indexed in
[nested private Windows evidence](../evidence/topology-references/nested-private-rebind-windows-20261202.json).
The fixed-fixture replay adds no public resolve behavior.

The frozen [dispatch workflow](https://github.com/YJBeetle/SWCLI/blob/896fa73dab7c8326edbda354282f106397edd938/.github/workflows/ci.yml)
and [profile selector](https://github.com/YJBeetle/SWCLI/blob/896fa73dab7c8326edbda354282f106397edd938/scripts/ci/validate-native-profile.py)
capture the temporary admission of `codex/expand-topology-rebind-20261201`
with `native_topology_targeted=true` and `native_full=false`.

## Reverse identity check

After finding a single match in the current census, compare the selected native
entity back to the resolved object. Both comparisons must return 1. An asymmetric
answer invalidates the proof. This adds one comparison per unique match.
Reopening an unchanged part does not establish survival after a topology edit.
