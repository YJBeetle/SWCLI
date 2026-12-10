# Distance, angle and assembly occurrence verification

## First Windows ticket

Use SOLIDWORKS 2025 SP5 and the installed CLI talking to its daemon. The
source is a pinned read-only external cylinder part with one configuration.
Insert the same part at (0, 0, 0) and (30, 10, 20) mm in a new local ASM,
save it, and reopen it writable. Verify one fixed and one floating resolved
top-level occurrence, an empty MateGroup, and a clean, single configuration
before requesting targets. Each selected face must be the unique plane at
source z = 0 and have the exact assembly occurrence as owner. The initial
unrotated transforms must give a 20 mm gap.

Attempt the wrong stamp and a stale snapshot and verify zero native mutations.
With the current lease and snapshot, create one aligned 7.5 mm distance mate
on the default dimension side. Read back the staged native distance in meters
and record the bound definition in millimeters and the independent solved plane gap
from the two assembly occurrence transforms. Require a successful
`EditRebuild3`, healthy feature diagnostics, an exact endpoint match, and
both observed distances within 0.00001 mm of the request. Keep file hashes
through creation, then require a separate successful `Save3` with zero
errors and warnings. Close, reopen as a new native read-only document, and
verify the same configured occurrences, native flags, actual endpoint
identities and both values. The source PRT and untouched baseline ASM hashes
are invariants. Audit the exact wire requests, native trace, files and actual
process exits after the runner leaves. A native call failure retains its
first error and whether the assembly may have changed. A failed creation
does not run explicit save.

The supported interval in this candidate is 0.1–100 mm for the fixed
dimension. Minimum and maximum limit mates require separate evidence.
[SOLIDWORKS distance mate data](https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IDistanceMateFeatureData_members.html?id=2d52ad68c2af405c9edfaef8381c59f8)

Windows Console 1 accepted source
`2c16befe2cbc5ee212a441a1f613f3234dfb1c4e` in ticket
`VM-20261130-MATE-CREATE-DISTANCE-075`. The native definition and the solved
gap both read 7.5 mm after create and after a new read-only open. The
fixed and floating occurrences both resolved their selected plane at
face index 2. The assembly configuration was `默认` and the source PRT
configuration was `Default`. Assembly update stamps were 144 before
create and 145 after create and reopen. The write and solve each occurred
once, `Save3` returned true/0/0, and both negative controls stopped before
mutation. The source PRT SHA-256 remained
`7a2867363b3e6022916cf039c0ddfab9f60df4dcf2e18064dac9a66dd8f629d8`.
The ticket transport, bootstrap, supervisor, parent, daemon and held CAD
all exited with code 0. The independent audit of the 248 mirrored
originals has SHA-256
`df975d5ba4ba0bf355bcdfb156a28290fbd21eef962e9f38d702662d86e493fd`.
That evidence is pinned to the source above. Integration builds have
their own portable validation.

## Directed angle mate candidate

The first native ticket uses the 100 × 50 × 20 mm, six-face solid produced
by Windows smoke job 44820894046. The source part SHA-256 is
`0ca20970c79d5abd6b719828c7d80912d6a57f45f1c412091db0d708d057d927`;
the original inspection records one configuration, `Default`. Insert two
instances into an empty ASM with identity rotations. Select the fixed
+X face at X = 50 mm and the floating +Y face at Y = 25 mm. Use the fixed
+Z face at Z = 20 mm as the direction reference, identified independently
of the endpoints. Check that all three have the exact assembly-instance
owner. The initial right-hand angle of the two outward normals is +90°.

The candidate requests 35° using `CreateMateData(6)`, typed
`IAngleMateFeatureData`, aligned orientation, fixed angle and no flip.
Set and read back the two endpoints, radians and direction entity before
the one-use write boundary. After one `CreateMate` and `EditRebuild3`,
require the original authoritative relationship and direction face.
Calculate the signed angle using the cross and dot products of the
transformed endpoint outward normals with the transformed fixed face
normal. Verify perpendicularity, the magnitude and the positive side.
Use the same checks after explicit `Save3`, close and actual read-only
reopen. Preserve the new document ID, its configuration, source SHA and
original exits.

Wrong stamp, stale snapshot and the opposite fixed X face as direction
must each leave the mutation receipt clear. The false direction is a
different face but its normal is parallel to the fixed endpoint. The
offline controls also reject a mirrored −35° or supplementary 145° solve,
a direction entity on the wrong instance, and an advanced or flipped
definition. The code admits only 5–85° aligned, fixed angle creation and
observation in a single-configuration top-level pair with one fixed
occurrence. The native ticket verifies the specific 35° case.

The first Windows attempt at source `73859f9` reached one `CreateMate` and
`EditRebuild3`. The authoritative tree `IMate2.GetMateEntityCount` returned
three, and the two-entity guard stopped before inspecting their roles.
The original transport, bootstrap, supervisor and parent exited 1. The
three negative write controls passed. There was no `Save3` and no readonly
reopen. Normal isolated cleanup discarded the dirty synthetic ASM. The
source and baseline hashes were unchanged. The independent original
failure audit SHA-256 is
`db9ad14cd50abbae0dd30b1375344c7f2ec22f49e82181d6d0c2be33769feb13`.

The next candidate reads the typed definition's two `EntitiesToMate`
and its separate `ReferenceEntity`. It binds each via a unique symmetric
native match in the current face census and proves its current owner.
The endpoints must span the fixed and floating instances, and the
reference must be a distinct fixed-instance plane. Independently examine
all three entries through the tree and through each component's
`IMate2`. Each entry must repeat the exact native face and owner, through
both its `ReferenceComponent` and the entity's `GetComponent`. Require
a unique one-to-one match with the typed roles and ignore enumeration
order. Missing entries, duplicates, wrong owners, and wrong reference
faces fail before solve verification. Other standard mate types still
require two endpoints. The new ticket requires one typed observation
and three independent `IMate2` observations at creation and again after
a separate explicit save and read-only reopen. The first ticket only
proved the native count and left role equivalence and signed solve for
the next scheduled run.
Ticket `VM-20261201-MATE-CREATE-ANGLE-ROLES-035` ran native source
`e7778fbf0b6391767d30a0ceb0b9a02c4c49fe92` once. The fixed and floating
endpoint indices were 0 and 1, and the fixed direction face index was 4.
At creation and after a real read-only reopen, the native definition and
signed geometric measurement were both +35°. Each operation verified
one typed definition and three `IMate2` projections. Native `Save3`
returned true with zero errors and warnings. The source SHA-256 stayed
unchanged, and the three adverse requests, including the wrong direction
face, returned false mutation flags. The wrong-direction CLI exited 1
with `MateTargetMismatch`.

The native parent, daemon and held CAD exited 0. Transport, bootstrap
and supervisor exited 1 because the final audit expected the
wrong-direction CLI to exit 0. The original error was
`CLI exit differs: wrong-direction-face`. Replay on the 256 verified
mirrored files corrected only that expectation. It passed the complete
saved/reopened proof and rejected a counterfactual exit of 0. The
original exits remain part of the replay receipt. The integration does
not require a second CAD run.

- Frozen packet SHA-256 `ab4a4e9c1ea02f7432d05b7edc15425cd3c6d6aec8bf0b7c3f838554e6428f64`
- Original failure audit SHA-256 `1ee17b99df24b0805af3421c68d7052a316c20b8996dafd23f5beb9d73441246`
- Original native parent report SHA-256 `a620bc4205ad09f96d3e243c449ef7ea7d66e2f209f005fd8961ba30c18f1dbf`
- Verified transfer receipt SHA-256 `026b84285b529342807bf0389477998890f9f9e981264fe3a1be9749be76d185`
- Offline replay SHA-256 `e96e195c86cc961f35d969e7f65febab7cc66ee5f7553ad97437cd5bd7443af6`

[SOLIDWORKS angle mate alignment and reference entity](https://help.solidworks.com/2025/english/SolidWorks/sldworks/c_reference_entity_for_angle_mates.htm)
[SOLIDWORKS angle mate reference entity types](https://help.solidworks.com/2019/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IAngleMateFeatureData~ReferenceEntity.html)

## Peer-only suppression on the same saved assembly

Three SOLIDWORKS 2025 SP5 tickets establish the write and both reopen
observations for one saved assembly. The writer output and the inputs
and observed assembly copies in both reopen tickets share SHA-256
`3ebdf256a5fbc1c4fa31971e5af54c56b3fa089a98b9fbeef21fa0e075201bdf`.
The source part SHA-256 remained
`7a2867363b3e6022916cf039c0ddfab9f60df4dcf2e18064dac9a66dd8f629d8`.

| Phase | Native source commit | Original archive SHA-256 | Bootstrap / supervisor / parent exits | Daemon / CAD exits |
| --- | --- | --- | --- | --- |
| Suppress the peer and save | `16908c87457c188caf16650800625024148c0c64` | `1033b1894625184dc1c364db1f1a0491a29da5e96a1ea5ca3f7f8217862aefe0` | 1 / 1 / 1 | 0 / 0 |
| Reopen the default configuration | `cb5ef0d44ad1d9424e61d5ccbd73a85707085be8` | `e5f5429157c5f9bc7aba5e9d5090f00ab1c889de26a53718d8c1c2dc561da737` | 1 / 1 / 1 | 0 / 0 |
| Reopen the peer configuration | `04c918efcb7e7307993e216211eb329d26f95691` | `11912001cd03fce4f99994c599399146a47174794a033d9c188037d28ee671eb` | 0 / 0 / 0 | 0 / 0 |

The writer suppressed the aligned planar parallel mate in
`SWCLI-Isolation-Peer` (native configuration ID 1) while the active
`默认` configuration (ID 0) stayed unsuppressed. Explicit `Save3`
returned true with zero errors and warnings. Six rejection controls
reached no mutation. A repeated suppression returned `changed=false`
with the snapshot, update stamp and saved bytes unchanged.

The independently opened default configuration reported
`readonly=true`, `view_only=false` and `modified=false`. The mate
was unsuppressed, and the assembly closed cleanly. The independently
opened peer used explicit resolved mode and reported `readonly=true`,
`view_only=false` and `modified=true` at open. The native diagnostic
observed the persisted suppressed state with an unchanged update stamp.
The ticket discarded that in-memory dirty state on close, with the
saved bytes unchanged. The read-only evidence covers these native
observations, and the public configuration list retains its clean
open and unsuppressed active-configuration requirements.

The writer and default reopen tickets each reached their business
observations before the runner hit `WinError 183` from an existing
receipt directory during source-document cleanup. Their outer exits
remain 1, and their separate cleanup receipts record normal daemon
and CAD exits of 0. The peer reopen ticket completed the full exit
chain at 0.

Replay the three unmodified original ZIPs offline:

```sh
python scripts/ci/audit-assembly-mate-peer-suppression.py \
  --writer WRITER_ORIGINAL.zip --default DEFAULT_ORIGINAL.zip --peer PEER_ORIGINAL.zip
```

The audit verifies the archive hashes, native call trace, wire receipts,
saved copies and independent read-only observations. It preserves the
recorded exit codes and first errors for all three tickets.

## Subassembly and configuration identity

The first probe is read-only. Begin with the active root assembly document
and its native active configuration. Traverse via
`IConfiguration.GetRootComponent3(False)` and then `IComponent2.GetChildren`.
The root object serves as the entry point for traversal. For each occurrence
verify its immediate native parent, its owning loaded ASM, its referenced
source file and native referenced configuration in the correct document.
A configuration name is only a lookup key for obtaining a candidate native
configuration. Before relying on any configuration ID, establish its
document-local scope and stability in the installed API. Sample referenced
configuration and suppression before and after traversal. If a referenced
configuration's topology cannot be read without switching the source
configuration or forcing resolution, stop at that occurrence.
[SOLIDWORKS configuration traversal](https://help.solidworks.com/2017/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IConfiguration~GetRootComponent3.html)
[SOLIDWORKS referenced configuration](https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IComponent2~ReferencedConfiguration.html)

Carry an ordered chain of validated instance handles and parent-local
document/configuration identities. Probe whether persistent references for
these component handles round-trip in their exact owning ASM with state
zero and unique bidirectional native identity. An occurrence is admissible
only if every hop can be bound to its actual instance. Establish how
`IComponent2.GetCorrespondingEntity` projects a source face into the exact
root assembly occurrence and whether intermediate mappings are needed.
Check the projected face's actual entity owner and the complete ancestry.
A second occurrence of the same file, configuration and geometry must
fail as a substitute. The official API describes context resolution.
The uniqueness of nested persistent references and face projections is
pending native proof.
[SOLIDWORKS corresponding entity](https://help.solidworks.com/2025/English/api/sldworksapi/SOLIDWORKS.Interop.sldworks~SOLIDWORKS.Interop.sldworks.IComponent2~GetCorrespondingEntity.html)

Use bounded depth and node counts. Reject unknown, unloaded, lightweight,
suppressed, flexible, virtual or externally contextual geometry until each
case has independent evidence. Fail on incomplete child enumeration,
ambiguous relationships, drift in ancestry/owner/transform/configuration or
configuration switch. Use the authoritative MateGroup of the assembly
that actually owns the mate. Component endpoints and occurrence
relationships corroborate that tree independently.

Construct the read-only fixture with two occurrences of the same rigid
subassembly, varying referenced configuration and suppression in controlled
copies. Reverse enumeration and rename an occurrence to verify that list
position and labels provide no identity. Other negative controls include
root/parent swaps, a sibling face with identical shape, wrong configuration
or stamp, an unavailable referenced topology, a flexible transform, and
close/reopen versus a stale handle. Verify all source file hashes and
read-only open states. Preserve the first native failure.

Before allowing a write, validate the whole occurrence chain again under
the original active document, document ID, stamp and exclusive lease
immediately before consuming the one-use snapshot. Bind the snapshot to
configuration and ancestry identity, topology and observed transforms.
A configuration switch away and back must invalidate the old snapshot.
This requires a reliable change epoch even when names and visible stamps
return to their prior values. Gate writes until that control and the
read-only identity cases are proven.
