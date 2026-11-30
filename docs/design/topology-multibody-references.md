# Multibody part references

`entity reference-snapshot` captures all solid bodies and their complete face
and edge sets in a saved single-configuration part. `entity reference-compare`
checks that the captured topology has a one-to-one native correspondence with
the current topology at the same canonical Windows path and exact configuration.
The bounded first slice supports two to four solids, no sheet bodies, at most
64 faces and 64 edges in total, and a part outside sketch edit. The native query
includes hidden solid and sheet bodies. Body descriptors contain face and edge
observations in the enumeration order of this result.

```powershell
swcli entity reference-snapshot --document d-xxxxxx --json > snapshot.json
swcli entity reference-compare --document d-yyyyyy --reference-file snapshot.json --json
```

SDK methods are `client.entity.reference_snapshot` and
`client.entity.reference_compare`. MCP exposes the same operations through
`capabilities` and `execute`. Both operations run on the resident worker with
the ordinary document selector and optional update-stamp guard.

Each row of `correspondence` is indexed by the original snapshot's body
position. Its `body` is the position in the returned current body list.
`faces` and `edges` map source member positions to positions within that
current body. Positions can change after rebuild or reopen. SOLIDWORKS must
resolve each body, face and edge reference with status zero and prove exact
identity with `IsSame`. The comparator requires complete coverage and exact
body ownership. Geometry is descriptive evidence. The read checks the document,
configuration, stamp, edit state, foreground and census before publication.
Failed comparisons return the first error and any subsequent state-check
warning. This operation issues no short edit handles. Existing single-solid
operations use the separate `swref1` contract.

The snapshot is caller-held data scoped to a saved path and configuration.
Distinct files at distinct paths are rejected even when copied byte for byte.
The path may be reused by a different file, so it does not identify a file
generation by itself. Split, merge, missing or duplicate resolution, and other
changes that break the bijection fail closed. A successful comparison
describes current native identity and coverage. Assembly instance context,
split/merge candidate reporting, and same-path replacement detection are outside
this slice.

## Windows native gate

Install the candidate package in the Python environment that will own the
disposable SOLIDWORKS instance. From the exact candidate checkout, use a fresh
output directory on that Windows host:

```powershell
$env:GITHUB_SHA = (git rev-parse HEAD)
python scripts/ci/run-topology-targeted.py --multibody --output-dir C:\swcli-proof\multibody-001
```

The launcher probes the loopback port with a six-second timeout, starts one
owned daemon, and waits for its startup receipt. The gate requires an empty,
isolated SOLIDWORKS 2025 SP5 (33.5.0) host. The public group has a 600-second request limit and a 1800-second
group limit. The standalone group is `scripts/ci/verify-topology-multibody.py`
and can target an already-owned empty daemon using `--output-dir`,
`--host-output-dir`, `--endpoint` and `--request-timeout 600`.

The gate builds two disjoint rectangular solids using the public modeling
commands and verifies every body, face and edge through CLI, SDK and MCP.
Fixture geometry checks each demonstrated mapping. The saved part must close
and reopen with a new document ID, resolved mode, and actual native read-only
state. In that reopened document the gate rejects swapped face and edge
references. A byte-identical copy tests the path boundary and a modified caller
token tests the configuration boundary. Adding a third solid must reject the
old snapshot, including after saving and actually reopening the changed part
read-only. Read-only comparisons verify unchanged state and saved-file digests.
See the daemon traces, `targeted.json` and `public/modeling.json` for the original
operation receipts and any separate cleanup errors.

The original CI wheel for commit `1345df8` passed the targeted native gate on
2026-12-01, including direct `IBody2` capture and resolution after rebuild and
reopen. The audited run preceded integration. The
[Windows evidence index](../evidence/topology-references/multibody-windows-20261201.json)
records that source, the original CI distribution, the audited native archives,
and the retained first failures. The native models and logs live in the original
candidate's local evidence directory.
