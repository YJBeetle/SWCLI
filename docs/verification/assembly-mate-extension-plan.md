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

## Angle mate

First probe the installed official type library for `CreateMateData(6)`,
`IAngleMateFeatureData` and the standard-angle definition and endpoint
properties. In a two-occurrence synthetic ASM, pin distinct initial and
requested angles using two planar faces, a fixed component and a floating
component. A 35° request makes a mirrored or supplementary solve detectable.
Determine in the native probe how a reference entity governs the direction
and how to distinguish the two solves from ordered assembly-context vectors.
If the direction depends on a reference entity, the probe must establish
its identity and independently measure the signed orientation about it
before committing to the public parameter shape. Capture the actual native
radians, alignment and flip state as well as the independent oriented
measurement.

Use a detached definition, one native create, rebuild and exact MateGroup
readback. Require the source hashes, explicit save, independent read-only
reopen, same configuration, and the persisted direction. Include wrong
occurrence and stale-snapshot controls, bounds and non-finite input tests,
and rejection of a complementary, supplementary or mirrored outcome,
missing reference, and advanced/limit definitions. Numerical measurement
alone never identifies a mate or an occurrence.
[SOLIDWORKS angle mate alignment and reference entity](https://help.solidworks.com/2025/english/SolidWorks/sldworks/c_reference_entity_for_angle_mates.htm)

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
