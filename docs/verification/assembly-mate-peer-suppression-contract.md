# Public contract review for configuration-scoped mate suppression

The first candidate surface would suppress one existing aligned planar
parallel mate in the other configuration of a saved, clean, writable
two-configuration assembly. The assembly must already be active, the two
configurations must be independent, and the mate must join the verified
fixed and floating top-level occurrences of read-only source parts. The
initial scope should cover suppression. Unsuppression, multiple targets,
derived configurations, other mate types, nested components and creation in
multi-configuration assemblies need independent evidence.

## Native evidence

On SOLIDWORKS 2025 SP5, private ticket
`VM-20261202-MATE-CONFIGURATIONS-06` showed that a new aligned planar
parallel mate was active in both configurations of the synthetic assembly.
The peer was configured to accept new features. Both mates were active
after an explicit save and an actual read-only open. The configuration
names `默认` and `SWCLI-Isolation-Peer` retained native IDs 0 and 1.

Private ticket `VM-20261202-MATE-PEER-SUPPRESSION-01` used the saved
assembly bytes from that ticket as its baseline. With the default
configuration active, it used the installed SOLIDWORKS constants for
`IFeature.SetSuppression2(swSuppressFeature, swSpecifyConfiguration, names)`.
The array contained only the peer name. The call returned true. The default
configuration remained unsuppressed and the peer became suppressed.
Each configuration was subsequently opened as a fresh, actual read-only,
non-view-only document. Both observations retained the two configuration
IDs, instance poses, exact mate endpoints and unchanged source part hash.
Both occurrences' `GetMates` results still included the suppressed mate.
The save returned true with zero errors and warnings. All supervised
processes and the outer launcher exited 0.

The first ticket used source
`c9de4efbbb258a4d1695513f39e6bd028151a288`. Its original archive SHA-256
was `f81f2a24298ad9d3812b40b237f5f161db2b6c272e15115856c794446660f511`.
The suppression ticket used source
`9c6ba9677ef159a3d41ec89cfbd2523c00f3bdc8`. Its original archive SHA-256
was `106686cf50b4289b8f11056d2dc9ec1aaf6ab1c1b613ca2735ce3e77b3b57ba1`.
The independent audit replay verified 201 original records for the
suppression ticket. Its receipt SHA-256 was
`72554453d93bf9f72e2d2de24c985b50655babd4e66bec8387c5bbea19f6d680`.

## Proposed operation

Use a dedicated configuration-aware observation and suppression operation.
The existing mate list and target census are defined for a single
configuration and reject suppressed features. Use their native
feature and endpoint verification, document binding, lease handling and
one-use snapshot invalidation. Keep their current contracts and keep
`assembly.mates.create` single-configuration.

The observation should bind the current document ID, native update stamp,
session, active lease and mutation generation to an opaque snapshot. It
should include the two exact name and native ID pairs, the verified mate
feature reference and face owners, and both native suppression states. The
write request should specify the target by exact name and ID and select the
existing mate by a handle from that snapshot. Reobserve immediately before
the one native write. Require the same active assembly and configuration,
an idle edit state, the same feature and endpoints, and an unsuppressed
target. Recognize an already suppressed target before crossing the write
boundary.

A write receipt should preserve attempted, native success and possible
change flags. Confirm the target bit changed while the active bit, feature,
endpoints, occurrences and source documents stayed stable. The operation
should leave the assembly available for explicit save. A post-write
observation or cleanup error should preserve the first failure and possible
change flag. A retry must obtain a new observation and may not automatically
reverse or broaden a native mutation.

Before implementing the public surface, calibrate a named
`IsSuppressed2(swSpecifyConfiguration, names)` read of both configurations
while the default remains active. The existing native ticket observed
suppression in each active configuration by switching the probe or opening
the saved document in that configuration. The public operation needs a
separate receipt for named readback, an independent check of the mutation's
update stamp and dirty flag, negative controls for stale document and
configuration IDs and stale snapshot, and a full installed public
write/save/two-read-only-open run. The private diagnostic provides the
native write-scope and persistence evidence for that work.
