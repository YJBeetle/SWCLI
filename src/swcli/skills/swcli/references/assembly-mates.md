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
cylindrical concentric mates, with a limit of 16 mates. Unknown, suppressed,
ambiguous or drifting objects fail the complete read.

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
