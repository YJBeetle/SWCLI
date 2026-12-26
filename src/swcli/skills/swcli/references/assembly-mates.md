# Read-only assembly mates

Use `assembly.mates.list` on native Windows with SOLIDWORKS 2025 SP5
(revision 33.5.0). The saved ASM must already be active, clean and opened
read-only. It and its saved external PRT sources must each have a single
configuration. End sketch and component editing, clear the selection and
rebuild before making the request.

The supported top-level scopes are one resolved part with an empty MateGroup
and a distinct fixed/floating pair of resolved parts. For a nonempty pair, the
complete face census requires one solid per part with plane or cylinder faces.
The list supports healthy aligned plane coincidences and aligned unlocked
cylindrical concentric mates, with a limit of 16 mates. It also supports an
assembly whose only mate is a supported fixed plane distance, directed fixed
plane angle, anti-aligned plane coincidence, or anti-aligned unlocked
concentric. Reversed planes require opposing outward normals and a negligible
gap in the assembly pose. Reversed cylinders require two instances of one
source part, both referencing its sole cylindrical face. The transformed axes
must point in opposite directions and have negligible radial separation.
A reversed coincidence is read-only. A reversed concentric can also be
created as the first and sole mate with `--alignment anti-aligned`. After
saving, pass the returned JSON to `assembly mates list --concentric-reference`
on the original read-only assembly to check the saved identities and poses.
It cannot serve as the guide for a distance drive. Unknown,
suppressed, ambiguous or drifting objects fail the complete read.

```text
swcli --session SESSION assembly mates list --document d-xxxxxx --if-update-stamp STAMP --json
```

Pass `--lease LEASE` if the document has a live lease. An explicit document ID
and update stamp are required. `AssemblyNotActive` leaves the foreground
document in place. The SDK exposes
`client.assembly.mates.list(document_id=assembly_id, expected_update_stamp=stamp)`.
MCP discovers the contract through `capabilities` and calls `execute` with
`operation="assembly.mates.list"`, empty `parameters`, and the same context.

The authoritative MateGroup determines identity. Component instances and
their native endpoint relationships corroborate the complete result.
`mate_id` identifies an item within the returned read snapshot. Discover a
fresh list after reopening the document. `read_gate` records the observed
native open states of the assembly and referenced parts and reports
`write_authorized=false`.

## Create a standard mate

On native Windows SOLIDWORKS 2025 SP5, start with an already-active, saved,
clean, writable assembly in a single configuration. It must contain exactly two
resolved top-level parts, one fixed and one floating. Keep the referenced part
documents clean, saved and opened read-only. Finish sketch or in-context
editing, clear selections, and finish any SOLIDWORKS UI command.

Acquire an exclusive document lease in the same session. Get the complete
creation targets under the current document ID and stamp. The two component
rows are ordered fixed then floating. Use the face indices and analytic geometry
from those rows.

```shell
swcli --session SESSION assembly mates targets --document DOC --if-update-stamp STAMP --lease LEASE --json
swcli --session SESSION assembly mates create coincident --snapshot-id SNAPSHOT \
    --fixed-face-index FIXED --floating-face-index FLOATING \
    --document DOC --if-update-stamp STAMP --lease LEASE --json
swcli --session SESSION document save --document DOC --if-update-stamp NEW_STAMP --lease LEASE --json
```

Use `coincident` for two planes or `concentric` for two cylinders. The default is
aligned orientation, with concentric rotation unlocked. This scope supports a
first mate or adding a concentric mate after saving one aligned coincident mate
or one compatible axial distance mate.
After saving, close the assembly and reopen it read-only to check the persisted
mate type and endpoints with `assembly mates list`.

For a first fixed distance, select two planar faces from an empty MateGroup
and pass the distance in millimeters. The supported interval is 0.1–100 mm,
inclusive. Creation uses aligned orientation and the default dimension side.

```shell
swcli --session SESSION assembly mates create distance --distance-mm 7.5 \
    --snapshot-id SNAPSHOT --fixed-face-index FIXED --floating-face-index FLOATING \
    --document DOC --if-update-stamp STAMP --lease LEASE --json
```

A distance mate reports `distance_mm` from the native definition and
`solved_distance_mm` from the selected planes in the assembly pose. Creation
verifies both before it returns success. Compare both values in the read-only
reopen. The distance drive below supports explicit edits. Distance deletion
remains unsupported.


A directed fixed angle uses two planar endpoints and one distinct planar
direction face on the fixed instance. Both endpoint normals must be
perpendicular to the direction face's outward normal. The initial signed angle
from the fixed to the floating endpoint must be positive and within 1–179°.
Pass a requested angle of 5–85°, inclusive.

```shell
swcli --session SESSION assembly mates create angle --angle-deg 35 \
    --reference-face-index DIRECTION --snapshot-id SNAPSHOT \
    --fixed-face-index FIXED --floating-face-index FLOATING \
    --document DOC --if-update-stamp STAMP --lease LEASE --json
```

The result reports `angle_deg`, `solved_angle_deg` and `direction_reference`.
The measured angle follows the right-hand convention from the fixed outward
normal to the floating outward normal around the direction face's outward
normal. A reflected or supplementary solve fails verification. The same
verification runs on a read-only reopen. Use a clean, empty MateGroup for
creation. Angle edit and delete are outside this scope.

Use `client.assembly.mates.targets()` then `client.assembly.mates.create()` in the SDK,
or `assembly.mates.targets` and `assembly.mates.create` through MCP `execute`.
Pass `document_id`, `expected_update_stamp` and `lease_id` with both requests.
Creation also takes `kind`, `snapshot_id`, `fixed_face_index` and `floating_face_index`.
Use `distance_mm` with `kind=distance`, or `angle_deg` and
`reference_face_index` with `kind=angle`.
The creation snapshot belongs to the current document, session and lease.
Calling the native create method consumes it, including when SOLIDWORKS
returns an error.

A successful create returns the exact mate and a new in-memory stamp. When
`mutation.may_have_changed` is true on failure, inspect the assembly before
saving or making another request. A successful create leaves the assembly dirty
for an explicit save.

## Edit or delete a standard mate

Use the same active, saved, clean, writable assembly and exclusive lease as for
create. Get `snapshot_id` and the exact `mate_id` from the same
`assembly mates targets` response. Mate IDs from a readonly listing belong to
that listing.

```shell
swcli --session SESSION assembly mates edit MATE_ID --snapshot-id SNAPSHOT \
    --fixed-face-index FIXED --floating-face-index FLOATING \
    --document DOC --if-update-stamp STAMP --lease LEASE --json
swcli --session SESSION assembly mates delete MATE_ID --snapshot-id SNAPSHOT \
    --document DOC --if-update-stamp STAMP --lease LEASE --json
```

Edit changes at least one face index on the existing fixed/floating instances.
Choose planes for an aligned coincident or cylinders for an aligned unlocked
concentric. The mate feature and its name are retained. Delete requires a mate
with no dependent or absorbed features and an initially empty selection.

Complete native calls consume the snapshot, including failed attempts.
`mutation.may_have_changed` identifies failures that need inspection before
any further file operation. `cleanup_errors` preserves selection cleanup
details separately from the operation error. Use the new stamp for an explicit
save after a verified edit or delete.

SDK calls use `client.assembly.mates.edit()` or `client.assembly.mates.delete()`.
The same operations are available through MCP `execute`.

## Candidate distance-only edit (J23; native acceptance pending)

`assembly mates edit MATE_ID --snapshot-id SNAPSHOT --distance-mm 10 --document DOC
--if-update-stamp STAMP --lease LEASE --json` edits only a single ordinary aligned,
unflipped distance from 7.5 to 10 mm. It requires the same source plane on two
distinct same-source fixed/floating instances, the existing complete SP5 writable
gate and a fresh targets snapshot. Do not supply either face index in this mode.
SDK uses `client.assembly.mates.edit(distance_mm=10, ...)`; MCP uses the same
`assembly.mates.edit` operation and parameters.

The snapshot is consumed and possible modification is marked BEFORE the Distance
setter, not just before ModifyDefinition. There is one setter, one ModifyDefinition
and one rebuild, no endpoint setter, repair, retry or automatic save. Original
mate/component/face references, complete feature identities, strict feature health
and the signed plane gap are rechecked. Equal unsigned distance on the opposite
side fails. Both a used snapshot and a fresh snapshot of the 10 mm result refuse
another legacy edit. Delete of a distance mate remains unsupported.

Success includes `distance_edit` signed before/after gaps. Its
`native_acceptance_proven`, `dof_verified`, and `persistence_verified` are false:
portable doubles and runtime checks are NOT a full Windows/DOF/save-reopen gate.
The Windows candidate driver and remaining coordinator gates are documented in
`docs/verification/assembly-distance-edit-candidate.md` in the source repository.

## Read per-configuration suppression

`sw-cli assembly mates configurations --document <d-id> --if-update-stamp <stamp> --json`
reports the native IDs and suppression states of two independent configurations.
The saved assembly and its two resolved source parts must be clean and actually
read-only. The assembly must already be active with one aligned planar parallel
mate that is unsuppressed in the active configuration. The command keeps that
configuration active and grants no write authority. Mate creation continues to
require a single-configuration assembly.

## Suppress a parallel mate in the other configuration

Acquire an exclusive lease for an already-active, saved, clean writable
assembly with two independent configurations. Use
`assembly mates suppression-targets` with the assembly ID, update stamp and
lease to obtain the current snapshot, mate ID and exact configuration IDs.

Run `assembly mates suppress MATE_ID --snapshot-id SNAPSHOT --configuration-name NAME
--configuration-id ID --document DOCUMENT_ID --if-update-stamp STAMP --lease LEASE`
with the exact non-active configuration. A verified change leaves the assembly
dirty for an explicit save. An already-suppressed target returns `changed=false`
and does not rebuild or consume the snapshot. If an attempted write fails
verification, inspect the mutation receipt before acquiring a new snapshot.


## Discrete distance drive

For two instances of one source, select the same source plane on each. To add
a guide, first save the distance mate, obtain new targets and create an aligned,
unlocked concentric mate between two instances of the same source cylinder.
The cylinder axis must be normal to the distance plane. Save and request fresh
targets before each drive step.

```shell
swcli --session SESSION assembly mates edit DISTANCE_ID --snapshot-id SNAPSHOT \
    --expected-distance-mm 13.25 --distance-mm 21.625 --guide-mate-id GUIDE_ID \
    --document DOC --if-update-stamp STAMP --lease LEASE --json
```

Supply the guide ID exactly when the second mate is present. Both values must
be in 0.1–100 mm and differ by more than 0.00002 mm. Check the signed gap and
`drive.translation_mm` in assembly coordinates. Each successful step changes
the active assembly in memory. Save explicitly and obtain fresh IDs. This
uses the native mate solver. It does not evaluate intermediate positions,
collision freedom, or the remaining degrees of freedom.
